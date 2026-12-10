#!/bin/sh
set -eu
cd -- "$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
if ! command -v uv >/dev/null 2>&1; then
    PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
    export PATH
fi
if ! command -v uv >/dev/null 2>&1; then
    printf 'Install uv from https://docs.astral.sh/uv/ then open this launcher again.\n'
    printf 'Press Enter to close.'
    read -r _reply
    exit 1
fi
exec uv run --locked python -m support_usb serve --open
