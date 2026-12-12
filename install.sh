#!/bin/sh
# Entry point for Git checkouts and devctl / ZIP copies without executable bits.
set -eu
src=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
deps=1
for arg in "$@"; do
    case "$arg" in
        --no-deps) deps=0 ;;
        --no-launch|--no-search|--no-logs|--log-dir=*) ;;
        -h|--help)
            echo "sh install.sh [--no-launch] [--no-search] [--no-deps] [--log-dir=/путь | --no-logs]"
            echo "По умолчанию устанавливает или обновляет DIYWEB из текущего среза и открывает окно."
            echo "--no-launch  Не открывать окно после установки"
            echo "--no-search  Не проверять и не запускать локальный SearXNG"
            echo "--no-deps    Не устанавливать пакеты и не вызывать sudo"
            echo "--log-dir=DIR  Задать общий каталог журналов до первой диагностики"
            echo "--no-logs      Выключить журналы и сохранить выбор"
            exit 0 ;;
        *) echo "Неизвестный параметр $arg. См. sh install.sh --help" >&2; exit 2 ;;
    esac
done
if [ "$(id -u)" -eq 0 ]; then
    echo "Запустите sh install.sh от обычного пользователя без sudo." >&2
    exit 1
fi
if [ "$deps" = 1 ] && command -v pacman >/dev/null 2>&1; then
    # Keep package database and OS upgrade policy under the user's control.
    need=""
    for pkg in python webkit2gtk-4.1 python-cairo python-tomlkit python-gobject python-dnspython gtk3 gstreamer gst-plugins-base gst-plugins-good gst-plugins-bad gst-libav glib-networking ca-certificates openssl; do
        if ! pacman -Q "$pkg" >/dev/null 2>&1; then
            need="$need $pkg"
        fi
    done
    if [ -n "$need" ]; then
        echo "Не хватает пакетов:$need"
        # Only package names from the fixed list above.
        # shellcheck disable=SC2086
        sudo pacman -S --needed $need
    fi
fi
if ! /usr/bin/python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
    echo "Для DIYWEB нужен системный Python 3.11 или новее." >&2
    exit 1
fi
exec /usr/bin/python3 -B "$src/tools/install.py" "$@"
