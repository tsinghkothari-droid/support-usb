#!/bin/sh
set -eu
bundle=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
if [ "$#" -gt 1 ] || { [ "$#" -eq 1 ] && [ "$1" != --terminal ]; }; then
    printf 'Usage: %s [--terminal]\n' "$0" >&2
    exit 2
fi
if [ ! -x /usr/bin/python3 ]; then
    printf 'Install Python 3 in /usr/bin before starting a support session.\n' >&2
    exit 1
fi
key="$bundle/controller.pub"
controller_hint() {
    hint=$(dirname -- "$1")/controller.ip
    [ -f "$hint" ] && [ ! -L "$hint" ] || return 0
    address=$(head -c 64 <"$hint" 2>/dev/null) || return 0
    case "$address" in
        *[!0-9a-fA-F:.]*) return 0 ;;
    esac
    printf '%s' "$address"
}
if [ "${1:-}" = --terminal ] || [ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] ||
    ! command -v zenity >/dev/null 2>&1 || ! command -v pkexec >/dev/null 2>&1; then
    if [ ! -f "$key" ]; then
        printf 'Path to the controller public key: '
        IFS= read -r key || exit 0
        if [ ! -f "$key" ]; then
            printf 'Controller public key file not found.\n' >&2
            exit 1
        fi
    fi
    default_controller=$(controller_hint "$key")
    if [ -n "$default_controller" ]; then
        printf 'Controller IP address [%s]: ' "$default_controller"
    else
        printf 'Controller IP address: '
    fi
    IFS= read -r controller || exit 0
    controller=${controller:-$default_controller}
    if [ -z "$controller" ]; then
        printf 'Enter the reachable IP address of the controller.\n' >&2
        exit 1
    fi
    printf 'Choose access: [1] Diagnostics only (default)  [2] Assisted repairs\n'
    printf 'Choice: '
    IFS= read -r choice || exit 0
    case "$choice" in
        ''|1) mode=diagnostics ;;
        2) mode=assisted ;;
        *) printf 'Choose 1 or 2.\n' >&2; exit 2 ;;
    esac
    printf 'Assisted commands run as root and can change this computer.\n'
    printf 'Allow %s in %s mode for 30 minutes? [y/N] ' "$controller" "$mode"
    IFS= read -r confirmation || exit 0
    case "$confirmation" in
        y|Y) ;;
        *) printf 'Session cancelled.\n'; exit 0 ;;
    esac
    printf 'Compare the fingerprint in the session details with the owner console.\n'
    set -- /usr/bin/python3 "$bundle/session.py" start --controller-ip "$controller" --public-key "$key" --mode "$mode" --minutes 30
    if [ "$(id -u)" -ne 0 ]; then
        exec sudo -- "$@"
    fi
    exec "$@"
fi
if [ ! -f "$key" ]; then
    key=$(zenity --file-selection --title='Select the controller public key') || exit 0
fi
controller=$(zenity --entry --title='Support USB' --text='Enter the controller computer IP address:' \
    --entry-text="$(controller_hint "$key")") || exit 0
mode=$(zenity --list --radiolist --title='Choose support access' --column='Use' --column='Mode' --column='Access' TRUE diagnostics 'Fixed diagnostics only' FALSE assisted 'Commands approved by the controller owner') || exit 0
zenity --question --title='Start a 30-minute support session?' --text="Allow controller $controller in $mode mode?\n\nAssisted commands run as root and can change this computer.\nThe session uses port 22222 and stops after 30 minutes.\nConnect both computers to a trusted reachable network." || exit 0
result=$(mktemp)
trap 'rm -f "$result"' EXIT HUP INT TERM
if pkexec /usr/bin/python3 "$bundle/session.py" start --controller-ip "$controller" --public-key "$key" --mode "$mode" --minutes 30 >"$result" 2>&1; then
    zenity --text-info --title='Session active · compare this fingerprint' --filename="$result" --width=680 --height=410 --ok-label='Close session card' || true
else
    zenity --text-info --title='Session could not start' --filename="$result" --width=680 --height=410 || true
    exit 1
fi
