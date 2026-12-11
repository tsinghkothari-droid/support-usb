"""Create a private Fedora 44 Workstation Kickstart for an owner-selected disk."""

import argparse
import base64
from getpass import GetPassWarning, getpass
import json
import os
from pathlib import Path
import re
import subprocess
import warnings


PRE_STORAGE = r"""
import base64
import json
from pathlib import Path
import re
import subprocess

guard = {"__name__": "target_guard"}
exec(compile(base64.b64decode(GUARD_SOURCE), "Install-Target.py", "exec"), guard)
try:
    for registry in ("/etc/passwd", "/etc/group"):
        with Path(registry).open(encoding="utf-8") as entries:
            if any(entry.startswith(USERNAME + ":") for entry in entries):
                raise ValueError("Fedora already uses this account or group name")
    subprocess.run(["udevadm", "settle", "--timeout=20"], check=True, timeout=25)
    machine = Path("/sys/class/dmi/id/product_uuid").read_text().strip()
    disk = Path(guard["verify"](guard["inventory"](), json.loads(DISK_RECORD), machine))
    candidates = []
    for link in Path("/dev/disk/by-id").iterdir():
        if (link.is_symlink() and link.resolve() == disk
            and re.fullmatch(r"(?:wwn-|nvme-|ata-|scsi-|mmc-|virtio-)[A-Za-z0-9_.:+-]+", link.name)):
            candidates.append(link)
    if not candidates:
        raise ValueError("The verified disk has no usable persistent device name")
    selected = min(candidates, key=lambda link: (not link.name.startswith(("wwn-", "nvme-eui.")), str(link)))
    with Path("/tmp/support-usb-storage.ks").open("x") as output:
        output.write(f"ignoredisk --only-use={selected}\n"
                     f"clearpart --all --initlabel --drives={selected}\n"
                     f"bootloader --boot-drive={selected}\n"
                     "autopart --type=lvm --fstype=ext4\n")
except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as error:
    raise SystemExit(f"Installation stopped before disk setup: {error}") from None
print("Verified the selected installation disk.")
"""


def kickstart(record, hostname, username, password_hash):
    if not isinstance(record, dict) or record.get("version") != 1 or not isinstance(record.get("disk"), dict):
        raise ValueError("Select a supported Support USB disk record")
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", hostname):
        raise ValueError("Use a lowercase hostname of up to 63 characters")
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,30}", username) or username == "root":
        raise ValueError("Choose a valid Fedora user account name")
    if not re.fullmatch(r"\$6\$[./A-Za-z0-9]{1,16}\$[./A-Za-z0-9]{86}", password_hash):
        raise ValueError("A SHA-512 crypt password hash is required")
    source = Path(__file__).with_name("Install-Target.py").read_bytes()
    guard = base64.b64encode(source).decode("ascii")
    return (
        "graphical\n"
        "xconfig --startxonboot\n"
        "lang en_US.UTF-8\nkeyboard us\ntimezone Etc/UTC --utc\n"
        "url --metalink=\"https://mirrors.fedoraproject.org/metalink?repo=fedora-44&arch=x86_64\"\n"
        f"network --bootproto=dhcp --device=link --activate --hostname={hostname}\n"
        "rootpw --lock\n"
        f"user --name={username} --groups=wheel --iscrypted --password={password_hash}\n"
        "firstboot --disable\npoweroff\n"
        "%include /tmp/support-usb-storage.ks\n"
        "%packages\n@^workstation-product-environment\n%end\n"
        "%pre --interpreter=/usr/bin/python3 --erroronfail --log=/tmp/support-usb-disk-check.log\n"
        f"GUARD_SOURCE = {guard!r}\nDISK_RECORD = {json.dumps(record)!r}\nUSERNAME = {username!r}\n"
        f"{PRE_STORAGE}\n%end\n"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path)
    parser.add_argument("output", type=Path, help="A new private Kickstart file")
    parser.add_argument("--hostname", required=True)
    parser.add_argument("--username", required=True)
    args = parser.parse_args()
    try:
        if args.output.exists() or args.output.is_symlink():
            raise ValueError("Choose a new output file")
        record = json.loads(args.record.read_text())
        print("Installing from this Kickstart erases the recorded disk.")
        if input("Type ERASE RECORDED DISK to prepare the file: ") != "ERASE RECORDED DISK":
            raise ValueError("Disk replacement was not requested")
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            password = getpass("New Fedora password: ")
            if len(password) < 12 or any(character in password for character in "\r\n\0"):
                raise ValueError("Use a password of at least 12 characters")
            if password != getpass("Repeat the new password: "):
                raise ValueError("The passwords did not match")
        password_hash = subprocess.check_output(
            ["openssl", "passwd", "-6", "-stdin"], input=password + "\n", text=True, timeout=10
        ).strip()
        content = kickstart(record, args.hostname, args.username, password_hash)
        descriptor = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w") as output:
            output.write(content)
    except (EOFError, GetPassWarning, OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Kickstart creation stopped: {error}\n")
    print(f"Saved {args.output}. Keep this file private.")


if __name__ == "__main__":
    main()
