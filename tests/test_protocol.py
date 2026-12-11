#!/usr/bin/env python3
"""Тест протокола: репозиторий проекта, репозиторий контекста (подмодуль .context), два агента.

Запуск из корня репозитория: python3 tests/test_protocol.py
Каждая проверка печатается с ответом ДА или НЕТ.
Код выхода 0 - все проверки прошли, 1 - есть проваленные.
Глобальные настройки git на машине не используются.
"""

import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import traceback
from datetime import datetime, timedelta, timezone

# Вывод теста - UTF-8 на любой системе
for stream in [sys.stdout, sys.stderr]:
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="replace")

REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
INSTALL = os.path.join(REPO, "install.py")
PYTHON = sys.executable

# Тест не зависит от глобальных настроек git. Подмодули по локальному пути разрешаем явно
ENV = dict(os.environ)
ENV["GIT_CONFIG_GLOBAL"] = os.devnull
ENV["GIT_CONFIG_NOSYSTEM"] = "1"
ENV["GIT_TERMINAL_PROMPT"] = "0"
ENV["GIT_CONFIG_COUNT"] = "1"
ENV["GIT_CONFIG_KEY_0"] = "protocol.file.allow"
ENV["GIT_CONFIG_VALUE_0"] = "always"

RESULTS = []

TEST_PLAN = """# CHECK_LIST - тестовый план

## 1. Основа

- [ ] 1.1 Схема (проверка: test -f schema.txt)
- [ ] 1.2 Миграции (после 1.1) (проверка: test -f migrations.txt)

## 2. Эндпоинты

- [ ] 2.1 Список (проверка: test -f list.txt)
- [ ] 2.2 Создание (проверка: test -f create.txt)
- [ ] 2.3 Удаление (проверка: test -f delete.txt)

## 3. Авторизация

- [ ] 3.all Вход (проверка: test -f auth.txt)
  - 3.1 Модель
  - 3.2 Логин
"""

LINE_ID_RE = re.compile(r"^- \[[^\]]*\] (\S+) ")


# --- Помощники ---

def run(args, cwd, extra_env=None):
    """Запускаем команду, возвращаем код выхода и весь вывод."""
    env = dict(ENV)
    if extra_env is not None:
        env.update(extra_env)
    result = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return result.returncode, result.stdout + result.stderr


def check(name, ok, details=""):
    """Печатаем проверку с ответом ДА или НЕТ."""
    answer = "НЕТ"
    if ok:
        answer = "ДА"
    print(f"  {name:<78} {answer}")
    if not ok and details != "":
        for line in details.strip().split("\n"):
            print("      | " + line)
    RESULTS.append(ok)


