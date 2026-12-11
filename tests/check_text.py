#!/usr/bin/env python3
"""Проверка правил текста во всех файлах репозитория.

Запрещены: буква е с точками, среднее и длинное тире, точка с запятой, кавычки-елочки,
фигурные кавычки, символ многоточия. Разрешены только символы ASCII и кириллица.
Запрещенные символы записаны кодами, чтобы скрипт не ловил сам себя.
Файл LICENSE не проверяется: это стандартный текст лицензии.
Папка General_condition_review_evidence не проверяется: это материалы внешней проверки
(выводы программ и скрипт ревьюера), они хранятся как есть.

Запуск из корня репозитория: python3 tests/check_text.py
Код выхода 0 - нарушений нет, 1 - есть нарушения.
"""

import os
import sys

# Вывод - UTF-8 на любой системе
for stream in [sys.stdout, sys.stderr]:
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="replace")

REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
SKIP_DIRS = [".git", "__pycache__", "General_condition_review_evidence"]
SKIP_FILES = ["LICENSE"]

FORBIDDEN = {
    0x0401: "буква Е с точками",
    0x0451: "буква е с точками",
    0x2013: "среднее тире",
    0x2014: "длинное тире",
    0x003B: "точка с запятой",
    0x00AB: "кавычка-елочка",
    0x00BB: "кавычка-елочка",
    0x2026: "символ многоточия",
    0x201C: "фигурная кавычка",
    0x201D: "фигурная кавычка",
}


def describe(char):
    """Почему символ запрещен. None - символ разрешен."""
    code = ord(char)
    if code in FORBIDDEN:
        return FORBIDDEN[code]
    if code < 128:
        return None
    # Кириллица А-я без буквы е с точками
    if code >= 0x0410 and code <= 0x044F:
        return None
    return f"символ не с клавиатуры (код {code})"


def check_file(path, problems):
    """Проверяем один файл. Двоичные файлы пропускаем."""
    try:
        with open(path, encoding="utf-8") as handle:
            lines = handle.read().split("\n")
    except UnicodeDecodeError:
        return
    for index in range(len(lines)):
        line = lines[index]
        for column in range(len(line)):
            reason = describe(line[column])
            if reason is not None:
                relative = os.path.relpath(path, REPO)
                problems.append(f"{relative}:{index + 1}:{column + 1}: {reason}")


def main():
    problems = []
    files = 0
    for folder, dirs, names in os.walk(REPO):
        for skip in SKIP_DIRS:
            if skip in dirs:
                dirs.remove(skip)
        for name in sorted(names):
            if name in SKIP_FILES:
                continue
            files = files + 1
            check_file(os.path.join(folder, name), problems)
    print(f"Проверено файлов:    {files}")
    print(f"Нарушений:           {len(problems)}")
    for problem in problems:
        print("  " + problem)
    if len(problems) > 0:
        print("Текст по правилам:   НЕТ")
        sys.exit(1)
    print("Текст по правилам:   ДА")


if __name__ == "__main__":
    main()
