#!/bin/sh
set -eu
bundle=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
if [ "$(uname -s)" != Darwin ]; then
    printf 'This launcher requires macOS.\n' >&2
    exit 1
fi
/usr/bin/python3 "$bundle/usb/Write-Recovery-USB.py" --list --wait 15
image=$(/usr/bin/osascript <<'APPLESCRIPT'
try
    return POSIX path of (choose file with prompt "Choose the Support USB recovery ISO")
on error number -128
    return ""
end try
APPLESCRIPT
)
if [ -z "$image" ]; then exit 0; fi
exec /usr/bin/sudo /usr/bin/python3 "$bundle/usb/Write-Recovery-USB.py" "$image"
