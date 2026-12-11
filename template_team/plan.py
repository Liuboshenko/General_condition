#!/usr/bin/env python3
"""plan.py - общий план команды в репозитории контекста.

Репозиторий контекста (план и память команды) подключен к репозиторию проекта
подмодулем в папке .context/. Скрипт лежит в корне репозитория контекста и работает
только с ним: код проекта он не трогает, коммиты плана в историю проекта не попадают.

Метки в CHECK_LIST.md меняет только этот скрипт. Каждая команда смены метки
обновляет репозиторий контекста из remote, проверяет правила, меняет одну строку плана,
коммитит ее вместе с правками MEMORY.md и STATUS.md и пушит. Другие файлы папки контекста
скрипт не коммитит и только сообщает о них.
Если push отклонен, скрипт заново читает свежий план и повторяет попытку.

Команды запускаются из корня репозитория проекта через обертку .context/plan: она находит Python 3.8
или новее и запускает plan.py. В cmd и PowerShell на Windows обертка называется plan.cmd.

  .context/plan status            состояние плана: свои пункты, пункты коллег, свободные
  .context/plan next              первый свободный пункт
  .context/plan claim             взять первый свободный пункт: [ ] -> [~]
  .context/plan claim N.M         взять пункт N.M: [ ] -> [~]
  .context/plan checking N.M      идет автоматическая проверка: [~] или [!] -> [>_]
  .context/plan review N.M        PR открыт, работа ждет инженера: [~], [!] или [>_] -> [?]
  .context/plan fail N.M          проверка не прошла или PR вернули: [>_] или [?] -> [!]
  .context/plan done N.M          PR влит, plan.py проверяет слияние ветки N.M-НИК: [?] -> [v]
  .context/plan done N.M --accepted   работа принята без PR, слияние не проверяется (только инженер)
  .context/plan release N.M       вернуть свой пункт: -> [ ]
  .context/plan release N.M --stale   снять чужую зависшую метку (только инженер)
  .context/plan check             проверить формат плана, заполненность памяти и plan.ini, git не нужен
  .context/plan check ФАЙЛ        проверить только формат другого файла плана

Ник для меток задает инженер: git -C .context config plan.nick НИК
Общие настройки команды - plan.ini в корне репозитория контекста: порог зависшей метки stale_hours.
Нужен только Python 3.8 или новее, без сторонних библиотек.
"""

import atexit
import configparser
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone

# На Windows вывод в канал идет в кодировке системы, и кириллица ломает его. Задаем UTF-8 явно
for stream in [sys.stdout, sys.stderr]:
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="replace")

# Ответы git читаем как UTF-8 на любой системе
GIT_TEXT = {"capture_output": True, "text": True, "encoding": "utf-8", "errors": "replace"}

# Через сколько часов без смены метки пункт считается зависшим, если в plan.ini порог не задан
DEFAULT_STALE_HOURS = 24

# Общие настройки команды в корне репозитория контекста
CONFIG_NAME = "plan.ini"

# Сколько последних записей журнала STATUS.md печатает status
JOURNAL_ENTRIES = 5

# Сколько раз пробуем, если push отклонен
MAX_ATTEMPTS = 5

# Файл блокировки: в одном клоне репозитория контекста одновременно работает один plan.py.
# Лежит в папке git клона, поэтому в коммиты не попадает. Блокировку старше LOCK_STALE_MINUTES
# оставил упавший запуск, и ее можно снять
LOCK_NAME = "plan.lock"
LOCK_STALE_MINUTES = 10

# Все метки в порядке жизненного цикла
MARKS = [" ", "~", ">_", "?", "!", "v"]

MARK_NAMES = {
    " ": "свободен",
    "~": "в работе",
    ">_": "идет автоматическая проверка",
    "?": "ждет инженера: ревью PR или ручная проверка",
    "!": "проверка не прошла или PR вернули",
    "v": "готов",
}

# Метки, при которых у пункта есть владелец
OWNED_MARKS = ["~", ">_", "?", "!"]

# Метки, при которых пункт ждет действий агента. Таких пунктов у ника не больше одного
IN_WORK_MARKS = ["~", ">_", "!"]

# Команда -> (из каких меток можно перейти, какая метка станет)
TRANSITIONS = {
    "claim": ([" "], "~"),
    "checking": (["~", "!"], ">_"),
    "review": (["~", "!", ">_"], "?"),
    "fail": ([">_", "?"], "!"),
    "done": (["?"], "v"),
    "release": (["~", ">_", "?", "!"], " "),
}

# Что делать после успешной команды
NEXT_STEP = {
    "claim": "Пункт {id} твой, коллеги уже видят это в плане. Создай ветку в репозитории проекта:\n"
             "  {branch_command}\n"
             "Запиши пункт, ветку {branch} и следующий шаг в .context/FOCUS.md.",
    "checking": "Запусти проверку: {check}. Не прошла - fail {id}. "
                "Прошла - отправь ветку {branch}, открой PR в основную ветку проекта и выполни review {id}.",
    "review": "Пункт {id} ждет инженера. Если PR из ветки {branch} еще не открыт - открой его.\n"
              "Ждать не нужно: возьми следующий пункт командой claim.\n"
              "PR влит - done {id}: plan.py проверит слияние ветки {branch}. "
              "PR вернули - сначала доведи текущий пункт до review, потом fail {id}.",
    "fail": "Исправь работу в ветке {branch}: git switch {branch}. Потом checking {id} или review {id}.",
    "done": "Пункт {id} готов. Удали ветку в репозитории проекта: git branch -d {branch}. Обнови .context/FOCUS.md.",
    "release": "Пункт {id} снова свободен. Если по нему был открыт PR - закрой его. "
               "Ветку {branch} в репозитории проекта удали или оставь у себя.",
    "release_stale": "Пункт {id} снова свободен, метка {owner} снята. Ветка {branch} и PR из нее, если он открыт, "
                     "принадлежат {owner}: договоритесь, закрыть PR или довести его, пока пункт не взял кто-то другой.",
}

