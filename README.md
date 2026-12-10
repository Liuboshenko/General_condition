# agents-context-sync-template

Шаблоны памяти проекта для ИИ-агентов. Правила агента лежат в `AGENTS.md`: этот файл сами читают Claude Code,
Qwen Code, Cursor, Codex и другие агенты. Поэтому инженеры одной команды могут работать в разных агентах по одним правилам.
Агент не помнит прошлые сессии. Память проекта - Markdown-файлы: агент читает их в начале сессии
и после сжатия контекста, поэтому не теряет цель, решения и текущий шаг.

Версия 0.2.0, история изменений - [CHANGELOG.md](CHANGELOG.md). English: [README.en.md](README.en.md).

## Какой шаблон выбрать

| | `template_team` | `template_solo` |
|---|---|---|
| Кто работает | команда, у каждого инженера свой агент | один автор и его агент |
| Где лежит память | отдельный репозиторий контекста, подключен к проекту подмодулем `.context/` | папка `.context/` внутри проекта |
| Как агент находит правила | строка в `AGENTS.md` корня проекта ведет в `.context/AGENTS.md` | так же |
| План | общий, пункт берется командой `plan.py claim` | чек-лист по критериям приемки, с баллами |
| Как работа попадает в проект | ветка пункта и PR | как принято у автора |
| Стиль | `STYLE.md` - общий стиль команды, необязательный | `USER_STYLE.md` - стиль автора, снятый с образца его работы |
| Подробная инструкция | [template_team/README.md](template_team/README.md) | [template_solo/README.md](template_solo/README.md) |

## Командный проект: точка входа

### Как устроен командный проект

```
репозиторий проекта: код и документация       работа идет в ветке N.M-НИК и попадает в основную ветку через PR
  AGENTS.md - строка для агента               по ней агент находит правила в .context/AGENTS.md
  .context/ - репозиторий контекста           план, память, plan.py. Свой remote и своя история коммитов
```

Репозиториев два, чтобы история проекта не засорялась. Каждая смена метки плана - это коммит в репозиторий контекста,
а в истории проекта остаются только работа и merge PR. Репозиторий контекста подключен к проекту подмодулем:
`git status` проекта его изменений не видит, а `git add -A` его не добавляет.

Команды ниже записаны для bash: Linux, macOS и Git Bash на Windows. В cmd и PowerShell пишите `py -3` вместо `python3`
и `.context\plan.cmd` вместо `.context/plan`.

### Шаг 1. Один раз на команду: создать и подключить репозиторий контекста

1. На сервере (GitHub, GitLab) создайте пустой репозиторий контекста, например `ПРОЕКТ-context`: без README, лицензии и .gitignore.
2. Наполните его шаблоном, заполните файлы и отправьте в remote:

```bash
git clone https://github.com/Liuboshenko/agents-context-sync-template.git /tmp/agents-context-sync-template
git clone АДРЕС_РЕПОЗИТОРИЯ_КОНТЕКСТА /tmp/context
python3 /tmp/agents-context-sync-template/install.py team /tmp/context
# заполните файлы в /tmp/context: template_team/README.md, раздел 2, шаг 2
cd /tmp/context
git add -A
git update-index --chmod=+x plan
git commit -m "Team context"
git push -u origin HEAD
```

3. Подключите репозиторий контекста к проекту:

```bash
cd ПАПКА_ПРОЕКТА
git submodule add --name context АДРЕС_РЕПОЗИТОРИЯ_КОНТЕКСТА .context
git config -f .gitmodules submodule.context.ignore all
```

4. Добавьте в `AGENTS.md` в корне проекта строку ниже (если файла нет - создайте его). По ней агент сам находит
   правила команды. Если в корне проекта есть `CLAUDE.md`, добавьте строку и в него: при нем Claude Code не читает `AGENTS.md`.

> Работа в этом проекте идет по общему плану команды. Правила агента - в `.context/AGENTS.md`:
> прочитай его в начале каждой сессии и работай по нему. Если папка `.context` пустая - сначала выполни `git submodule update --init`.

5. Сделайте коммит и отправьте его в основную ветку проекта (push или PR):

```bash
git add .gitmodules .context AGENTS.md
git commit -m "Add team context"
```

Что заполнить и как защитить ветки - [template_team/README.md](template_team/README.md), раздел 2.

### Шаг 2. Один раз на инженера: подключиться

```bash
git clone --recurse-submodules АДРЕС_РЕПОЗИТОРИЯ_ПРОЕКТА
cd ПАПКА_ПРОЕКТА
git -C .context config plan.nick НИК
cp .context/FOCUS.example.md .context/FOCUS.md
.context/plan status
```

Ник берется из `.context/MEMORY.md`, раздел 5. Подключение прошло, если в выводе `status` в строке `Твой ник` стоит ваш ник.
Если работаете в Claude Code, один раз поставьте хук FOCUS.md: [template_team/README.md](template_team/README.md), раздел 6.

