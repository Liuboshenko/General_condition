#!/usr/bin/env python3
"""install.py - установка шаблона памяти. Существующие файлы не перезаписываются.

Использование:
  python3 install.py team ПАПКА_КОНТЕКСТА   командный шаблон: в корень пустого клона репозитория контекста
  python3 install.py solo ПАПКА_ПРОЕКТА     одиночный шаблон: в папку .context/ проекта

На Windows вместо python3 пишите py -3 или python.
Код выхода: 0 - все файлы скопированы, 1 - ошибка или есть пропущенные файлы.
Нужен только Python 3.8 или новее, без сторонних библиотек.
"""

import os
import shutil
import sys

# На Windows вывод в канал идет в кодировке системы. Задаем UTF-8 явно
for stream in [sys.stdout, sys.stderr]:
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.realpath(__file__))
USAGE = "Использование: python3 install.py team ПАПКА_КОНТЕКСТА  или  python3 install.py solo ПАПКА_ПРОЕКТА"


def stop(message):
    """Печатаем сообщение и выходим с кодом 1."""
    print(message)
    sys.exit(1)


def main():
    args = sys.argv[1:]
    if len(args) != 2 or args[0] not in ["team", "solo"]:
        stop(USAGE)
    variant = args[0]
    target = os.path.realpath(args[1])
    if not os.path.isdir(target):
        stop(f"Папка не найдена: {args[1]}")
    source = os.path.join(HERE, "template_" + variant)

    if variant == "team":
        # Командный шаблон - это весь репозиторий контекста, поэтому папка должна быть пустой
        extra = []
        for name in sorted(os.listdir(target)):
            if name != ".git":
                extra.append(name)
        if len(extra) > 0:
            print(f"Папка не пустая: {target}")
            for name in extra[:5]:
                print("  " + name)
            stop("Для team укажите свежий клон пустого репозитория контекста: без README, лицензии и других файлов.")
        dest = target
    else:
        dest = os.path.join(target, ".context")

    # Копируем файл за файлом, существующие не трогаем
    copied = 0
    skipped = 0
    for folder, dirs, names in os.walk(source):
        if "__pycache__" in dirs:
            dirs.remove("__pycache__")
        for name in sorted(names):
            src = os.path.join(folder, name)
            dst = os.path.join(dest, os.path.relpath(src, source))
            if os.path.exists(dst):
                print(f"  пропущен, уже есть: {dst}")
                skipped = skipped + 1
            else:
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy(src, dst)
                copied = copied + 1

    print(f"Шаблон:              template_{variant}")
    print(f"Куда:                {dest}")
    print(f"Скопировано файлов:  {copied}")
    print(f"Пропущено файлов:    {skipped}")
    if skipped > 0:
        stop("В папке уже были файлы с такими именами. Сравните их с шаблоном и объедините вручную.")
    if variant == "team":
        print("Дальше: README.md в этой папке, раздел 2, шаги 2-4.")
    else:
        print("Дальше: адаптация по .context/README.md, раздел 5.")


if __name__ == "__main__":
    main()