# Слова в ответе git, которые значат: remote изменился, нужно повторить
RETRY_WORDS = ["rejected", "fetch first", "non-fast-forward", "failed to update", "cannot lock", "failed to lock"]

TIME_FORMAT = "%Y-%m-%d %H:%M"

ITEM_RE = re.compile(r"^- \[(?P<mark> |~|>_|\?|!|v)\] (?P<id>\d+\.(?:\d+|all)) (?P<rest>.+)$")
OWNER_RE = re.compile(r"^(?P<body>.+) - (?P<nick>[A-Za-z0-9_-]+), (?P<when>\d{4}-\d{2}-\d{2} \d{2}:\d{2}) UTC$")
BODY_RE = re.compile(r"^(?P<title>.+?)(?: \(после (?P<deps>[^()]+)\))? \(проверка: (?P<check>.+)\)$")
SUB_RE = re.compile(r"^  - (?P<id>\d+\.\d+) (?P<title>.+)$")
ID_RE = re.compile(r"^\d+\.(?:\d+|all)$")
NICK_RE = re.compile(r"^[A-Za-z0-9_-]+$")

MEMORY_DIR = os.path.dirname(os.path.realpath(__file__))
PLAN_NAME = "CHECK_LIST.md"
PLAN_FILE = os.path.join(MEMORY_DIR, PLAN_NAME)

# Файлы, которые инженер заполняет при первой настройке. STYLE.md необязательный: его удаляют, если общего стиля нет
SETUP_FILES = ["AGENTS.md", "CHECK_LIST.md", "MEMORY.md", "STATUS.md", "STYLE.md"]
OPTIONAL_SETUP_FILES = ["STYLE.md"]

# Файлы, которые plan.py отправляет вместе с меткой. Остальные файлы папки контекста он не коммитит
SENT_FILES = ["CHECK_LIST.md", "MEMORY.md", "STATUS.md"]
PLACEHOLDER_RE = re.compile(r"<[^<>\n]+>")
NOTE_MARK = "> Пояснение:"


def stop(message):
    """Печатаем ошибку и выходим с кодом 1."""
    print("ОШИБКА: " + message)
    sys.exit(1)


def now_utc():
    """Текущее время UTC с точностью до минуты."""
    return datetime.now(timezone.utc).replace(second=0, microsecond=0)


