#!/bin/sh
set -eu
bundle=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
if [ "$#" -gt 1 ] || { [ "$#" -eq 1 ] && [ "$1" != --terminal ]; }; then
    printf 'Usage: %s [--terminal]\n' "$0" >&2
    exit 2
fi
if [ "${1:-}" = --terminal ] || [ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] ||
    ! command -v zenity >/dev/null 2>&1 || ! command -v pkexec >/dev/null 2>&1; then
    if [ "$(id -u)" -ne 0 ]; then
        exec sudo -- /usr/bin/python3 "$bundle/session.py" stop
    fi
    exec /usr/bin/python3 "$bundle/session.py" stop
fi
pkexec /usr/bin/python3 "$bundle/session.py" stop
zenity --info --title='Support USB' --text='The support session has stopped.'