### Шаг 3. Каждая сессия: направить агента

Откройте агента в корне репозитория проекта. Агент прочитает строку из `AGENTS.md` проекта и сам начнет работу
по `.context/AGENTS.md`. Если агент не читает `AGENTS.md` или начал работу не с `.context/plan status`, дайте ему команду:

> Прочитай .context/AGENTS.md и работай по нему: начни с .context/plan status, затем продолжи свой пункт
> или возьми новый и доведи его до PR в репозиторий проекта. Если папка .context пустая - сначала выполни
> git submodule update --init.

### Что агент делает дальше

| Шаг | Что делает агент | Где | Что видят коллеги |
|---|---|---|---|
| 1 | `plan.py status`: получает свежий план, видит свои пункты, пункты коллег и свободные пункты | контекст | - |
| 2 | читает память: `FOCUS.md`, `CHECK_LIST.md`, `MEMORY.md`, `STYLE.md`, свежие строки `STATUS.md` | контекст | - |
| 3 | `plan.py claim`: ставит `[~]` со своим ником, сразу коммит и push | контекст | пункт занят, его больше никто не возьмет |
| 4 | создает ветку `N.M-НИК` от свежей основной ветки проекта | проект | - |
| 5 | делает работу и коммитит в эту ветку | проект | - |
| 6 | `plan.py checking N.M` и запускает проверку, записанную в пункте | контекст и проект | `[>_]`: идет проверка |
| 7 | push ветки, PR в основную ветку (или PR открывает инженер, если нет `gh`), `plan.py review N.M` | проект и контекст | `[?]`: PR на ревью |
| 8 | не ждет ревью и берет следующий пункт: снова шаг 3 | контекст | - |
| 9 | PR влит: `plan.py done N.M` | контекст | `[v]`: готово, зависимые пункты можно брать |

Почему работа коллег не пересекается:
- Пункт занят, только когда push метки прошел. Если два агента берут пункт одновременно, push одного из них отклоняется.
  plan.py этого агента видит, что пункт уже занят, и берет следующий свободный пункт.
  Если номер пункта был указан явно, plan.py отвечает, что пункт занят.
- У одного ника в работе один пункт. Пункт с зависимостями можно взять, только когда все зависимости в `[v]`,
  то есть их PR уже влиты в основную ветку проекта.

Это поведение проверяет `tests/test_protocol.py`. Точные правила агента - [template_team/AGENTS.md](template_team/AGENTS.md),
разбор примеров - [template_team/PROTOCOL_EXAMPLES.md](template_team/PROTOCOL_EXAMPLES.md),
заполненный пример - [examples/team_todo_api](examples/team_todo_api).

## Одиночный проект

```bash
git clone https://github.com/Liuboshenko/agents-context-sync-template.git /tmp/agents-context-sync-template
python3 /tmp/agents-context-sync-template/install.py solo ПАПКА_ПРОЕКТА
```

Шаблон копируется в папку `ПАПКА_ПРОЕКТА/.context/`. Файлы, которые там уже есть, не перезаписываются:
install.py печатает их список и завершается с кодом 1. Дальше - строка для агента в `AGENTS.md` корня проекта
и адаптация: `.context/README.md`, раздел 5.

## Что в репозитории

```
agents-context-sync-template/
  README.md, README.en.md       - этот файл и его перевод
  CHANGELOG.md                  - версии и переход между ними
  LICENSE                       - MIT
  todo.md                       - план улучшений версии 0.2.0 и что по нему сделано
  install.py                    - установка шаблона
  template_team/                - командный шаблон: содержимое репозитория контекста
  template_solo/                - одиночный шаблон
  examples/team_todo_api/       - командный шаблон, заполненный для учебного проекта
  tests/test_protocol.py        - тест протокола: два репозитория, два агента, гонки за пункты
  tests/check_text.py           - проверка правил текста во всех файлах
  .github/workflows/check.yml   - запуск всех проверок на каждый push
```

Слова заглавными буквами в командах этого файла - подставьте свое значение.

## Проверки

```bash
python3 tests/check_text.py
template_team/plan check
template_team/plan check examples/team_todo_api/CHECK_LIST.md
python3 tests/test_protocol.py
```

Нужны git и Python 3.8 или новее, сторонние библиотеки не нужны. На Windows вместо `python3` - `py -3`,
вместо `template_team/plan` в cmd и PowerShell - `template_team\plan.cmd`. CI проверяет Ubuntu и Windows. Тест протокола создает временные репозитории
и не использует глобальные настройки git. Те же проверки запускает CI на каждый push.

## Правила текста в репозитории

- Только символы с клавиатуры: ASCII и кириллица без буквы е с точками.
- Тире - ` - ` с пробелами, диапазоны - дефис без пробелов: 2000-2023.
- Без точки с запятой, длинных тире и кавычек-елочек.

Проверка - `python3 tests/check_text.py`.

## Лицензия

MIT, см. [LICENSE](LICENSE).