def hours_since(when):
    """Сколько полных часов прошло с момента when (строка ГГГГ-ММ-ДД ЧЧ:ММ в UTC)."""
    moment = datetime.strptime(when, TIME_FORMAT).replace(tzinfo=timezone.utc)
    delta = now_utc() - moment
    return int(delta.total_seconds() // 3600)


def marks_text(marks):
    """Список меток для сообщений: [~], [!]."""
    parts = []
    for mark in marks:
        parts.append("[" + mark + "]")
    return ", ".join(parts)


def stale_hours():
    """Порог зависшей метки в часах: plan.ini, секция [plan], ключ stale_hours. Нет файла или ключа - 24."""
    path = os.path.join(MEMORY_DIR, CONFIG_NAME)
    if not os.path.exists(path):
        return DEFAULT_STALE_HOURS
    config = configparser.ConfigParser()
    try:
        config.read(path, encoding="utf-8")
    except configparser.Error as error:
        stop(f"{CONFIG_NAME} не читается: {error}")
    value = config.get("plan", "stale_hours", fallback="").strip()
    if value == "":
        return DEFAULT_STALE_HOURS
    if not value.isdigit() or int(value) < 1:
        stop(f"в {CONFIG_NAME} stale_hours должен быть целым числом часов от 1, а сейчас: {value}")
    return int(value)


def journal_tail(count):
    """Последние count записей журнала STATUS.md: строки '- ' после заголовка '## Журнал'."""
    path = os.path.join(MEMORY_DIR, "STATUS.md")
    if not os.path.exists(path):
        return []
    # Журнал только показываем, поэтому байты не в UTF-8 заменяем, а не останавливаемся
    with open(path, encoding="utf-8", errors="replace") as handle:
        lines = handle.read().split("\n")
    # Если заголовка нет, журналом считаем весь файл
    start = 0
    for index in range(len(lines)):
        if lines[index].strip() == "## Журнал":
            start = index + 1
    entries = []
    for line in lines[start:]:
        if line.startswith("- "):
            entries.append(line)
    return entries[-count:]


# --- Разбор плана ---

def parse_item(line, number, errors):
    """Разбираем строку пункта. При ошибке пишем ее в errors и возвращаем None."""
    match = ITEM_RE.match(line)
    if match is None:
        errors.append(f"строка {number}: неизвестная метка или номер пункта: {line}")
        return None
    item = {
        "line": number,
        "id": match.group("id"),
        "mark": match.group("mark"),
        "nick": None,
        "when": None,
        "deps": [],
        "subitems": [],
    }
    rest = match.group("rest")
    owner = OWNER_RE.match(rest)
    if owner is not None:
        item["nick"] = owner.group("nick")
        item["when"] = owner.group("when")
        rest = owner.group("body")
        # Цифры на месте, но дата может не существовать: 2026-99-99 25:99
        try:
            datetime.strptime(item["when"], TIME_FORMAT)
        except ValueError:
            errors.append(f"строка {number}: неверная дата или время {item['when']} UTC - "
                          f"нужно ГГГГ-ММ-ДД ЧЧ:ММ, например 2026-12-09 14:05: {line}")
    body = BODY_RE.match(rest)
    if body is None:
        if re.search(r"\) - ", rest) is not None:
            errors.append(f"строка {number}: после (проверка: ...) нужно ' - ник, ГГГГ-ММ-ДД ЧЧ:ММ UTC': {line}")
        else:
            errors.append(f"строка {number}: в конце строки нет (проверка: ...): {line}")
        return None
    item["title"] = body.group("title")
    item["check"] = body.group("check")
    if body.group("deps") is not None:
        for part in body.group("deps").split(","):
            item["deps"].append(part.strip())
    if "(после" in item["title"]:
        errors.append(f"строка {number}: не разобрать (после ...) - нужны номера через запятую: {line}")
    if item["mark"] == " " and item["nick"] is not None:
        errors.append(f"строка {number}: у свободного пункта не должно быть ника и времени")
    if item["mark"] != " " and item["nick"] is None:
        errors.append(f"строка {number}: у метки [{item['mark']}] нужны ник и время: ' - ник, ГГГГ-ММ-ДД ЧЧ:ММ UTC'")
    return item


def parse_plan(lines):
    """Разбираем план. Возвращаем пункты, подпункты групп (номер -> группа) и ошибки."""
    items = []
    sub_ids = {}
    errors = []
    in_code = False
    group = None
    for index in range(len(lines)):
        line = lines[index]
        number = index + 1
        # Блоки кода пропускаем: там бывают примеры строк
        if line.startswith("```"):
            in_code = not in_code
            group = None
            continue
        if in_code:
            continue
        # Строка пункта
        if line.startswith("- ["):
            item = parse_item(line, number, errors)
            group = None
            if item is not None:
                items.append(item)
                if item["id"].endswith(".all"):
                    group = item
            continue
        # Подпункт с меткой - ошибка
        if line.startswith(" ") and line.lstrip().startswith("- ["):
            errors.append(f"строка {number}: у подпункта группы не должно быть метки: {line}")
            group = None
            continue
        # Подпункт группы
        sub = SUB_RE.match(line)
        if sub is not None:
            sub_id = sub.group("id")
            if group is None:
                errors.append(f"строка {number}: подпункт {sub_id} должен стоять сразу под строкой группы N.all")
            elif sub_id.split(".")[0] != group["id"].split(".")[0]:
                errors.append(f"строка {number}: подпункт {sub_id} не из группы {group['id']}")
            else:
                if sub_id in sub_ids:
                    errors.append(f"строка {number}: номер {sub_id} уже есть выше")
                group["subitems"].append(sub_id)
                sub_ids[sub_id] = group["id"]
            continue
        if group is not None and line.startswith("  - "):
            errors.append(f"строка {number}: у подпункта нет номера N.M: {line}")
        group = None
    return items, sub_ids, errors


def validate(items, sub_ids, errors):
    """Проверяем связи между пунктами: номера, зависимости, группы."""
    seen = {}
    for item in items:
        item_id = item["id"]
        if item_id in seen or item_id in sub_ids:
            errors.append(f"строка {item['line']}: номер {item_id} уже есть в плане")
        for dep in item["deps"]:
            if ID_RE.match(dep) is None:
                errors.append(f"строка {item['line']}: непонятная зависимость '{dep}' - нужен номер N.M или N.all")
            elif dep in sub_ids:
                errors.append(f"строка {item['line']}: {dep} - подпункт группы, зависеть можно только от группы {sub_ids[dep]}")
            elif dep not in seen:
                errors.append(f"строка {item['line']}: зависимость {dep} должна стоять выше по файлу")
            elif item["mark"] != " " and seen[dep]["mark"] != "v":
                # plan.py дает взять пункт, только когда все зависимости готовы, а [v] не снимается.
                # Значит, метки правили вручную
                errors.append(f"строка {item['line']}: пункт {item_id} уже взят ([{item['mark']}]), "
                              f"а его зависимость {dep} не готова ([{seen[dep]['mark']}]). Метки меняет только plan.py")
        if item_id.endswith(".all") and len(item["subitems"]) == 0:
            errors.append(f"строка {item['line']}: у группы {item_id} нет подпунктов")
        seen[item_id] = item
    if len(items) == 0:
        errors.append("в файле нет ни одного пункта: строка пункта начинается с '- [ ] N.M Название'")
    # В работе у одного ника один пункт. plan.py нарушить это не дает, значит, метки правили вручную
    in_work = {}
    for item in items:
        if item["mark"] in IN_WORK_MARKS and item["nick"] is not None:
            if item["nick"] not in in_work:
                in_work[item["nick"]] = []
            in_work[item["nick"]].append(item)
    for nick in in_work:
        if len(in_work[nick]) > 1:
            ids = []
            for item in in_work[nick]:
                ids.append(item["id"])
            errors.append(f"строка {in_work[nick][1]['line']}: у ника {nick} в работе пункты {', '.join(ids)}, "
                          f"а в работе у одного ника один пункт. Метки меняет только plan.py")


def load_plan(path):
    """Читаем файл плана. Возвращаем строки, пункты, подпункты и ошибки."""
    if not os.path.exists(path):
        stop(f"нет файла плана: {path}")
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except UnicodeDecodeError:
        stop(f"файл плана {path} не в кодировке UTF-8. Сохраните его в UTF-8 и повторите команду")
    lines = text.split("\n")
    items, sub_ids, errors = parse_plan(lines)
    validate(items, sub_ids, errors)
    return lines, items, sub_ids, errors


def load_plan_or_stop(path):
    """Читаем план. Если в нем ошибки формата - останавливаемся."""
    lines, items, sub_ids, errors = load_plan(path)
    if len(errors) > 0:
        print("План с ошибками формата:")
        for error in errors:
            print("  " + error)
        stop("исправить план должен инженер, который его правил. Проверка: .context/plan check")
    return lines, items, sub_ids


def write_plan(path, lines):
    """Записываем план обратно, сохраняя все остальные строки."""
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(lines))


