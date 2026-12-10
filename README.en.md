# agents-context-sync-template

Project memory templates for AI coding agents: Claude Code, Qwen Code and other agents that read instructions from files.
An agent does not remember past sessions. Project memory is a set of Markdown files: the agent reads them at the start
of a session and after context compaction, so it keeps the goal, the decisions and the current step.

Version 0.2.0, history - [CHANGELOG.md](CHANGELOG.md). Russian original: [README.md](README.md).
The templates themselves are written in Russian.

## Which template to choose

| | `template_team` | `template_solo` |
|---|---|---|
| Who works | a team, every engineer has their own agent | one author and their agent |
| Where the memory lives | a separate context repository, attached to the project as the `.context/` submodule | the `.context/` folder inside the project |
| Plan | shared, an item is taken with `plan.py claim` | checklist built from acceptance criteria, with points |
| How work reaches the project | an item branch and a PR | the author's usual way |
| Style | `STYLE.md` - shared team style, optional | `USER_STYLE.md` - the author's style, taken from a sample of their work |
| Detailed guide | [template_team/README.md](template_team/README.md) | [template_solo/README.md](template_solo/README.md) |

## Team project: the entry point

### How a team project is organized

```
project repository: code and docs             work happens in the branch N.M-NICK and reaches the main branch through a PR
  .context/  - context repository              plan, memory, plan.py. Its own remote and its own commit history
```

There are two repositories so that the project history stays clean. Every plan mark change is a commit
in the context repository, and the project history keeps only the work and PR merges. The context repository
is attached to the project as a submodule: the project's `git status` does not see its changes and `git add -A` does not stage it.

The commands below are for bash: Linux, macOS and Git Bash on Windows. In cmd and PowerShell use `py -3` instead of `python3`
and `.context\plan.cmd` instead of `.context/plan`.

### Step 1. Once per team: create and attach the context repository

1. On your server (GitHub, GitLab) create an empty context repository, for example `PROJECT-context`: no README, license or .gitignore.
2. Fill it with the template, fill in the files and push:

```bash
git clone https://github.com/Liuboshenko/agents-context-sync-template.git /tmp/agents-context-sync-template
git clone CONTEXT_REPOSITORY_URL /tmp/context
python3 /tmp/agents-context-sync-template/install.py team /tmp/context
# fill in the files in /tmp/context: template_team/README.md, section 2, step 2
cd /tmp/context
git add -A
git update-index --chmod=+x plan
git commit -m "Team context"
git push -u origin HEAD
```

3. Attach the context repository to the project and deliver the commit to the project's main branch (push or PR):

```bash
cd PROJECT_FOLDER
git submodule add --name context CONTEXT_REPOSITORY_URL .context
git config -f .gitmodules submodule.context.ignore all
git add .gitmodules .context
git commit -m "Add team context"
```

What to fill in and how to protect branches - [template_team/README.md](template_team/README.md), section 2.

### Step 2. Once per engineer: connect

```bash
git clone --recurse-submodules PROJECT_REPOSITORY_URL
cd PROJECT_FOLDER
git -C .context config plan.nick NICK
cp .context/FOCUS.example.md .context/FOCUS.md
.context/plan status
```

The nick comes from `.context/MEMORY.md`, section 5. The connection works if the `status` output shows your nick in the `Твой ник` line.
If you work in Claude Code, install the FOCUS.md hook once: [template_team/README.md](template_team/README.md), section 6.

### Step 3. Every session: direct the agent

Open the agent (Claude Code, Qwen Code) in the root of the project repository and give it this command (in Russian, like the templates):

> Прочитай .context/AGENTS.md и работай по нему: начни с .context/plan status, затем продолжи свой пункт
> или возьми новый и доведи его до PR в репозиторий проекта. Если папка .context пустая - сначала выполни
> git submodule update --init.