def write(path, text):
    """Записываем файл, создаем папки по пути."""
    folder = os.path.dirname(path)
    if folder != "":
        os.makedirs(folder, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def configure(repo, nick):
    """Имя и почта для коммитов."""
    run(["git", "config", "user.name", nick], repo)
    run(["git", "config", "user.email", nick + "@example.com"], repo)
    run(["git", "config", "commit.gpgsign", "false"], repo)


def ctx(clone):
    """Папка репозитория контекста внутри клона проекта."""
    return os.path.join(clone, ".context")


def make_team(tmp, name):
    """Remote проекта и remote контекста, подмодуль .context, два инженера: anna и boris."""
    base = os.path.join(tmp, name)
    os.makedirs(base)
    context_remote = os.path.join(base, "context.git")
    project_remote = os.path.join(base, "project.git")
    run(["git", "init", "-q", "--bare", "-b", "master", context_remote], base)
    run(["git", "init", "-q", "--bare", "-b", "master", project_remote], base)
    # Репозиторий контекста: шаблон и тестовый план
    seed_context = os.path.join(base, "seed_context")
    run(["git", "clone", "-q", context_remote, seed_context], base)
    configure(seed_context, "lead")
    run([PYTHON, INSTALL, "team", seed_context], base)
    write(os.path.join(seed_context, "CHECK_LIST.md"), TEST_PLAN)
    run(["git", "add", "-A"], seed_context)
    run(["git", "update-index", "--chmod=+x", "plan"], seed_context)
    run(["git", "commit", "-q", "-m", "Team context"], seed_context)
    run(["git", "push", "-q", "-u", "origin", "master"], seed_context)
    # Репозиторий проекта с подмодулем .context
    seed_project = os.path.join(base, "seed_project")
    run(["git", "clone", "-q", project_remote, seed_project], base)
    configure(seed_project, "lead")
    write(os.path.join(seed_project, "README.md"), "# Тестовый проект\n")
    write(os.path.join(seed_project, "app.py"), "x = 1\n")
    run(["git", "add", "-A"], seed_project)
    run(["git", "commit", "-q", "-m", "code"], seed_project)
    run(["git", "submodule", "add", "-q", "--name", "context", context_remote, ".context"], seed_project)
    run(["git", "config", "-f", ".gitmodules", "submodule.context.ignore", "all"], seed_project)
    run(["git", "add", ".gitmodules", ".context"], seed_project)
    run(["git", "commit", "-q", "-m", "Add team context"], seed_project)
    run(["git", "push", "-q", "-u", "origin", "master"], seed_project)
    team = {"base": base}
    for nick in ["anna", "boris"]:
        path = os.path.join(base, nick)
        run(["git", "clone", "-q", "--recurse-submodules", project_remote, path], base)
        configure(path, nick)
        configure(ctx(path), nick)
        run(["git", "config", "plan.nick", nick], ctx(path))
        team[nick] = path
    return team


def plan(clone, *args):
    """Запускаем plan.py из корня клона проекта."""
    return plan_env(clone, None, *args)


def plan_env(clone, extra_env, *args):
    """Запускаем plan.py с дополнительными переменными окружения."""
    command = [PYTHON, os.path.join(ctx(clone), "plan.py")]
    for arg in args:
        command.append(arg)
    return run(command, clone, extra_env)


def sh_path(path):
    """Путь для sh: на Windows прямые слеши вместо обратных."""
    return path.replace("\\", "/")


def find_sh():
    """sh для проверки хука. На Windows - sh из Git for Windows, иначе - системный. None - sh нет."""
    if os.name != "nt":
        return shutil.which("sh")
    code, out = run(["git", "--exec-path"], REPO)
    root = out.strip()
    # ...Git/mingw64/libexec/git-core -> ...Git
    for step in range(3):
        root = os.path.dirname(root)
    for candidate in [os.path.join(root, "bin", "sh.exe"), os.path.join(root, "usr", "bin", "sh.exe")]:
        if os.path.exists(candidate):
            return candidate
    return None


def remote_line(clone, item_id):
    """Строка пункта в remote контекста (origin/master)."""
    run(["git", "fetch", "-q"], ctx(clone))
    code, text = run(["git", "show", "origin/master:CHECK_LIST.md"], ctx(clone))
    for line in text.split("\n"):
        match = LINE_ID_RE.match(line)
        if match is not None and match.group(1) == item_id:
            return line
    return ""


def last_context_commit(clone):
    """Файлы и сообщение последнего коммита в remote контекста."""
    run(["git", "fetch", "-q"], ctx(clone))
    code, text = run(["git", "show", "--name-only", "--format=", "origin/master"], ctx(clone))
    names = []
    for name in text.split("\n"):
        if name.strip() != "":
            names.append(name.strip())
    code, message = run(["git", "log", "-1", "--format=%s", "origin/master"], ctx(clone))
    return names, message.strip()


def project_subjects(clone):
    """Сообщения коммитов основной ветки проекта в remote."""
    run(["git", "fetch", "-q"], clone)
    code, text = run(["git", "log", "--format=%s", "origin/master"], clone)
    subjects = []
    for line in text.split("\n"):
        if line.strip() != "":
            subjects.append(line.strip())
    return subjects


def race_hook(victim, attacker, item_id, tmp):
    """Перед push контекста у victim один раз запускаем claim у attacker: так имитируем гонку."""
    marker = sh_path(os.path.join(tmp, "hook_" + os.path.basename(victim) + "_" + item_id))
    text = "#!/bin/sh\n"
    text = text + f'if [ -f "{marker}" ]\nthen\n    exit 0\nfi\n'
    text = text + f'touch "{marker}"\n'
    text = text + "unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE\n"
    text = text + f'cd "{sh_path(attacker)}" || exit 0\n'
    text = text + f'"{sh_path(PYTHON)}" .context/plan.py claim {item_id} > "{marker}.log" 2>&1\n'
    text = text + "exit 0\n"
    code, hooks = run(["git", "rev-parse", "--git-path", "hooks"], ctx(victim))
    hooks = hooks.strip()
    if not os.path.isabs(hooks):
        hooks = os.path.join(ctx(victim), hooks)
    hook = os.path.join(hooks, "pre-push")
    write(hook, text)
    os.chmod(hook, os.stat(hook).st_mode | stat.S_IEXEC)


def lock_file(clone):
    """Путь файла блокировки plan.py в папке git репозитория контекста клона."""
    code, path = run(["git", "rev-parse", "--git-path", "plan.lock"], ctx(clone))
    path = path.strip()
    if not os.path.isabs(path):
        path = os.path.join(ctx(clone), path)
    return path


def git_hooks(clone):
    """Папка хуков git репозитория контекста клона."""
    code, hooks = run(["git", "rev-parse", "--git-path", "hooks"], ctx(clone))
    hooks = hooks.strip()
    if not os.path.isabs(hooks):
        hooks = os.path.join(ctx(clone), hooks)
    return hooks


# Запускает change_mark из plan.py и останавливается перед записью плана, пока не появится файл resume.
# Так второй plan.py в том же клоне гарантированно стартует посреди работы первого (проверка ревьюера, same_clone_race)
RACE_RUNNER = """import importlib.util
import pathlib
import sys
import time

plan_path = pathlib.Path(sys.argv[1])
marker = pathlib.Path(sys.argv[2])
resume = pathlib.Path(sys.argv[3])
spec = importlib.util.spec_from_file_location("plan", plan_path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
original = module.write_plan


def paused_write(path, lines):
    marker.touch()
    while not resume.exists():
        time.sleep(0.02)
    original(path, lines)


module.write_plan = paused_write
module.change_mark("claim", sys.argv[4], False, False)
"""


# --- Сценарии ---

def test_install(tmp):
    print("1. Установка шаблона (install.py)")
    remote = os.path.join(tmp, "install_context.git")
    run(["git", "init", "-q", "--bare", "-b", "master", remote], tmp)
    context = os.path.join(tmp, "install_context")
    run(["git", "clone", "-q", remote, context], tmp)
    code, out = run([PYTHON, INSTALL, "team", context], tmp)
    check("team: шаблон установлен в корень пустого клона репозитория контекста", code == 0, out)
    names = ["AGENTS.md", "CHECK_LIST.md", "MEMORY.md", "STATUS.md", "FOCUS.example.md", "STYLE.md",
             "README.md", "PROTOCOL_EXAMPLES.md", "plan.py", "plan", "plan.cmd", "claude-settings.example.json", "plan.ini",
             ".gitignore", ".gitattributes"]
    missing = []
    for name in names:
        if not os.path.exists(os.path.join(context, name)):
            missing.append(name)
    check("team: в корне есть все файлы шаблона", len(missing) == 0, "нет: " + ", ".join(missing))
    write(os.path.join(context, "settings.local.json"), "{}\n")
    code, out = run(["git", "check-ignore", "-q", "settings.local.json"], context)
    check("team: личный settings.local.json Claude Code из клонов 0.2.0 игнорируется в репозитории контекста", code == 0, out)
    os.remove(os.path.join(context, "settings.local.json"))
    code, out = run([PYTHON, INSTALL, "team", context], tmp)
    check("team: в непустую папку не ставится, код выхода 1", code == 1 and "не пустая" in out, out)
    project = os.path.join(tmp, "install_solo")
    os.makedirs(project)
    run(["git", "init", "-q"], project)
    write(os.path.join(project, ".gitignore"), "node_modules/\n")
    write(os.path.join(project, "README.md"), "# Мой проект\n")
    code, out = run([PYTHON, INSTALL, "solo", project], tmp)
    check("solo: шаблон установлен в .context/ проекта, код выхода 0", code == 0, out)
    check("solo: в .context/ есть AGENTS.md и USER_STYLE.md",
          os.path.exists(os.path.join(project, ".context", "AGENTS.md"))
          and os.path.exists(os.path.join(project, ".context", "USER_STYLE.md")))
    check("solo: .gitignore и README.md проекта не тронуты",
          read(os.path.join(project, ".gitignore")) == "node_modules/\n"
          and read(os.path.join(project, "README.md")) == "# Мой проект\n")
    write(os.path.join(project, ".context", "AGENTS.md"), "MY RULES\n")
    code, out = run([PYTHON, INSTALL, "solo", project], tmp)
    check("solo: повторная установка - код выхода 1 и список пропущенных", code == 1 and "пропущен" in out, out)
    check("solo: повторная установка не перезаписала файл", read(os.path.join(project, ".context", "AGENTS.md")) == "MY RULES\n")
    code, out = run([PYTHON, INSTALL, "other", project], tmp)
    check("неизвестный вариант шаблона: код выхода 1", code == 1, out)
    # Шаблон из архива с концами строк CRLF и без права на запуск: так падал установщик на sh версии 0.2.0
    archive = os.path.join(tmp, "install_crlf_archive")
    shutil.copytree(os.path.join(REPO, "template_team"), os.path.join(archive, "template_team"))
    shutil.copy(INSTALL, os.path.join(archive, "install.py"))
    for folder, dirs, names in os.walk(archive):
        for name in names:
            path = os.path.join(folder, name)
            with open(path, "rb") as handle:
                data = handle.read()
            with open(path, "wb") as handle:
                handle.write(data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    os.chmod(os.path.join(archive, "template_team", "plan"), 0o644)
    crlf_context = os.path.join(tmp, "install_crlf_context")
    os.makedirs(crlf_context)
    run(["git", "init", "-q"], crlf_context)
    code, out = run([PYTHON, os.path.join(archive, "install.py"), "team", crlf_context], tmp)
    with open(os.path.join(crlf_context, "plan"), "rb") as handle:
        wrapper = handle.read()
    with open(os.path.join(crlf_context, "plan.cmd"), "rb") as handle:
        wrapper_cmd = handle.read()
    check("архив с CRLF: install.py записал обертку plan с концами строк LF, plan.cmd - с CRLF",
          code == 0 and b"\r" not in wrapper and wrapper_cmd.count(b"\r\n") == wrapper_cmd.count(b"\n"), out)
    if os.name == "nt":
        command = ["cmd", "/c", os.path.join(crlf_context, "plan.cmd"), "check"]
    else:
        command = [os.path.join(crlf_context, "plan"), "check"]
    code, out = run(command, crlf_context)
    check("архив с CRLF и без права на запуск: обертка после установки запускает check",
          code == 0 and "План корректен:   ДА" in out, out)


def test_check(tmp):
    print("2. Проверка формата плана (plan.py check) и справка")
    script = os.path.join(REPO, "template_team", "plan.py")
    code, out = run([PYTHON, script, "help"], REPO)
    check("help печатает список команд", code == 0 and "Команды" in out and "release N.M --stale" in out, out)
    code, out = run([PYTHON, script, "check"], REPO)
    check("план шаблона template_team корректен", code == 0, out)
    example = os.path.join(REPO, "examples", "team_todo_api", "CHECK_LIST.md")
    code, out = run([PYTHON, script, "check", example], REPO)
    check("план примера examples/team_todo_api корректен", code == 0, out)
    cases = [
        ("неизвестная метка [x]", "- [x] 1.1 A (проверка: t)\n", "неизвестная метка"),
        ("нет (проверка: ...)", "- [ ] 1.1 A\n", "нет (проверка: ...)"),
        ("у [~] нет ника", "- [~] 1.1 A (проверка: t)\n", "нужны ник и время"),
        ("у [ ] есть ник", "- [ ] 1.1 A (проверка: t) - anna, 2026-12-09 10:00 UTC\n", "не должно быть ника"),
        ("время без UTC", "- [~] 1.1 A (проверка: t) - anna, 2026-12-09 10:00\n", "ГГГГ-ММ-ДД ЧЧ:ММ UTC"),
        ("зависимость ниже по файлу", "- [ ] 1.1 A (после 1.2) (проверка: t)\n- [ ] 1.2 B (проверка: t)\n", "должна стоять выше"),
        ("зависимость от подпункта группы",
         "- [ ] 3.all G (проверка: t)\n  - 3.1 a\n- [ ] 4.1 X (после 3.1) (проверка: t)\n", "только от группы 3.all"),
        ("повтор номера", "- [ ] 1.1 A (проверка: t)\n- [ ] 1.1 B (проверка: t)\n", "уже есть в плане"),
        ("группа без подпунктов", "- [ ] 3.all G (проверка: t)\n", "нет подпунктов"),
        ("подпункт с меткой", "- [ ] 3.all G (проверка: t)\n  - [ ] 3.1 a\n", "не должно быть метки"),
        ("подпункт чужой группы", "- [ ] 3.all G (проверка: t)\n  - 4.1 a\n", "не из группы"),
        ("несуществующие дата и время", "- [~] 1.1 A (проверка: t) - anna, 2026-99-99 25:99 UTC\n", "неверная дата или время"),
        ("взятый пункт с неготовой зависимостью",
         "- [~] 1.1 A (проверка: t) - anna, 2026-12-09 10:00 UTC\n"
         "- [v] 1.2 B (после 1.1) (проверка: t) - boris, 2026-12-09 11:00 UTC\n", "зависимость 1.1 не готова"),
        ("два пункта в работе у одного ника",
         "- [~] 1.1 A (проверка: t) - anna, 2026-12-09 10:00 UTC\n"
         "- [!] 1.2 B (проверка: t) - anna, 2026-12-09 11:00 UTC\n", "у ника anna в работе пункты 1.1, 1.2"),
        ("в плане нет ни одного пункта", "# План\n", "нет ни одного пункта"),
    ]
    for name, text, expected in cases:
        path = os.path.join(tmp, "bad_plan.md")
        write(path, text)
        code, out = run([PYTHON, script, "check", path], tmp)
        check(f"ошибка найдена: {name}", code == 1 and expected in out, out)
    path = os.path.join(tmp, "code_block.md")
    write(path, "```\n- [x] пример в блоке кода\n```\n- [ ] 1.1 A (проверка: t)\n")
    code, out = run([PYTHON, script, "check", path], tmp)
    check("строки внутри блока кода не считаются пунктами", code == 0, out)
    # Первая настройка: файлов памяти нет - настройка не закончена (проверка ревьюера, missing_setup)
    folder = os.path.join(tmp, "setup_missing")
    os.makedirs(folder)
    shutil.copy(script, os.path.join(folder, "plan.py"))
    write(os.path.join(folder, "CHECK_LIST.md"), "- [ ] 1.1 A (проверка: t)\n")
    code, out = run([PYTHON, os.path.join(folder, "plan.py"), "check"], folder)
    check("нет AGENTS.md, MEMORY.md, STATUS.md: check называет их, настройка не закончена",
          "нет файлов:               AGENTS.md, MEMORY.md, STATUS.md" in out and "настройка закончена:      НЕТ" in out, out)
    for name in ["AGENTS.md", "MEMORY.md", "STATUS.md"]:
        write(os.path.join(folder, name), "# " + name + "\n")
    code, out = run([PYTHON, os.path.join(folder, "plan.py"), "check"], folder)
    check("все обязательные файлы есть, STYLE.md удален: настройка закончена",
          code == 0 and "настройка закончена:      ДА" in out and "нет файлов" not in out, out)


def test_example(tmp):
    print("3. Пример examples/team_todo_api не расходится с шаблоном")
    team = os.path.join(REPO, "template_team")
    example = os.path.join(REPO, "examples", "team_todo_api")
    # Постоянные части файлов примера должны дословно совпадать с шаблоном
    pairs = [
        ("CHECK_LIST.md", "CHECK_LIST.md", "> Пояснение:", "## 0."),
        ("STATUS.md", "STATUS.md", "## Журнал", "## Журнал"),
        ("FOCUS.example.md", "FOCUS.md", "## Текущий пункт", "## Текущий пункт"),
    ]
    for template_name, example_name, template_cut, example_cut in pairs:
        template_head = read(os.path.join(team, template_name)).split(template_cut)[0].rstrip()
        example_head = read(os.path.join(example, example_name)).split(example_cut)[0].rstrip()
        check(f"шапка {example_name} совпадает с шаблоном {template_name}", template_head == example_head)
    template_sections = []
    for line in read(os.path.join(team, "MEMORY.md")).split("\n"):
        if line.startswith("## "):
            template_sections.append(line)
    example_sections = []
    for line in read(os.path.join(example, "MEMORY.md")).split("\n"):
        if line.startswith("## "):
            example_sections.append(line)
    check("разделы MEMORY.md совпадают с шаблоном", template_sections == example_sections,
          "шаблон: " + str(template_sections) + "\nпример: " + str(example_sections))
    left = []
    for name in sorted(os.listdir(example)):
        if name == "README.md":
            continue
        text = read(os.path.join(example, name))
        if re.search(r"<[^<>\n]+>", text) is not None or "> Пояснение:" in text:
            left.append(name)
    check("в файлах примера нет плейсхолдеров и блоков пояснений", len(left) == 0, "файлы: " + ", ".join(left))


def load_plan_module():
    """Загружаем plan.py как модуль, не создавая __pycache__ в шаблоне."""
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("plan_module", os.path.join(REPO, "template_team", "plan.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def code_lines(text):
    """Строки команд из блоков кода bash, без комментариев и пустых строк."""
    lines = []
    inside = False
    for line in text.split("\n"):
        if line.startswith("```bash"):
            inside = True
            continue
        if line.startswith("```"):
            inside = False
            continue
        if inside and line.strip() != "" and not line.strip().startswith("#"):
            lines.append(line.split("  #")[0].strip())
    return lines


def agent_prompt(text):
    """Команда агенту: цитата, которая начинается словами 'Прочитай .context/AGENTS.md'."""
    return quote_block(text, "> Прочитай .context/AGENTS.md")


def project_line(text):
    """Строка для AGENTS.md корня проекта: цитата, которая начинается словами 'Работа в этом проекте'."""
    return quote_block(text, "> Работа в этом проекте")


def quote_block(text, start):
    """Цитата: строки подряд с '> ', первая из них начинается с start. Нет такой цитаты - пустая строка."""
    lines = text.split("\n")
    for index in range(len(lines)):
        if lines[index].startswith(start):
            prompt = []
            while index < len(lines) and lines[index].startswith("> "):
                prompt.append(lines[index])
                index = index + 1
            return "\n".join(prompt)
    return ""


def test_docs(tmp):
    print("4. Документы не расходятся с plan.py и друг с другом")
    module = load_plan_module()
    claude = read(os.path.join(REPO, "template_team", "AGENTS.md"))
    rows = {}
    for line in claude.split("\n"):
        match = re.match(r"^\| `(\w+)[^|]*\| ([^|]+) \| ([^|]+) \|", line)
        if match is not None and match.group(1) in module.TRANSITIONS:
            before = re.findall(r"`\[([^\]]*)\]`", match.group(2))
            after = re.findall(r"`\[([^\]]*)\]`", match.group(3))
            rows[match.group(1)] = (before, after)
    same = True
    details = []
    for command in module.TRANSITIONS:
        allowed, new_mark = module.TRANSITIONS[command]
        if command not in rows or rows[command][0] != allowed or rows[command][1] != [new_mark]:
            same = False
            details.append(f"{command}: в plan.py {allowed} -> {new_mark}, в AGENTS.md {rows.get(command)}")
    check("таблица команд AGENTS.md совпадает с переходами меток в plan.py", same, "\n".join(details))
    checklist = read(os.path.join(REPO, "template_team", "CHECK_LIST.md"))
    meanings = {}
    for line in checklist.split("\n"):
        match = re.match(r"^\| `\[([^\]]*)\]` \| (.+) \|$", line)
        if match is not None:
            meanings[match.group(1)] = match.group(2)
    mismatch = []
    for mark in module.MARKS:
        if mark not in meanings or not meanings[mark].startswith(module.MARK_NAMES[mark]):
            mismatch.append(f"[{mark}]: plan.py '{module.MARK_NAMES[mark]}', CHECK_LIST.md '{meanings.get(mark)}'")
    check("значения меток в CHECK_LIST.md совпадают с plan.py", len(mismatch) == 0 and len(meanings) == 6, "\n".join(mismatch))
    root = read(os.path.join(REPO, "README.md"))
    team_readme = read(os.path.join(REPO, "template_team", "README.md"))
    team_part = root.split("## Командный проект")[1].split("## Одиночный проект")[0]
    missing = []
    for line in code_lines(team_part):
        if line not in code_lines(team_readme):
            missing.append(line)
    check("команды корневого README есть в template_team/README.md", len(missing) == 0, "\n".join(missing))
    prompt_root = agent_prompt(root)
    # Старые имена собраны из частей, чтобы этот файл сам не попал в список найденных
    old_folder = "." + "claude/"
    old_names = [
        "python3 " + ".context/plan.py",
        "install" + ".sh",
        old_folder + "plan",
        old_folder + "CLAUDE.md",
        old_folder + "FOCUS",
        old_folder + "MEMORY",
        "-C ." + "claude",
        "template_team/" + "settings.json",
    ]
    found = []
    for folder, dirs, names in os.walk(REPO):
        # Материалы внешней проверки и отзывы описывают старые версии, в них старые имена на месте
        for skip in [".git", "__pycache__", "General_condition_review_evidence"]:
            if skip in dirs:
                dirs.remove(skip)
        for name in names:
            if name in ["CHANGELOG.md", "todo.md", "LICENSE"] or name.startswith("FEEDBACK"):
                continue
            try:
                content = read(os.path.join(folder, name))
            except UnicodeDecodeError:
                continue
            for old in old_names:
                if old in content:
                    found.append(os.path.relpath(os.path.join(folder, name), REPO) + ": " + old)
    check("в документах одна команда запуска .context/plan, нет старой папки .claude/ контекста и старого установщика",
          len(found) == 0, ", ".join(found))
    source = read(os.path.join(REPO, "template_team", "plan.py"))
    check("все вызовы subprocess.run в plan.py читают ответ в UTF-8",
          source.count("subprocess.run(") == source.count("**GIT_TEXT") and source.count("**GIT_TEXT") > 0)
    check("команда агенту в корневом README и в template_team/README.md одинаковая",
          prompt_root != "" and prompt_root == agent_prompt(team_readme), prompt_root + "\n---\n" + agent_prompt(team_readme))
    line_root = project_line(root)
    line_team = project_line(team_readme)
    check("строка для AGENTS.md корня проекта одинаковая в корневом README и в template_team/README.md и ведет в .context/AGENTS.md",
          line_root != "" and line_root == line_team and ".context/AGENTS.md" in line_root, line_root + "\n---\n" + line_team)
    rules = read(os.path.join(REPO, "template_team", "AGENTS.md"))
    check("в AGENTS.md нет команды tail: свежие записи журнала печатает status, tail нет в cmd и PowerShell",
          "tail " not in rules)
    check("в template_team нет файлов, привязанных к одному агенту, кроме образца хука Claude Code",
          not os.path.exists(os.path.join(REPO, "template_team", "CLAUDE.md"))
          and not os.path.exists(os.path.join(REPO, "template_team", "settings.json"))
          and os.path.exists(os.path.join(REPO, "template_team", "AGENTS.md")))


def test_cycle(tmp):
    print("5. Подключение инженера и полный цикл: claim, ветка, checking, PR, review, done")
    team = make_team(tmp, "cycle")
    anna = team["anna"]
    boris = team["boris"]
    code, out = run(["git", "rev-parse", "--abbrev-ref", "HEAD"], ctx(anna))
    check("после clone --recurse-submodules .context не на ветке (detached HEAD)", out.strip() == "HEAD", out)
    code, out = plan(anna, "status")
    check("status сам переключил .context на ветку master", code == 0 and "Переключил на ветку master" in out, out)
    check("status показывает репозиторий проекта и его основную ветку", "основная ветка master" in out, out)
    code, out = plan(anna, "next")
    check("next показывает первый свободный пункт 1.1", code == 0 and out.startswith("1.1 "), out)
    before = project_subjects(anna)
    code, out = plan(anna, "claim")
    check("claim берет 1.1 и печатает команду для ветки проекта",
          code == 0 and "git fetch origin && git switch -c 1.1-anna origin/master" in out, out)
    line = remote_line(anna, "1.1")
    check("в remote контекста: [~] 1.1 с ником anna и временем UTC",
          re.match(r"^- \[~\] 1\.1 .* - anna, \d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC$", line) is not None, line)
    check("после claim в истории проекта нет новых коммитов", project_subjects(anna) == before)
    code, out = plan(boris, "status")
    check("boris видит в status, что 1.1 у anna", code == 0 and "anna" in out and "1.1" in out, out)
    run(["git", "fetch", "-q", "origin"], anna)
    run(["git", "switch", "-q", "-c", "1.1-anna", "origin/master"], anna)
    write(os.path.join(anna, "schema.txt"), "schema\n")
    run(["git", "add", "schema.txt"], anna)
    run(["git", "commit", "-q", "-m", "1.1: схема"], anna)
    code, out = plan(anna, "checking", "1.1")
    check("checking: в remote контекста [>_] 1.1", code == 0 and remote_line(anna, "1.1").startswith("- [>_] 1.1"), out)
    code, out = plan(anna, "done", "1.1")
    check("done до PR отклонен: done работает только с [?]", code == 1 and "только с метками [?]" in out, out)
    run(["git", "push", "-q", "-u", "origin", "1.1-anna"], anna)
    code, out = plan(anna, "review", "1.1")
    check("review: в remote контекста [?] 1.1", code == 0 and remote_line(anna, "1.1").startswith("- [?] 1.1"), out)
    code, out = plan(anna, "done", "1.1")
    check("PR еще не влит: done отклонен, в remote осталась [?] 1.1",
          code == 1 and "не влита" in out and "--accepted" in out and remote_line(anna, "1.1").startswith("- [?] 1.1"), out)
    # Ревьюер вливает PR: merge ветки пункта в основную ветку проекта
    run(["git", "fetch", "-q", "origin"], boris)
    run(["git", "merge", "-q", "--no-ff", "origin/1.1-anna", "-m", "Merge PR 1.1"], boris)
    run(["git", "push", "-q"], boris)
    code, out = plan(anna, "done", "1.1")
    check("PR влит: done проверил слияние и ставит [v] 1.1",
          code == 0 and "ветка 1.1-anna влита в master" in out and remote_line(anna, "1.1").startswith("- [v] 1.1"), out)
    subjects = project_subjects(anna)
    plan_commits = []
    for subject in subjects:
        if subject.startswith("plan:"):
            plan_commits.append(subject)
    check("в истории проекта нет ни одного коммита плана", len(plan_commits) == 0, "\n".join(subjects))
    check("в истории проекта есть работа и merge PR", "1.1: схема" in subjects and "Merge PR 1.1" in subjects,
          "\n".join(subjects))
    code, out = run(["git", "log", "--format=%s", "origin/master"], ctx(anna))
    check("коммиты плана - в истории репозитория контекста", "plan: 1.1 [v] anna - Схема" in out, out)
    code, out = run(["git", "status", "--porcelain"], anna)
    check("git status проекта чистый, хотя контекст ушел вперед", out.strip() == "", out)
    run(["git", "add", "-A"], anna)
    code, out = run(["git", "diff", "--cached", "--name-only"], anna)
    check("git add -A в проекте не добавляет указатель подмодуля .context", out.strip() == "", out)
    shutil.copy(os.path.join(ctx(anna), "FOCUS.example.md"), os.path.join(ctx(anna), "FOCUS.md"))
    code, out = run(["git", "check-ignore", "-q", "FOCUS.md"], ctx(anna))
    check("FOCUS.md игнорируется в репозитории контекста", code == 0)
    carol = os.path.join(team["base"], "carol")
    run(["git", "clone", "-q", os.path.join(team["base"], "project.git"), carol], team["base"])
    empty = not os.path.exists(os.path.join(ctx(carol), "plan.py"))
    run(["git", "submodule", "update", "--init"], carol)
    check("clone без --recurse-submodules: .context пустая, git submodule update --init ее заполняет",
          empty and os.path.exists(os.path.join(ctx(carol), "plan.py")))


def test_rules(tmp):
    print("6. Зависимости, группы, один пункт в работе, ревью, чужие метки")
    team = make_team(tmp, "rules")
    anna = team["anna"]
    boris = team["boris"]
    code, out = plan(anna, "claim", "1.2")
    check("claim 1.2 отклонен: ждет 1.1", code == 1 and "ждет зависимостей: 1.1" in out, out)
    code, out = plan(anna, "claim", "3.1")
    check("claim 3.1 отклонен: подпункт, нужна группа 3.all", code == 1 and "3.all" in out, out)
    code, out = plan(anna, "claim", "3.all")
    check("claim 3.all принят", code == 0, out)
    code, out = plan(anna, "claim", "2.1")
    check("второй пункт в работу не берется", code == 1 and "уже есть пункт 3.all [~] в работе" in out, out)
    code, out = plan(boris, "fail", "3.all")
    check("boris не может менять метку пункта anna", code == 1 and "принадлежит anna" in out, out)
    code, out = plan(anna, "review", "3.all")
    check("review 3.all: PR на ревью", code == 0, out)
    code, out = plan(anna, "claim", "2.1")
    check("пока 3.all на ревью, anna берет следующий пункт 2.1", code == 0, out)
    code, out = plan(anna, "fail", "3.all")
    check("PR 3.all вернули, но 2.1 в работе: fail отклонен", code == 1 and "уже есть пункт 2.1 [~] в работе" in out, out)
    code, out = plan(anna, "review", "2.1")
    code2, out2 = plan(anna, "fail", "3.all")
    check("2.1 отдан на ревью, теперь fail 3.all проходит", code == 0 and code2 == 0, out + out2)
    code, out = plan(anna, "checking", "3.all")
    code2, out2 = plan(anna, "done", "3.all")
    check("done из [>_] отклонен", code == 0 and code2 == 1 and "только с метками [?]" in out2, out + out2)
    code, out = plan(anna, "review", "3.all")
    code2, out2 = plan(anna, "done", "3.all")
    check("review, затем done без ветки и PR: отклонен, в remote осталась [?] 3.all",
          code == 0 and code2 == 1 and "ветки 3.all-anna нет" in out2
          and remote_line(anna, "3.all").startswith("- [?] 3.all"), out + out2)
    # Ветка пункта есть, но своих коммитов в ней нет: она совпадает с основной веткой
    run(["git", "fetch", "-q", "origin"], anna)
    run(["git", "branch", "-q", "3.all-anna", "origin/master"], anna)
    code, out = plan(anna, "done", "3.all")
    check("ветка без своих коммитов: done отклонен", code == 1 and "как обычный коммит" in out, out)
    code, out = plan(anna, "review", "2.1", "--accepted")
    check("--accepted с другой командой отклонен", code == 1 and "только с командой done" in out, out)
    code, out = plan(anna, "done", "3.all", "--accepted")
    files, message = last_context_commit(anna)
    check("done --accepted: в remote [v] 3.all, флаг виден в сообщении коммита",
          code == 0 and remote_line(anna, "3.all").startswith("- [v] 3.all") and "--accepted" in message, out + message)
    code, out = plan(anna, "release", "2.1")
    check("release пункта на ревью: в remote снова [ ] 2.1 без ника",
          code == 0 and remote_line(anna, "2.1") == "- [ ] 2.1 Список (проверка: test -f list.txt)", out)


def test_race(tmp):
    print("7. Гонка за пункт")
    team = make_team(tmp, "race_same")
    plan(team["anna"], "status")
    plan(team["boris"], "status")
    race_hook(team["boris"], team["anna"], "2.1", tmp)
    code, out = plan(team["boris"], "claim", "2.1")
    check("одновременный claim одного пункта: boris получил отказ", code == 1 and "anna" in out, out)
    check("пункт 2.1 в remote у anna", " - anna, " in remote_line(team["anna"], "2.1"))
    team = make_team(tmp, "race_near")
    plan(team["anna"], "status")
    plan(team["boris"], "status")
    race_hook(team["boris"], team["anna"], "2.2", tmp)
    code, out = plan(team["boris"], "claim", "2.1")
    check("anna берет 2.2, boris 2.1: boris повторил push и взял 2.1", code == 0 and "попытка 2" in out, out)
    check("в remote 2.1 у boris и 2.2 у anna",
          " - boris, " in remote_line(team["anna"], "2.1") and " - anna, " in remote_line(team["anna"], "2.2"))
    team = make_team(tmp, "race_auto")
    plan(team["anna"], "status")
    plan(team["boris"], "status")
    race_hook(team["boris"], team["anna"], "1.1", tmp)
    code, out = plan(team["boris"], "claim")
    check("claim без номера в гонке за 1.1: boris взял следующий свободный 2.1",
          code == 0 and " - boris, " in remote_line(team["anna"], "2.1"), out)
    check("пункт 1.1 в remote у anna", " - anna, " in remote_line(team["anna"], "1.1"))
    # Два plan.py в одном клоне: первый остановлен посреди claim 2.1, второй запускает claim 1.1
    team = make_team(tmp, "race_clone")
    anna = team["anna"]
    plan(anna, "status")
    marker = os.path.join(tmp, "race_clone_paused")
    resume = os.path.join(tmp, "race_clone_resume")
    runner = os.path.join(tmp, "race_clone_runner.py")
    write(runner, RACE_RUNNER)
    process = subprocess.Popen([PYTHON, runner, os.path.join(ctx(anna), "plan.py"), marker, resume, "2.1"],
                               cwd=anna, env=dict(ENV), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, encoding="utf-8", errors="replace")
    waited = 0
    while not os.path.exists(marker) and process.poll() is None and waited < 1200:
        time.sleep(0.05)
        waited = waited + 1
    code, out = plan(anna, "claim", "1.1")
    write(resume, "")
    first_out, ignored = process.communicate(timeout=120)
    check("второй plan.py в том же клоне остановлен блокировкой, а не затер метку первого",
          code == 1 and "уже работает другой plan.py" in out, out)
    check("первый plan.py закончил claim 2.1", process.returncode == 0 and " - anna, " in remote_line(anna, "2.1"), first_out)
    check("ни одна метка не потерялась: 1.1 свободен, как и был", remote_line(anna, "1.1").startswith("- [ ] 1.1"),
          remote_line(anna, "1.1"))
    lock = lock_file(anna)
    check("после работы plan.py блокировки нет", not os.path.exists(lock), lock)
    write(lock, "12345 2026-12-11 00:00 UTC\n")
    code, out = plan(anna, "status")
    check("свежая блокировка: status отклонен с подсказкой", code == 1 and "удали этот файл" in out, out)
    old = time.time() - 20 * 60
    os.utime(lock, (old, old))
    code, out = plan(anna, "status")
    check("блокировку упавшего запуска (старше 10 минут) plan.py снимает сам",
          code == 0 and "Снял старую блокировку" in out and not os.path.exists(lock), out)


def test_memory(tmp):
    print("8. Память: что уходит вместе с меткой, одновременные правки, посторонние файлы")
    team = make_team(tmp, "memory")
    anna = team["anna"]
    boris = team["boris"]
    plan(anna, "status")
    plan(boris, "status")
    path = os.path.join(ctx(anna), "MEMORY.md")
    write(path, read(path) + "- Факт anna: тест проходит за 3 с.\n")
    path = os.path.join(ctx(anna), "STATUS.md")
    write(path, read(path) + "- 2026-12-09, anna: событие.\n")
    code, out = plan(anna, "claim")
    files, message = last_context_commit(anna)
    check("MEMORY.md и STATUS.md ушли одним коммитом с меткой",
          code == 0 and "MEMORY.md" in files and "STATUS.md" in files and "CHECK_LIST.md" in files,
          out + "\nфайлы: " + ", ".join(files))
    check("в сообщении коммита видно, какие правки памяти ушли", "(+ память: MEMORY.md, STATUS.md)" in message, message)
    # Оба агента дописывают по строке в таблицу решений (MEMORY.md merge=union)
    for nick, clone in [("anna", anna), ("boris", boris)]:
        path = os.path.join(ctx(clone), "MEMORY.md")
        write(path, read(path) + f"| 2026-12-09 | решение {nick} | причина {nick} | {nick} |\n")
    code, out = plan(boris, "claim", "2.1")
    code2, out2 = plan(anna, "checking", "1.1")
    run(["git", "fetch", "-q"], ctx(anna))
    code3, text = run(["git", "show", "origin/master:MEMORY.md"], ctx(anna))
    check("две строки в таблицу решений: обе команды прошли без остановки", code == 0 and code2 == 0, out + out2)
    check("обе строки в remote, маркеров конфликта нет",
          "решение anna" in text and "решение boris" in text and "<<<<<<<" not in text, text)
    # Цена union: правка одной строки двумя агентами оставляет обе версии
    placeholder = "<Название проекта. Одно предложение: что строим и зачем.>"
    for nick, clone in [("boris", boris), ("anna", anna)]:
        path = os.path.join(ctx(clone), "MEMORY.md")
        write(path, read(path).replace(placeholder, f"Проект {nick}."))
    code, out = plan(boris, "review", "2.1")
    code2, out2 = plan(anna, "review", "1.1")
    run(["git", "fetch", "-q"], ctx(anna))
    code3, text = run(["git", "show", "origin/master:MEMORY.md"], ctx(anna))
    check("одна строка, две правки: обе версии в файле, без остановки (цена union)",
          code == 0 and code2 == 0 and "Проект boris." in text and "Проект anna." in text, out + out2)
    # Посторонний файл в папке контекста не уходит в remote
    write(os.path.join(ctx(anna), "выгрузка_заказчика.csv"), "секретные данные\n")
    code, out = plan(anna, "fail", "1.1")
    run(["git", "fetch", "-q"], ctx(anna))
    code2, tree = run(["git", "-c", "core.quotePath=false", "ls-tree", "-r", "--name-only", "origin/master"], ctx(anna))
    check("посторонний файл не ушел в remote", code == 0 and "выгрузка_заказчика.csv" not in tree, out + "\n" + tree)
    check("plan.py предупредил о нем, имя читается",
          "plan.py их не отправил: выгрузка_заказчика.csv" in out, out)
    os.remove(os.path.join(ctx(anna), "выгрузка_заказчика.csv"))
    # Файл без union (STYLE.md правит инженер): конфликт правок останавливает команду
    line = "- Язык и инструменты: <...>."
    run(["git", "pull", "-q", "--rebase"], ctx(boris))
    path = os.path.join(ctx(boris), "STYLE.md")
    write(path, read(path).replace(line, "- Язык и инструменты: Python 3.12."))
    run(["git", "commit", "-q", "-am", "style: boris"], ctx(boris))
    run(["git", "push", "-q"], ctx(boris))
    path = os.path.join(ctx(anna), "STYLE.md")
    write(path, read(path).replace(line, "- Язык и инструменты: Go 1.23."))
    code, out = plan(anna, "checking", "1.1")
    check("конфликт правок в STYLE.md: команда остановилась", code == 1 and "конфликтуют" in out, out)
    run(["git", "fetch", "-q"], ctx(anna))
    code2, text = run(["git", "show", "origin/master:STYLE.md"], ctx(anna))
    check("маркеры конфликта не попали в remote", "<<<<<<<" not in text and "Python 3.12" in text, text)
    check("метка 1.1 в remote не изменилась: [!]", remote_line(anna, "1.1").startswith("- [!] 1.1"))


def test_stale(tmp):
    print("9. Зависшая метка")
    team = make_team(tmp, "stale")
    anna = team["anna"]
    boris = team["boris"]
    plan(anna, "claim", "2.2")
    code, out = plan(boris, "release", "2.2")
    check("boris не может снять метку anna без --stale", code == 1 and "принадлежит anna" in out, out)
    code, out = plan(boris, "release", "2.2", "--stale")
    check("--stale отклонен: метка свежая", code == 1 and "не менялась 0 ч" in out, out)
    # Метка не менялась 9 часов: по умолчанию (24 ч) она не зависла
    run(["git", "pull", "-q", "--rebase"], ctx(boris))
    path = os.path.join(ctx(boris), "CHECK_LIST.md")
    nine_hours_ago = (datetime.now(timezone.utc) - timedelta(hours=9)).strftime("%Y-%m-%d %H:%M")
    text = re.sub(r"(2\.2 .* - anna, )\d{4}-\d{2}-\d{2} \d{2}:\d{2}( UTC)", r"\g<1>" + nine_hours_ago + r"\g<2>", read(path))
    write(path, text)
    run(["git", "commit", "-q", "-am", "test: состарить метку"], ctx(boris))
    run(["git", "push", "-q"], ctx(boris))
    code, out = plan(boris, "status")
    check("метка 9 ч при пороге 24 ч из plan.ini: не зависла", code == 0 and "ЗАВИСЛА" not in out and "порог зависшей метки 24 ч" in out, out)
    code, out = plan(boris, "release", "2.2", "--stale")
    check("--stale при пороге 24 ч отклонен", code == 1 and "не менялась 9 ч" in out, out)
    # Команда снижает порог до 8 часов в общем plan.ini
    config = os.path.join(ctx(boris), "plan.ini")
    write(config, read(config).replace("stale_hours = 24", "stale_hours = 8"))
    run(["git", "commit", "-q", "-am", "plan: stale_hours 8"], ctx(boris))
    run(["git", "push", "-q"], ctx(boris))
    code, out = plan(anna, "status")
    check("порог 8 ч из plan.ini дошел до коллеги: status anna показывает зависшую метку 2.2",
          code == 0 and "ЗАВИСЛА" in out and "порог зависшей метки 8 ч" in out, out)
    code, out = plan(boris, "release", "2.2", "--stale")
    check("release --stale снял зависшую метку", code == 0 and remote_line(boris, "2.2").startswith("- [ ] 2.2"), out)
    check("--stale: сообщение называет ветку и PR владельца метки 2.2-anna, а не того, кто снял",
          "2.2-anna" in out and "2.2-boris" not in out and "метка anna снята" in out, out)
    files, message = last_context_commit(boris)
    check("в сообщении коммита видно, чья метка снята", "снята зависшая метка anna" in message, message)
    write(config, read(config).replace("stale_hours = 8", "stale_hours = восемь"))
    code, out = run([PYTHON, os.path.join(ctx(boris), "plan.py"), "check"], boris)
    check("plan.ini с неверным порогом: check отклонен с подсказкой", code == 1 and "целым числом часов" in out, out)


def test_guards(tmp):
    print("10. Защита от ошибок")
    team = make_team(tmp, "guards")
    anna = team["anna"]
    plan(anna, "status")
    context = ctx(anna)
    write(os.path.join(context, "local.md"), "x\n")
    run(["git", "add", "local.md"], context)
    run(["git", "commit", "-q", "-m", "локальный коммит"], context)
    code, out = plan(anna, "claim")
    check("незапушенный коммит контекста: claim отклонен", code == 1 and "незапушенные коммиты" in out, out)
    run(["git", "reset", "-q", "--hard", "origin/master"], context)
    path = os.path.join(context, "CHECK_LIST.md")
    write(path, read(path) + "\n")
    code, out = plan(anna, "claim")
    check("ручная правка плана: claim отклонен", code == 1 and "незакоммиченные правки" in out, out)
    run(["git", "checkout", "-q", "--", "CHECK_LIST.md"], context)
    run(["git", "switch", "-q", "-c", "feature"], context)
    code, out = plan(anna, "claim")
    check("контекст не на основной ветке: claim отклонен", code == 1 and "должен быть на ветке master" in out, out)
    run(["git", "switch", "-q", "master"], context)
    run(["git", "checkout", "-q", "--detach"], context)
    path = os.path.join(context, "MEMORY.md")
    write(path, read(path) + "- правка\n")
    code, out = plan(anna, "claim")
    check("detached HEAD с правками: claim отклонен с подсказкой stash", code == 1 and "stash" in out, out)
    run(["git", "checkout", "-q", "--", "MEMORY.md"], context)
    run(["git", "switch", "-q", "master"], context)
    run(["git", "config", "--unset", "plan.nick"], context)
    code, out = plan(anna, "claim")
    check("нет ника: claim отклонен с подсказкой", code == 1 and "git -C .context config plan.nick" in out, out)
    run(["git", "config", "plan.nick", "anna"], context)
    write(os.path.join(anna, "work.py"), "x = 2\n")
    code, out = plan(anna, "claim")
    check("незакоммиченная работа в проекте не мешает claim",
          code == 0 and read(os.path.join(anna, "work.py")) == "x = 2\n", out)


def test_journal(tmp):
    print("11. Журнал STATUS.md: одновременные записи")
    team = make_team(tmp, "journal")
    anna = team["anna"]
    boris = team["boris"]
    for nick, clone in [("anna", anna), ("boris", boris)]:
        plan(clone, "status")
        path = os.path.join(ctx(clone), "STATUS.md")
        write(path, read(path) + f"- 2026-12-09, {nick}: запись {nick}.\n")
        run(["git", "commit", "-q", "-am", "journal " + nick], ctx(clone))
    run(["git", "push", "-q"], ctx(anna))
    code, out = run(["git", "push", "-q"], ctx(boris))
    check("push второй записи сначала отклонен", code != 0, out)
    code, out = run(["git", "pull", "-q", "--rebase"], ctx(boris))
    text = read(os.path.join(ctx(boris), "STATUS.md"))
    check("pull --rebase без конфликта, обе записи на месте",
          code == 0 and "запись anna" in text and "запись boris" in text, out)
    run(["git", "push", "-q"], ctx(boris))
    code, out = plan(anna, "status")
    journal = out.split("Последние записи журнала")[-1]
    check("status печатает последние записи журнала: обе свежие записи видны",
          code == 0 and "запись anna" in journal and "запись boris" in journal, out)


def test_hook(tmp):
    print("12. Хук Claude Code из claude-settings.example.json")
    team = make_team(tmp, "hook")
    anna = team["anna"]
    try:
        with open(os.path.join(ctx(anna), "claude-settings.example.json"), encoding="utf-8") as handle:
            settings = json.load(handle)
        command = settings["hooks"]["SessionStart"][0]["hooks"][0]["command"]
        matcher = settings["hooks"]["SessionStart"][0]["matcher"]
    except Exception as error:
        check("claude-settings.example.json читается как JSON", False, str(error))
        return
    check("claude-settings.example.json читается, matcher = compact", matcher == "compact")
    sh = find_sh()
    if sh is None:
        print("  хук не проверен: на этой машине нет sh")
        return
    hook_env = {"CLAUDE_PROJECT_DIR": sh_path(anna)}
    shutil.copy(os.path.join(ctx(anna), "FOCUS.example.md"), os.path.join(ctx(anna), "FOCUS.md"))
    code, out = run([sh, "-c", command], tmp, hook_env)
    check("хук выводит .context/FOCUS.md проекта", code == 0 and "# FOCUS" in out, out)
    os.remove(os.path.join(ctx(anna), "FOCUS.md"))
    code, out = run([sh, "-c", command], tmp, hook_env)
    check("без FOCUS.md хук подсказывает, как его создать", code == 0 and "FOCUS.example.md" in out, out)


def test_platform(tmp):
    print("13. Windows: кодировка вывода, концы строк, обертка запуска")
    team = make_team(tmp, "platform")
    anna = team["anna"]
    # Вывод в канал с кодировкой cp1252 - как у агента на Windows
    cp1252 = {"PYTHONIOENCODING": "cp1252"}
    failed = []
    last = ""
    for args in [["status"], ["claim"], ["checking", "1.1"], ["review", "1.1"]]:
        code, out = plan_env(anna, cp1252, *args)
        last = out
        if code != 0:
            failed.append(" ".join(args) + ": " + out)
    check("полный цикл пункта с выводом в cp1252 проходит без ошибок", len(failed) == 0, "\n".join(failed))
    check("кириллица в выводе читается", "Сделано: 1.1" in last, last)
    # Кодировка процесса без UTF-8 (POSIX с локалью C): кириллица в тексте коммита не должна ломать скрипт
    no_utf8 = {"LC_ALL": "C", "LANG": "C", "PYTHONCOERCECLOCALE": "0", "PYTHONUTF8": "0", "PYTHONIOENCODING": ""}
    code, out = plan_env(anna, no_utf8, "fail", "1.1")
    files, message = last_context_commit(anna)
    check("смена метки при кодировке процесса без UTF-8 проходит", code == 0 and "Сделано: 1.1" in out, out)
    check("кириллица в тексте коммита сохранилась", message.endswith("- Схема"), message)
    # План в remote и на диске - с концами строк LF, коммит меняет одну строку
    run(["git", "fetch", "-q"], ctx(anna))
    code, text = run(["git", "show", "origin/master:CHECK_LIST.md"], ctx(anna))
    code, numstat = run(["git", "show", "--numstat", "--format=", "origin/master"], ctx(anna))
    with open(os.path.join(ctx(anna), "CHECK_LIST.md"), "rb") as handle:
        raw = handle.read()
    check("в плане нет концов строк CRLF: ни в remote, ни на диске", "\r" not in text and b"\r" not in raw)
    check("коммит смены метки меняет одну строку плана", numstat.strip() == "1\t1\tCHECK_LIST.md", numstat)
    # Обертка запуска
    if os.name == "nt":
        command = ["cmd", "/c", os.path.join(ctx(anna), "plan.cmd"), "status"]
    else:
        command = [os.path.join(ctx(anna), "plan"), "status"]
    code, out = run(command, anna)
    check("обертка запускает status", code == 0 and "Твой ник" in out, out)
    code, out = run(["git", "ls-files", "-s", "plan"], ctx(anna))
    check("обертка plan в репозитории контекста исполняемая (100755)", out.startswith("100755"), out)


def test_review(tmp):
    print("14. Сбои и неверные настройки (проверка ревьюера, General_condition_review_evidence)")
    team = make_team(tmp, "review")
    anna = team["anna"]
    context = ctx(anna)
    plan(anna, "status")
    # commit не прошел: план возвращается к последнему коммиту, следующая команда работает
    hook = os.path.join(git_hooks(anna), "pre-commit")
    write(hook, "#!/bin/sh\nexit 1\n")
    os.chmod(hook, os.stat(hook).st_mode | stat.S_IEXEC)
    code, out = plan(anna, "claim", "1.1")
    code2, local = run(["git", "status", "--porcelain", "--", "CHECK_LIST.md"], context)
    check("pre-commit отклонил коммит: claim отклонен, в remote 1.1 свободен, CHECK_LIST.md без правок",
          code == 1 and "git commit" in out and remote_line(anna, "1.1").startswith("- [ ] 1.1") and local.strip() == "",
          out + local)
    os.remove(hook)
    code, out = plan(anna, "claim", "1.1")
    check("после сбоя commit повтор claim проходит", code == 0 and " - anna, " in remote_line(anna, "1.1"), out)
    # Чужой upstream: метка ушла бы туда, где ее никто не увидит
    run(["git", "push", "-q", "origin", "HEAD:refs/heads/other"], context)
    run(["git", "branch", "-q", "--set-upstream-to=origin/other"], context)
    code, out = plan(anna, "review", "1.1")
    code2, other = run(["git", "show", "origin/other:CHECK_LIST.md"], context)
    check("upstream не origin/master: команда отклонена с подсказкой, в other метка не ушла",
          code == 1 and "--set-upstream-to=origin/master" in out and "- [~] 1.1" in other, out)
    run(["git", "branch", "-q", "--set-upstream-to=origin/master"], context)
    # push.default = nothing: plan.py пушит явно в основную ветку
    run(["git", "config", "push.default", "nothing"], context)
    code, out = plan(anna, "review", "1.1")
    check("push.default = nothing не мешает: метка ушла в master", code == 0 and remote_line(anna, "1.1").startswith("- [?] 1.1"), out)
    run(["git", "config", "--unset", "push.default"], context)
    # Правки MEMORY.md и в индексе, и в файле: plan.py не выбирает версию сам
    memory = os.path.join(context, "MEMORY.md")
    original = read(memory)
    write(memory, original + "- версия в индексе\n")
    run(["git", "add", "MEMORY.md"], context)
    write(memory, original + "- версия в файле\n")
    code, out = plan(anna, "claim", "2.1")
    code2, remote_memory = run(["git", "show", "origin/master:MEMORY.md"], context)
    check("MEMORY.md с правками в индексе и в файле: claim отклонен, в remote нет ни одной версии",
          code == 1 and "и в индексе git, и в самом файле" in out and "версия в" not in remote_memory, out)
    run(["git", "add", "MEMORY.md"], context)
    code, out = plan(anna, "claim", "2.1")
    code2, remote_memory = run(["git", "show", "origin/master:MEMORY.md"], context)
    check("после git add claim отправил файл как он лежит на диске",
          code == 0 and "версия в файле" in remote_memory and "версия в индексе" not in remote_memory, out)
    # Несуществующая дата в плане: status объясняет ошибку, а не падает
    path = os.path.join(context, "CHECK_LIST.md")
    text = re.sub(r"(2\.1 .* - anna, )\d{4}-\d{2}-\d{2} \d{2}:\d{2}( UTC)", r"\g<1>2026-99-99 25:99\g<2>", read(path))
    write(path, text)
    run(["git", "commit", "-q", "-am", "test: неверная дата"], context)
    run(["git", "push", "-q"], context)
    code, out = plan(anna, "status")
    check("неверная дата в плане: status отклонен с объяснением, без traceback",
          code == 1 and "неверная дата или время" in out and "Traceback" not in out, out)


def main():
    tmp = tempfile.mkdtemp(prefix="agents_context_sync_test_")
    # Пустой глобальный конфиг git: тест не зависит от настроек машины
    empty_config = os.path.join(tmp, "empty_gitconfig")
    write(empty_config, "")
    ENV["GIT_CONFIG_GLOBAL"] = empty_config
    sections = [test_install, test_check, test_example, test_docs, test_cycle, test_rules, test_race,
                test_memory, test_stale, test_guards, test_journal, test_hook, test_platform, test_review]
    try:
        # Исключение в одном разделе не обрывает остальные: оно записывается как непройденная проверка
        for section in sections:
            try:
                section(tmp)
            except Exception:
                check(f"раздел {section.__name__} дошел до конца без исключения", False, traceback.format_exc())
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    passed = 0
    for ok in RESULTS:
        if ok:
            passed = passed + 1
    print()
    print(f"Проверок пройдено: {passed} из {len(RESULTS)}")
    if passed != len(RESULTS):
        print("Все проверки прошли: НЕТ")
        sys.exit(1)
    print("Все проверки прошли: ДА")


if __name__ == "__main__":
    main()