def find_item(items, sub_ids, item_id):
    """Находим пункт по номеру."""
    if item_id in sub_ids:
        group = sub_ids[item_id]
        stop(f"{item_id} - подпункт группы {group}. Группа берется только целиком: {group}")
    for item in items:
        if item["id"] == item_id:
            return item
    stop(f"пункта {item_id} нет в плане")


def waiting_for(item, items):
    """Номера зависимостей пункта, которые еще не готовы ([v])."""
    marks = {}
    for other in items:
        marks[other["id"]] = other["mark"]
    waiting = []
    for dep in item["deps"]:
        if marks.get(dep) != "v":
            waiting.append(dep)
    return waiting


def first_free(items):
    """Первый сверху пункт [ ], у которого все зависимости готовы."""
    for item in items:
        if item["mark"] == " " and len(waiting_for(item, items)) == 0:
            return item
    return None


def render(item, mark, nick, when):
    """Собираем строку пункта в единственно правильном формате."""
    line = f"- [{mark}] {item['id']} {item['title']}"
    if len(item["deps"]) > 0:
        line = line + " (после " + ", ".join(item["deps"]) + ")"
    line = line + f" (проверка: {item['check']})"
    if mark != " ":
        line = line + f" - {nick}, {when} UTC"
    return line


# --- git ---

def git(args, root, check=True, input_text=None):
    """Запускаем git. input_text уходит в stdin в UTF-8. При check=True ошибка git останавливает скрипт."""
    result = subprocess.run(["git"] + args, cwd=root, input=input_text, **GIT_TEXT)
    if check and result.returncode != 0:
        stop("не прошла команда git " + " ".join(args) + "\n" + result.stdout + result.stderr)
    return result


def repo_root():
    """Корень репозитория контекста. plan.py должен лежать именно в нем."""
    result = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=MEMORY_DIR, **GIT_TEXT)
    if result.returncode != 0:
        stop(f"папка {MEMORY_DIR} не в git-репозитории. Если папка .context пустая, "
             f"выполни в корне проекта: git submodule update --init")
    root = os.path.realpath(result.stdout.strip())
    if root != MEMORY_DIR:
        stop("plan.py должен лежать в корне репозитория контекста (подмодуль .context), а лежит в подпапке репозитория " + root)
    return root


