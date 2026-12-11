"""Generate a private Debian 13 installer seed for one recorded internal disk."""

import argparse
from getpass import GetPassWarning, getpass
import json
from pathlib import Path
import re
import runpy
import shlex
import subprocess
import warnings


GUARD = r"""
stop() {
    message='Support USB stopped before partitioning. Check the selected machine and disk record.'
    printf '%s\n' "$message" >&2
    printf '%s\n' "$message" >/dev/tty1 2>/dev/null || true
    exit 1
}

property() {
    printf '%s\n' "$properties" | sed -n "s/^$1=//p"
}

available() {
    [ -r "$1/dev" ] && [ -r "$1/ro" ] && [ "$(cat "$1/ro")" = 0 ] || return 1
    number=$(cat "$1/dev") || return 1
    ! grep -q "^[^ ]* [^ ]* ${number} " /proc/self/mountinfo || return 1
    [ -d "$1/holders" ] || return 1
    for holder in "$1"/holders/*; do
        [ ! -e "$holder" ] || return 1
    done
}

[ -r /proc/self/mountinfo ] && [ -r /proc/swaps ] || stop
udevadm settle --timeout=20 || stop
[ "$(tr 'A-F' 'a-f' </sys/class/dmi/id/product_uuid)" = "$machine" ] || stop
[ "$(wc -l </proc/swaps)" -eq 1 ] || stop
candidates=$(list-devices disk) || stop
selected=''
for disk in $candidates; do
    [ -b "$disk" ] || continue
    name=${disk##*/}
    device=$(readlink -f "/sys/class/block/$name") || continue
    case "$device" in
        /sys/devices/virtual/*|*/usb[0-9]*/*) continue ;;
        /sys/devices/*) ;;
        *) continue ;;
    esac
    [ ! -e "$device/partition" ] && [ "$(cat "$device/removable")" = 0 ] &&
        [ "$(cat "$device/size")" = "$sectors" ] && available "$device" || continue
    properties=$(udevadm info --query=property --name="$disk") || continue
    [ "$(property ID_BUS)" != usb ] || continue
    found_serial=$(property ID_SERIAL_SHORT)
    if [ -z "$found_serial" ] && [ -r "$device/device/serial" ]; then
        found_serial=$(cat "$device/device/serial" | sed 's/^ *//;s/ *$//')
    fi
    [ "$found_serial" = "$serial" ] || continue
    if [ "$check_wwn" = yes ]; then
        found_wwn=$(property ID_WWN_WITH_EXTENSION)
        [ -n "$found_wwn" ] || found_wwn=$(property ID_WWN)
        [ "$(printf '%s' "$found_wwn" | tr 'A-Z' 'a-z')" = "$wwn" ] || continue
    fi
    [ "$(property ID_PART_TABLE_UUID | tr 'A-Z' 'a-z')" = "$table" ] || continue

    found=''
    valid=yes
    for child in "$device"/*; do
        [ -e "$child/partition" ] || continue
        if ! available "$child"; then valid=no; break; fi
        if ! properties=$(udevadm info --query=property --name="/dev/${child##*/}"); then valid=no; break; fi
        uuid=$(property ID_PART_ENTRY_UUID | tr 'A-Z' 'a-z')
        if [ -z "$uuid" ]; then valid=no; break; fi
        found="$found $uuid"
    done
    [ "$valid" = yes ] || continue
    ordered=$(printf '%s\n' $found | sort | tr '\n' ' ' | sed 's/ $//')
    [ "$ordered" = "$partitions" ] || continue
    [ -z "$selected" ] || stop
    selected=$disk
done
[ -n "$selected" ] || stop
if [ "${1:-}" = apply ]; then
    debconf-set partman-auto/disk "$selected" &&
    debconf-set grub-installer/bootdev "$selected" || stop
fi
printf '%s\n' "$selected"
"""


