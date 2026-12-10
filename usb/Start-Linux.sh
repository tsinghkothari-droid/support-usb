#!/bin/sh
set -eu
bundle=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
for tool in zenity pkexec python3; do
    if ! command -v "$tool" >/dev/null 2>&1; then
        printf 'Missing %s. See START-HERE.html for the terminal launcher.\n' "$tool" >&2
        exit 1
    fi
done
key="$bundle/controller.pub"
if [ ! -f "$key" ]; then
    key=$(zenity --file-selection --title='Select the controller public key') || exit 0
fi
controller=$(zenity --entry --title='Support USB' --text='Enter the controller computer IP address:') || exit 0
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