def lock_age(path):
    """Возраст файла блокировки в минутах. None - файла нет (в том числе его только что удалил другой запуск)."""
    try:
        return int((time.time() - os.path.getmtime(path)) // 60)
    except OSError:
        return None


def take_lock(root):
    """Один plan.py на клон: второй запуск в том же клоне останавливается, а не затирает метку первого."""
    path = git(["rev-parse", "--git-path", LOCK_NAME], root).stdout.strip()
    if not os.path.isabs(path):
        path = os.path.join(root, path)
    busy = (f"в этом клоне репозитория контекста уже работает другой plan.py (файл блокировки {path}). "
            f"Дождись, пока он закончит, и повтори команду")
    minutes = lock_age(path)
    if minutes is not None:
        if minutes < LOCK_STALE_MINUTES:
            stop(busy + ". Если plan.py не запущен, удали этот файл")
        # Такую блокировку оставил запуск, который упал или был прерван
        try:
            os.remove(path)
        except OSError:
            pass
        print(f"Снял старую блокировку plan.py: ей {minutes} мин.")
    token = f"{os.getpid()} {now_utc().strftime(TIME_FORMAT)} UTC\n"
    try:
        handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        stop(busy)
    os.write(handle, token.encode("utf-8"))
    os.close(handle)
    atexit.register(release_lock, path, token)


def release_lock(path, token):
    """Снимаем свою блокировку при любом выходе: успех, stop() или исключение. Чужую не трогаем."""
    try:
        with open(path, encoding="utf-8") as handle:
            if handle.read() != token:
                return
        os.remove(path)
    except OSError:
        pass


def project_info(root):
    """Корень репозитория проекта и его основная ветка. Пустые строки, если контекст не подключен подмодулем."""
    project = git(["rev-parse", "--show-superproject-working-tree"], root, check=False).stdout.strip()
    if project == "":
        return "", ""
    result = subprocess.run(["git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD"],
                            cwd=project, **GIT_TEXT)
    main_branch = ""
    if result.returncode == 0:
        main_branch = result.stdout.strip().split("/", 1)[1]
    return project, main_branch


def get_nick(root):
    """Ник из git config plan.nick репозитория контекста."""
    nick = git(["config", "plan.nick"], root, check=False).stdout.strip()
    if nick == "":
        stop("не задан ник. Инженер задает его один раз: git -C .context config plan.nick НИК")
    if NICK_RE.match(nick) is None:
        stop("в нике можно использовать только латинские буквы, цифры, _ и -")
    return nick


def check_branch(root):
    """Репозиторий контекста на основной ветке с upstream. Возвращаем имя ветки."""
    result = git(["symbolic-ref", "--short", "refs/remotes/origin/HEAD"], root, check=False)
    if result.returncode != 0:
        stop("не знаю основную ветку репозитория контекста. Выполни: git -C .context remote set-head origin --auto")
    main_branch = result.stdout.strip().split("/", 1)[1]
    current = git(["rev-parse", "--abbrev-ref", "HEAD"], root).stdout.strip()
    # После clone с подмодулями репозиторий контекста стоит не на ветке (detached HEAD)
    if current == "HEAD":
        changed = git(["status", "--porcelain", "--untracked-files=no"], root).stdout.strip()
        if changed != "":
            stop("репозиторий контекста не на ветке (detached HEAD), и в нем есть правки. "
                 "Сохрани их: git -C .context stash, затем повтори команду")
        git(["switch", main_branch], root)
        print(f"Репозиторий контекста был не на ветке (так бывает после clone с подмодулями). "
              f"Переключил на ветку {main_branch}.")
        current = main_branch
    if current != main_branch:
        stop(f"репозиторий контекста должен быть на ветке {main_branch}, а сейчас на ветке {current}. "
             f"Выполни: git -C .context switch {main_branch}")
    upstream = git(["rev-parse", "--abbrev-ref", "@{u}"], root, check=False)
    if upstream.returncode != 0:
        stop(f"у ветки {current} репозитория контекста нет upstream. Выполни: git -C .context push -u origin {current}")
    # План команды лежит в origin/ОСНОВНАЯ. С другим upstream метка уйдет туда, где коллеги ее не увидят
    expected = "origin/" + main_branch
    if upstream.stdout.strip() != expected:
        stop(f"ветка {current} репозитория контекста получает изменения из {upstream.stdout.strip()}, "
             f"а план команды лежит в {expected}. Выполни: git -C .context branch --set-upstream-to={expected}")
    return main_branch


def check_clean(root):
    """Нет незапушенных коммитов контекста и нет ручных правок плана."""
    unpushed = git(["rev-list", "--count", "@{u}..HEAD"], root).stdout.strip()
    if unpushed != "0":
        stop(f"в репозитории контекста есть незапушенные коммиты: {unpushed}. "
             f"Коммиты контекста делает только plan.py и сразу пушит. Посмотри их: git -C .context log @{{u}}..HEAD")
    changed = git(["status", "--porcelain", "--", PLAN_NAME], root).stdout.strip()
    if changed != "":
        stop(f"в {PLAN_NAME} есть незакоммиченные правки. Метки меняет только plan.py, "
             f"а новые пункты инженер коммитит отдельно (README.md, раздел 4)")
    # Правки памяти уходят вместе с меткой целиком, как файл лежит на диске. Если часть правок
    # уже в индексе git, а часть нет, непонятно, какую версию человек хотел отправить
    for name in SENT_FILES:
        if name == PLAN_NAME:
            continue
        state = git(["status", "--porcelain", "--", name], root).stdout
        if len(state) >= 2 and state[0] in ["M", "A"] and state[1] in ["M", "D"]:
            stop(f"в {name} есть правки и в индексе git, и в самом файле. plan.py отправляет файл целиком, "
                 f"как он лежит на диске. Оставь одну версию: отправить файл как есть - git -C .context add {name}, "
                 f"оставить версию из индекса - git -C .context restore {name}. Затем повтори команду")


def sync(root):
    """Берем свежее состояние remote. Незакоммиченные правки памяти сохраняются (--autostash)."""
    result = git(["pull", "--rebase", "--autostash"], root, check=False)
    if result.returncode != 0:
        stop("git pull --rebase в репозитории контекста не прошел, нужен разбор вручную: git -C .context status\n"
             + result.stdout + result.stderr)
    # git pull завершается успешно, даже если твои правки конфликтуют с правками коллег
    unmerged = git(["-c", "core.quotePath=false", "diff", "--name-only", "--diff-filter=U"], root).stdout.split("\n")
    unmerged = drop_empty(unmerged)
    if len(unmerged) > 0:
        stop("твои незакоммиченные правки конфликтуют с правками коллег в файлах: " + ", ".join(unmerged) + ". "
             "Нужен разбор вручную: оставь в файле нужный текст и удали строки-маркеры <<<<<<<, ======= и >>>>>>>, "
             "затем выполни git -C .context add ФАЙЛ и git -C .context stash drop. После этого повтори команду")


def drop_empty(names):
    """Убираем пустые строки из списка имен."""
    result = []
    for name in names:
        if name.strip() != "":
            result.append(name.strip())
    return result


def sent_files(root):
    """Файлы памяти, которые есть в папке контекста и уходят вместе с меткой."""
    names = []
    for name in SENT_FILES:
        if os.path.exists(os.path.join(root, name)):
            names.append(name)
    return names


def changed_names(root, paths):
    """Измененные и новые файлы по git status. paths - только эти пути, пустой список - все файлы."""
    args = ["-c", "core.quotePath=false", "status", "--porcelain", "--untracked-files=all"]
    if len(paths) > 0:
        args = args + ["--"] + paths
    names = []
    for line in git(args, root).stdout.split("\n"):
        if len(line) > 3:
            name = line[3:]
            if " -> " in name:
                name = name.split(" -> ")[1]
            names.append(name.strip('"'))
    return names


def undo_commit(root):
    """Отменяем свой последний коммит. Правки памяти остаются, план - как в HEAD."""
    git(["reset", "--soft", "HEAD~1"], root)
    git(["checkout", "HEAD", "--", PLAN_NAME], root)


# --- Проверка слияния перед done ---

def pr_states(project, branch):
    """Состояния PR из ветки branch по данным gh: MERGED, OPEN, CLOSED. Пустой список - gh нет или он не ответил."""
    if shutil.which("gh") is None:
        return []
    env = dict(os.environ)
    env["GH_PROMPT_DISABLED"] = "1"
    try:
        result = subprocess.run(["gh", "pr", "list", "--head", branch, "--state", "all", "--json", "state",
                                 "--jq", ".[].state"], cwd=project, env=env, timeout=60, **GIT_TEXT)
    except (OSError, subprocess.TimeoutExpired):
        return []
    if result.returncode != 0:
        return []
    return drop_empty(result.stdout.split("\n"))


def check_merged(project, project_main, item_id, branch):
    """done - только после слияния ветки пункта в основную ветку проекта. Сначала спрашиваем gh, затем git."""
    accepted = f"Если работу приняли без PR, инженер выполняет: .context/plan done {item_id} --accepted"
    if project == "":
        stop("контекст не подключен подмодулем к репозиторию проекта, слияние ветки не проверить. " + accepted)
    states = pr_states(project, branch)
    if "MERGED" in states:
        print(f"Проверка слияния: PR из ветки {branch} влит (по данным gh).")
        return
    if len(states) > 0:
        stop(f"PR из ветки {branch} не влит, состояние PR: {', '.join(states)}. done - только после слияния PR. " + accepted)
    # gh нет или он не знает этот репозиторий: проверяем через git
    if project_main == "":
        stop("не знаю основную ветку репозитория проекта, слияние ветки не проверить. "
             "Выполни в корне проекта: git remote set-head origin --auto")
    fetch = git(["fetch", "-q", "origin", project_main], project, check=False)
    if fetch.returncode != 0:
        stop(f"не удалось получить ветку {project_main} проекта из remote:\n" + fetch.stdout + fetch.stderr)
    main_tip = git(["rev-parse", "FETCH_HEAD"], project).stdout.strip()
    # Ветка пункта: сначала своя локальная, затем из remote
    tip = git(["rev-parse", "-q", "--verify", "refs/heads/" + branch], project, check=False).stdout.strip()
    if tip == "":
        remote = git(["fetch", "-q", "origin", branch], project, check=False)
        if remote.returncode == 0:
            tip = git(["rev-parse", "FETCH_HEAD"], project).stdout.strip()
    if tip == "":
        stop(f"ветки {branch} нет ни в репозитории проекта, ни в remote: не видно, что работа влита. " + accepted)
    merged = git(["merge-base", "--is-ancestor", tip, main_tip], project, check=False)
    if merged.returncode != 0:
        stop(f"ветка {branch} не влита в {project_main}. done - только после слияния PR. "
             f"Если PR влит через squash или rebase, git этого не видит: проверь PR. " + accepted)
    # Последний коммит ветки должен попасть в основную ветку через merge PR, а не лежать в ней обычным коммитом
    first_parent = git(["rev-list", "--first-parent", main_tip], project).stdout.split("\n")
    if tip in first_parent:
        stop(f"последний коммит ветки {branch} лежит в {project_main} как обычный коммит, а не через merge PR: "
             f"в ветке нет своих коммитов или ее влили без merge-коммита. " + accepted)
    print(f"Проверка слияния: ветка {branch} влита в {project_main} (по данным git).")


# --- Команды ---

def check_allowed(command, item, items, nick, stale):
    """Проверяем, что команду можно выполнить для этого пункта."""
    allowed, new_mark = TRANSITIONS[command]
    item_id = item["id"]
    # Чужой пункт менять нельзя. Исключение одно: снятие зависшей метки (--stale)
    if command != "claim" and not stale and item["nick"] is not None and item["nick"] != nick:
        stop(f"пункт {item_id} принадлежит {item['nick']}, а твой ник {nick}. Чужие метки не трогаем")
    if item["mark"] not in allowed:
        owner = ""
        if item["nick"] is not None:
            owner = ", " + item["nick"]
        stop(f"у пункта {item_id} метка [{item['mark']}] ({MARK_NAMES[item['mark']]}{owner}). "
             f"Команда {command} работает только с метками {marks_text(allowed)}")
    if command == "claim":
        waiting = waiting_for(item, items)
        if len(waiting) > 0:
            stop(f"пункт {item_id} ждет зависимостей: {', '.join(waiting)}. Их метки должны быть [v]")
    if stale:
        if item["nick"] == nick:
            stop("это твоя метка, снимай ее без --stale")
        age = hours_since(item["when"])
        threshold = stale_hours()
        if age < threshold:
            stop(f"метка пункта {item_id} не менялась {age} ч. "
                 f"Снять чужую метку можно, только если она не менялась {threshold} ч или дольше ({CONFIG_NAME})")
        return
    # В работе у одного ника не больше одного пункта
    if new_mark in IN_WORK_MARKS:
        for other in items:
            if other["id"] != item_id and other["nick"] == nick and other["mark"] in IN_WORK_MARKS:
                stop(f"у тебя уже есть пункт {other['id']} [{other['mark']}] в работе, а в работе у одного ника один пункт. "
                     f"Сначала доведи {other['id']} до review (PR открыт) или верни его: release {other['id']}")


def change_mark(command, item_id, stale, accepted):
    """Меняем метку пункта: свежий план, проверка правил, коммит, push, повтор при отказе."""
    root = repo_root()
    take_lock(root)
    nick = get_nick(root)
    main_branch = check_branch(root)
    check_clean(root)
    new_mark = TRANSITIONS[command][1]
    project, project_main = project_info(root)
    merge_checked = False
    attempt = 1
    while attempt <= MAX_ATTEMPTS:
        sync(root)
        lines, items, sub_ids = load_plan_or_stop(PLAN_FILE)
        if item_id is None:
            item = first_free(items)
            if item is None:
                stop("свободных пунктов нет: все заняты или ждут зависимостей. Посмотри: .context/plan status")
        else:
            item = find_item(items, sub_ids, item_id)
        check_allowed(command, item, items, nick, stale)
        # done ставит [v] только после слияния ветки пункта. Проверяем один раз, повтор push ее не меняет
        if command == "done" and not accepted and not merge_checked:
            check_merged(project, project_main, item["id"], item["id"] + "-" + nick)
            merge_checked = True
        when = now_utc().strftime(TIME_FORMAT)
        lines[item["line"] - 1] = render(item, new_mark, nick, when)
        write_plan(PLAN_FILE, lines)
        # Вместе с меткой уходят только правки памяти: MEMORY.md и STATUS.md
        sent = sent_files(root)
        others = []
        for name in changed_names(root, sent):
            if name != PLAN_NAME:
                others.append(name)
        message = f"plan: {item['id']} [{new_mark}] {nick} - {item['title']}"
        if stale:
            message = message + f" (снята зависшая метка {item['nick']})"
        if accepted:
            message = message + " (--accepted: принято без проверки слияния)"
        if len(others) > 0:
            message = message + " (+ память: " + ", ".join(others) + ")"
        # Текст коммита с кириллицей - через stdin: аргументы командной строки зависят от кодировки системы
        commit = git(["commit", "-F", "-", "--"] + sent, root, check=False, input_text=message)
        if commit.returncode != 0:
            # Метка не ушла. Возвращаем план к последнему коммиту, иначе следующая команда споткнется о правку
            git(["checkout", "HEAD", "--", PLAN_NAME], root)
            stop("git commit в репозитории контекста не прошел, метка не изменилась. Ответ git:\n"
                 + commit.stdout + commit.stderr)
        # Push явно в основную ветку: настройки push.default у инженеров разные
        push = git(["push", "origin", "HEAD:refs/heads/" + main_branch], root, check=False)
        if push.returncode == 0:
            print(f"Сделано: {item['id']} [{item['mark']}] -> [{new_mark}], ник {nick}")
            if len(others) > 0:
                print("Вместе с меткой отправлены правки памяти: " + ", ".join(others))
            left = []
            for name in changed_names(root, []):
                if name not in SENT_FILES:
                    left.append(name)
            if len(left) > 0:
                print("В папке контекста есть другие изменения, plan.py их не отправил: " + ", ".join(left[:10]))
                print("Их коммитит инженер, если они нужны команде. Посторонние файлы в папку контекста не кладите.")
            # Ветка пункта принадлежит его владельцу. При --stale это не тот, кто снял метку
            owner = nick
            if item["nick"] is not None:
                owner = item["nick"]
            branch = item["id"] + "-" + owner
            if project_main != "":
                branch_command = f"git fetch origin && git switch -c {branch} origin/{project_main}"
            else:
                branch_command = f"git switch -c {branch} от свежей основной ветки репозитория проекта"
            step = command
            if stale:
                step = "release_stale"
            print(NEXT_STEP[step].format(id=item["id"], check=item["check"], branch=branch,
                                         branch_command=branch_command, owner=owner))
            return
        undo_commit(root)
        output = push.stdout + push.stderr
        retry = False
        for word in RETRY_WORDS:
            if word in output:
                retry = True
        if not retry:
            stop("push не прошел, и это не гонка с другим агентом. Ответ git:\n" + output)
        attempt = attempt + 1
        if attempt <= MAX_ATTEMPTS:
            print(f"push отклонен: remote изменился. Читаю свежий план, попытка {attempt} из {MAX_ATTEMPTS}")
    stop(f"не удалось запушить за {MAX_ATTEMPTS} попыток. Повтори команду позже")


def show_status():
    """Где лежат репозитории, сводка по блокам, свои пункты, пункты коллег, что можно брать."""
    root = repo_root()
    take_lock(root)
    main_branch = check_branch(root)
    sync(root)
    lines, items, sub_ids = load_plan_or_stop(PLAN_FILE)
    project, project_main = project_info(root)
    nick = git(["config", "plan.nick"], root, check=False).stdout.strip()
    if project == "":
        print(f"Репозиторий контекста:  {root}, ветка {main_branch}")
        print("Репозиторий проекта:    не найден - контекст не подключен подмодулем")
    else:
        print(f"Репозиторий контекста:  {os.path.relpath(root, project)}, ветка {main_branch}")
        if project_main == "":
            print(f"Репозиторий проекта:    {project}, основная ветка не известна")
        else:
            print(f"Репозиторий проекта:    {project}, основная ветка {project_main}")
    if nick == "":
        print("Твой ник:               не задан (инженер задает: git -C .context config plan.nick НИК)")
    else:
        print(f"Твой ник:               {nick}")
    print()

    # Считаем метки по блокам
    blocks = []
    counts = {}
    for item in items:
        block = item["id"].split(".")[0]
        if block not in counts:
            blocks.append(block)
            counts[block] = {}
            for mark in MARKS:
                counts[block][mark] = 0
        counts[block][item["mark"]] = counts[block][item["mark"]] + 1
    header = f"{'Блок':<6}"
    for mark in MARKS:
        header = header + f"{'[' + mark + ']':>6}"
    print(header)
    print("-" * len(header))
    for block in blocks:
        row = f"{block:<6}"
        for mark in MARKS:
            row = row + f"{counts[block][mark]:>6}"
        print(row)
    print()

    # Свои пункты: что в работе, что на ревью
    mine_work = []
    mine_review = []
    for item in items:
        if nick != "" and item["nick"] == nick:
            if item["mark"] in IN_WORK_MARKS:
                mine_work.append(f"{item['id']} [{item['mark']}]")
            if item["mark"] == "?":
                mine_review.append(item["id"])
    print("Твои пункты:")
    if len(mine_work) == 0:
        print("  в работе:   нет - можно брать новый пункт: claim")
    else:
        print("  в работе:   " + ", ".join(mine_work) + " - продолжай его")
    if len(mine_review) == 0:
        print("  на ревью:   нет")
    else:
        print("  на ревью:   " + ", ".join(mine_review) + " - когда PR влит: done N.M, plan.py проверит слияние")
    print()

    # Все пункты с владельцем и зависшие метки
    threshold = stale_hours()
    print(f"Пункты с владельцем (порог зависшей метки {threshold} ч, {CONFIG_NAME}):")
    found = False
    for item in items:
        if item["mark"] in OWNED_MARKS:
            found = True
            age = hours_since(item["when"])
            note = ""
            if age >= threshold:
                note = f"   ЗАВИСЛА: метка не менялась {threshold} ч или дольше"
            print(f"  {item['id']:<7} [{item['mark']}]{'':<3}{item['nick']:<12} {age} ч назад{note}")
    if not found:
        print("  нет")
    print()

    # Что можно брать и что ждет зависимостей
    free_now = []
    waiting = []
    for item in items:
        if item["mark"] == " ":
            missing = waiting_for(item, items)
            if len(missing) == 0:
                free_now.append(item["id"])
            else:
                waiting.append(item["id"] + " (ждет " + ", ".join(missing) + ")")
    if len(free_now) == 0:
        print("Можно брать сейчас:  нет")
    else:
        print("Можно брать сейчас:  " + ", ".join(free_now))
    if len(waiting) == 0:
        print("Ждут зависимостей:   нет")
    else:
        print("Ждут зависимостей:   " + ", ".join(waiting))
    print()

    # Свежие события команды: последние записи журнала
    entries = journal_tail(JOURNAL_ENTRIES)
    print(f"Последние записи журнала STATUS.md ({len(entries)} из последних {JOURNAL_ENTRIES}):")
    if len(entries) == 0:
        print("  нет")
    for entry in entries:
        print("  " + entry)


def show_next():
    """Первый свободный пункт, без захвата."""
    root = repo_root()
    take_lock(root)
    check_branch(root)
    sync(root)
    lines, items, sub_ids = load_plan_or_stop(PLAN_FILE)
    item = first_free(items)
    if item is None:
        print("Свободных пунктов нет: все заняты или ждут зависимостей.")
        return
    print(f"{item['id']} {item['title']} (проверка: {item['check']})")


def setup_report():
    """Сколько плейсхолдеров <...> и блоков пояснений осталось в файлах для заполнения и каких файлов нет."""
    placeholders = 0
    notes = 0
    details = []
    missing = []
    for name in SETUP_FILES:
        path = os.path.join(MEMORY_DIR, name)
        if not os.path.exists(path):
            if name not in OPTIONAL_SETUP_FILES:
                missing.append(name)
            continue
        with open(path, encoding="utf-8", errors="replace") as handle:
            text = handle.read()
        found = len(PLACEHOLDER_RE.findall(text))
        blocks = 0
        for line in text.split("\n"):
            if line.startswith(NOTE_MARK):
                blocks = blocks + 1
        placeholders = placeholders + found
        notes = notes + blocks
        if found > 0 or blocks > 0:
            details.append(f"{name}: плейсхолдеров {found}, блоков пояснений {blocks}")
    print()
    print("Первая настройка (файлы " + ", ".join(SETUP_FILES) + "):")
    if len(missing) > 0:
        print("  нет файлов:               " + ", ".join(missing))
    print(f"  плейсхолдеров <...>:      {placeholders}")
    print(f"  блоков '> Пояснение:':    {notes}")
    for line in details:
        print("    " + line)
    if placeholders == 0 and notes == 0 and len(missing) == 0:
        print("  настройка закончена:      ДА")
    else:
        print("  настройка закончена:      НЕТ")
    print(f"Порог зависшей метки:       {stale_hours()} ч ({CONFIG_NAME})")


def run_check(path, setup):
    """Проверка формата плана без git. setup=True - еще и отчет о первой настройке."""
    lines, items, sub_ids, errors = load_plan(path)
    groups = 0
    for item in items:
        if item["id"].endswith(".all"):
            groups = groups + 1
    print(f"Файл:             {path}")
    print(f"Пунктов:          {len(items)}, из них групп: {groups}, подпунктов в группах: {len(sub_ids)}")
    print(f"Ошибок формата:   {len(errors)}")
    for error in errors:
        print("  " + error)
    if len(errors) > 0:
        print("План корректен:   НЕТ")
    else:
        print("План корректен:   ДА")
    if setup:
        setup_report()
    if len(errors) > 0:
        sys.exit(1)


def main():
    args = sys.argv[1:]
    if len(args) == 0 or args[0] in ["help", "-h", "--help"]:
        print(__doc__)
        return
    command = args[0]
    rest = args[1:]
    if command == "check":
        if len(rest) > 1:
            stop("check принимает не больше одного файла")
        if len(rest) == 1:
            run_check(rest[0], False)
        else:
            run_check(PLAN_FILE, True)
        return
    if command == "status" or command == "next":
        if len(rest) > 0:
            stop(f"{command} работает без аргументов")
        if command == "status":
            show_status()
        else:
            show_next()
        return
    if command not in TRANSITIONS:
        stop(f"неизвестная команда {command}. Список команд: .context/plan help")
    stale = False
    if "--stale" in rest:
        if command != "release":
            stop("--stale работает только с командой release")
        stale = True
        rest.remove("--stale")
    accepted = False
    if "--accepted" in rest:
        if command != "done":
            stop("--accepted работает только с командой done")
        accepted = True
        rest.remove("--accepted")
    if len(rest) > 1:
        stop("лишние аргументы: " + " ".join(rest))
    item_id = None
    if len(rest) == 1:
        item_id = rest[0]
    if item_id is None and command != "claim":
        stop(f"укажи номер пункта: .context/plan {command} N.M")
    if item_id is not None and ID_RE.match(item_id) is None:
        stop(f"номер пункта должен быть вида N.M или N.all, а не {item_id}")
    change_mark(command, item_id, stale, accepted)


if __name__ == "__main__":
    main()