It means: read .context/AGENTS.md and follow it, start with `plan.py status`, continue your item or take a new one
and bring it to a PR in the project repository, if `.context` is empty run `git submodule update --init` first.

### What the agent does next

| Step | What the agent does | Where | What teammates see |
|---|---|---|---|
| 1 | `plan.py status`: gets the fresh plan, sees its items, teammates' items and free items | context | - |
| 2 | reads the memory: `FOCUS.md`, `CHECK_LIST.md`, `MEMORY.md`, `STYLE.md`, recent lines of `STATUS.md` | context | - |
| 3 | `plan.py claim`: sets `[~]` with its nick, commits and pushes right away | context | the item is taken, nobody else will take it |
| 4 | creates the branch `N.M-NICK` from the fresh main branch of the project | project | - |
| 5 | does the work and commits to that branch | project | - |
| 6 | `plan.py checking N.M` and runs the check written in the item | context and project | `[>_]`: check is running |
| 7 | pushes the branch, opens a PR to the main branch (or an engineer opens it if there is no `gh`), `plan.py review N.M` | project and context | `[?]`: PR is under review |
| 8 | does not wait for the review and takes the next item: step 3 again | context | - |
| 9 | the PR is merged: `plan.py done N.M` | context | `[v]`: done, dependent items can be taken |

Why teammates' work does not overlap:
- An item is taken only when the push of its mark succeeded. If two agents take an item at the same moment, one push is rejected.
  That agent's plan.py sees that the item is already taken and takes the next free item.
  If the item number was given explicitly, plan.py reports that the item is taken.
- One nick has one item in work. An item with dependencies can be taken only when all its dependencies are `[v]`,
  that is, their PRs are already merged into the project's main branch.

`tests/test_protocol.py` checks this behavior. Exact agent rules - [template_team/AGENTS.md](template_team/AGENTS.md),
worked examples - [template_team/PROTOCOL_EXAMPLES.md](template_team/PROTOCOL_EXAMPLES.md),
filled-in example - [examples/team_todo_api](examples/team_todo_api).

## Solo project

```bash
git clone https://github.com/Liuboshenko/agents-context-sync-template.git /tmp/agents-context-sync-template
python3 /tmp/agents-context-sync-template/install.py solo PROJECT_FOLDER
```

The template is copied into `PROJECT_FOLDER/.context/`. Files that already exist there are never overwritten:
install.py prints them and exits with code 1. Next - adaptation by `.context/README.md`, section 5.

## What is in the repository

```
agents-context-sync-template/
  README.md, README.en.md       - overview in Russian and this translation
  CHANGELOG.md                  - versions and how to migrate between them
  LICENSE                       - MIT
  todo.md                       - improvement plan for version 0.2.0 and what was done
  install.py                    - installs a template
  template_team/                - team template: the content of the context repository
  template_solo/                - solo template
  examples/team_todo_api/       - team template filled in for a study project
  tests/test_protocol.py        - protocol test: two repositories, two agents, races for items
  tests/check_text.py           - text rules check for every file
  .github/workflows/check.yml   - runs all checks on every push
```

Uppercase words in the commands of this file are values you substitute.

## Checks

```bash
python3 tests/check_text.py
template_team/plan check
template_team/plan check examples/team_todo_api/CHECK_LIST.md
python3 tests/test_protocol.py
```

You need git and Python 3.8 or newer, no third-party packages. On Windows use `py -3` instead of `python3`
and `template_team\plan.cmd` instead of `template_team/plan` in cmd and PowerShell. CI checks Ubuntu and Windows. The protocol test creates temporary repositories
and ignores global git settings. CI runs the same checks on every push.

## Text rules in this repository

- Keyboard characters only: ASCII and Cyrillic.
- A dash is ` - ` with spaces, ranges use a hyphen without spaces: 2000-2023.
- No semicolons, no long dashes, no typographic quotes.

Check - `python3 tests/check_text.py`.

## License

MIT, see [LICENSE](LICENSE).
