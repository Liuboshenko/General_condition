#!/usr/bin/env bash
# Установка шаблона памяти. Существующие файлы не перезаписываются.
#
# Использование:
#   bash install.sh team ПАПКА_КОНТЕКСТА   командный шаблон: в корень пустого клона репозитория контекста
#   bash install.sh solo ПАПКА_ПРОЕКТА     одиночный шаблон: в папку .claude/ проекта
#
# Код выхода: 0 - все файлы скопированы, 1 - ошибка или есть пропущенные файлы.

set -u

VARIANT="${1:-}"
TARGET="${2:-}"
HERE="$(cd "$(dirname "$0")" && pwd)"

if [ "$VARIANT" != "team" ] && [ "$VARIANT" != "solo" ]
then
    echo "Использование: bash install.sh team ПАПКА_КОНТЕКСТА  или  bash install.sh solo ПАПКА_ПРОЕКТА"
    exit 1
fi

if [ -z "$TARGET" ] || [ ! -d "$TARGET" ]
then
    echo "Папка не найдена: $TARGET"
    exit 1
fi

SOURCE="$HERE/template_$VARIANT"
TARGET="$(cd "$TARGET" && pwd)"

if [ "$VARIANT" = "team" ]
then
    # Командный шаблон - это весь репозиторий контекста, поэтому папка должна быть пустой
    EXTRA="$(find "$TARGET" -mindepth 1 -maxdepth 1 -not -name .git | head -5)"
    if [ -n "$EXTRA" ]
    then
        echo "Папка не пустая: $TARGET"
        echo "$EXTRA"
        echo "Для team укажите свежий клон пустого репозитория контекста: без README, лицензии и других файлов."
        exit 1
    fi
    DEST="$TARGET"
else
    DEST="$TARGET/.claude"
fi
mkdir -p "$DEST"

COPIED=0
SKIPPED=0

# Копируем файл за файлом, существующие не трогаем
cd "$SOURCE" || exit 1
while IFS= read -r -d '' FILE
do
    REL="${FILE#./}"
    if [ -e "$DEST/$REL" ]
    then
        echo "  пропущен, уже есть: $DEST/$REL"
        SKIPPED=$((SKIPPED + 1))
    else
        mkdir -p "$(dirname "$DEST/$REL")"
        cp "$FILE" "$DEST/$REL"
        COPIED=$((COPIED + 1))
    fi
done < <(find . -type f -not -path '*/__pycache__/*' -print0)

echo "Шаблон:              template_$VARIANT"
echo "Куда:                $DEST"
echo "Скопировано файлов:  $COPIED"
echo "Пропущено файлов:    $SKIPPED"

if [ "$SKIPPED" -gt 0 ]
then
    echo "В папке уже были файлы с такими именами. Сравните их с шаблоном и объедините вручную."
    exit 1
fi

if [ "$VARIANT" = "team" ]
then
    echo "Дальше: README.md в этой папке, раздел 2, шаги 2-4."
else
    echo "Дальше: адаптация по .claude/README.md, раздел 5."
fi
exit 0