PRESEED = """d-i debian-installer/locale string en_US.UTF-8
d-i keyboard-configuration/xkb-keymap select us
d-i netcfg/choose_interface select auto
d-i netcfg/get_hostname string {hostname}
d-i netcfg/hostname string {hostname}
d-i netcfg/get_domain string
d-i mirror/country string manual
d-i mirror/http/hostname string deb.debian.org
d-i mirror/http/directory string /debian
d-i mirror/http/proxy string
d-i clock-setup/utc boolean true
d-i time/zone string UTC
d-i passwd/root-login boolean false
d-i passwd/user-fullname string {username}
d-i passwd/username string {username}
d-i passwd/user-password-crypted password {password}
d-i partman/early_command string /bin/sh /cdrom/support-usb-debian-guard.sh apply || while :; do sleep 60; done
d-i partman-auto/method string regular
d-i partman-auto/choose_recipe select atomic
d-i partman-partitioning/confirm_write_new_label boolean true
d-i partman/choose_partition select finish
d-i partman/confirm boolean true
d-i partman/confirm_nooverwrite boolean true
d-i apt-setup/cdrom/set-first boolean false
tasksel tasksel/first multiselect standard, desktop, {desktop}-desktop
popularity-contest popularity-contest/participate boolean false
d-i grub-installer/only_debian boolean true
d-i finish-install/reboot_in_progress note
"""


def guard_for(record):
    target = runpy.run_path(Path(__file__).with_name("Install-Target.py"))
    if record["version"] != 1 or record.get("source") not in (None, "windows"):
        raise ValueError("Choose a Support USB disk record.")
    windows = record.get("source") == "windows"
    disk = record["disk"]
    size = disk["size"]
    if type(size) is not int or size <= 0 or size % 512:
        raise ValueError("The disk record does not contain a supported size.")
    serial = disk["serial"]
    wwn = "" if windows else disk["wwn"]
    if not isinstance(serial, str) or not isinstance(wwn, str) or not (serial or wwn):
        raise ValueError("The disk record needs a serial number or WWN.")
    partition = target["partition_identifier"]
    table = disk["partition_table"]
    if table:
        if not windows and re.fullmatch(r"[0-9a-fA-F]{8}", table):
            table = table.lower()
        else:
            table = target["identifier"](table)
    if not isinstance(disk["partitions"], list) or (windows and (not table or not disk["partitions"])):
        raise ValueError("The Windows disk record needs a GPT table and partition GUIDs.")
    normalize = target["identifier"] if windows else partition
    partitions = sorted(normalize(value) for value in disk["partitions"])
    if len(set(partitions)) != len(partitions):
        raise ValueError("The disk record contains duplicate partitions.")
    settings = {
        "machine": target["identifier"](record["machine"]), "serial": serial,
        "wwn": wwn, "check_wwn": "no" if windows else "yes",
        "table": table, "partitions": " ".join(partitions), "sectors": str(size // 512),
    }
    for value in settings.values():
        if not value.isascii() or any(not char.isprintable() for char in value):
            raise ValueError("The disk record contains unusable characters.")
    return "#!/bin/sh\n" + "\n".join(key + "=" + shlex.quote(value) for key, value in settings.items()) + "\n" + GUARD


def seed(hostname, username, password, desktop):
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", hostname):
        raise ValueError("Enter a hostname with lowercase letters, digits, or hyphens.")
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,30}", username) or username == "root":
        raise ValueError("Enter a standard Debian username.")
    if not re.fullmatch(r"\$6\$[./a-zA-Z0-9]{1,16}\$[./a-zA-Z0-9]{86}", password):
        raise ValueError("The installer requires a SHA-512 Unix password hash.")
    if desktop not in {"xfce", "gnome", "kde", "cinnamon"}:
        raise ValueError("Choose a supported Debian desktop.")
    return PRESEED.format(hostname=hostname, username=username, password=password, desktop=desktop)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path)
    parser.add_argument("destination", type=Path, help="New directory for private seed files")
    parser.add_argument("--hostname", default="support-debian")
    parser.add_argument("--username", default="supportowner")
    parser.add_argument("--desktop", default="xfce", choices=("xfce", "gnome", "kde", "cinnamon"))
    args = parser.parse_args()
    try:
        guard = guard_for(json.loads(args.record.read_text()))
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            password = getpass("New Debian account password: ")
            if not password or password != getpass("Repeat the Debian account password: "):
                raise ValueError("Enter the same password twice.")
        digest = subprocess.check_output(
            ["openssl", "passwd", "-6", "-stdin"], input=password + "\n", text=True, timeout=10,
        ).strip()
        config = seed(args.hostname, args.username, digest, args.desktop)
        args.destination.mkdir(mode=0o700)
        (args.destination / "preseed.cfg").write_text(config)
        (args.destination / "support-usb-debian-guard.sh").write_text(guard)
    except (EOFError, GetPassWarning, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Debian seed generation stopped: {error}\n")
    print("Debian seed files are ready. Keep this directory private.")


if __name__ == "__main__":
    main()
