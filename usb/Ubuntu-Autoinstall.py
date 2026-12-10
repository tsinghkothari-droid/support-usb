"""Create a private Ubuntu Desktop autoinstall seed for a recorded disk."""

import argparse
from getpass import getpass
import json
import os
from pathlib import Path
import re
import subprocess


GUARD = r"""
import glob
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import yaml

target_guard = {"__name__": "target_guard"}
exec(compile(sys.argv[1], "Install-Target.py", "exec"), target_guard)
try:
    subprocess.run(["udevadm", "settle", "--timeout=20"], check=True, timeout=25)
    machine = Path("/sys/class/dmi/id/product_uuid").read_text().strip()
    disk = target_guard["verify"](target_guard["inventory"](), json.loads(sys.argv[2]), machine)
    props = subprocess.check_output(
        ["udevadm", "info", "--query=property", "--name", disk], text=True, timeout=10,
    )
    serials = [line.partition("=")[2] for line in props.splitlines() if line.startswith("ID_SERIAL=")]
    if len(serials) != 1 or not serials[0].strip():
        raise ValueError("The verified disk has no installer-visible serial number")

    path = Path("/autoinstall.yaml")
    document = yaml.safe_load(path.read_text())
    settings = document.get("autoinstall", document)
    settings["storage"] = {
        "layout": {"name": "direct", "match": {"path": glob.escape(disk), "serial": glob.escape(serials[0])}}
    }
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as temporary:
        json.dump(document, temporary)
        temporary.write("\n")
    Path(temporary.name).replace(path)
except (OSError, subprocess.SubprocessError, ValueError, KeyError) as error:
    raise SystemExit(f"Installation stopped before disk setup: {error}") from None
print("Verified the selected installation disk.")
"""


def seed(record, hostname, username, password_hash, *, interactive_network=False):
    if not isinstance(record, dict) or record.get("version") != 1:
        raise ValueError("Select a version 1 record from Install-Target.py")
    disk = record.get("disk")
    if not record.get("machine") or not isinstance(disk, dict) or not (disk.get("serial") or disk.get("wwn")):
        raise ValueError("The record must contain the machine and disk identities")
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,30}", username) or username == "root":
        raise ValueError("Choose a lowercase Ubuntu username that begins with a letter")
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", hostname):
        raise ValueError("Choose a lowercase hostname of up to 63 characters")
    if not password_hash.startswith("$6$"):
        raise ValueError("A SHA-512 password hash is required")
    disk_guard = Path(__file__).with_name("Install-Target.py").read_text()
    return {
        "autoinstall": {
            "version": 1,
            "identity": {"hostname": hostname, "username": username, "password": password_hash},
            "source": {"id": "ubuntu-desktop-minimal"},
            "refresh-installer": {"update": False},
            "apt": {"fallback": "offline-install"},
            "storage": {"layout": {"name": "direct", "match": {"path": "/dev/support-usb-unverified"}}},
            "early-commands": [["python3", "-c", GUARD, disk_guard, json.dumps(record)]],
            "interactive-sections": ["network"] if interactive_network else [],
            "shutdown": "poweroff",
        }
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path)
    parser.add_argument("output", type=Path, help="New private autoinstall.yaml file")
    parser.add_argument("--hostname", required=True)
    parser.add_argument("--username", required=True)
    parser.add_argument("--interactive-network", action="store_true", help="Open Ubuntu's network screen")
    args = parser.parse_args()
    try:
        if args.output.exists() or args.output.is_symlink():
            raise ValueError("Choose a new output file")
        record = json.loads(args.record.read_text())
        print("Using this seed will erase the recorded disk when Ubuntu installs.")
        if input("Type ERASE RECORDED DISK to prepare the seed: ") != "ERASE RECORDED DISK":
            raise ValueError("Disk replacement was not requested")
        password = getpass("New Ubuntu password: ")
        if len(password) < 12 or "\r" in password or "\n" in password:
            raise ValueError("Use a password of at least 12 characters")
        if password != getpass("Repeat the new password: "):
            raise ValueError("The passwords did not match")
        password_hash = subprocess.check_output(
            ["openssl", "passwd", "-6", "-stdin"], input=password + "\n", text=True, timeout=10,
        ).strip()
        document = seed(record, args.hostname, args.username, password_hash,
                        interactive_network=args.interactive_network)
        fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as output:
            json.dump(document, output, indent=2)
            output.write("\n")
    except (EOFError, OSError, subprocess.SubprocessError, ValueError) as error:
        parser.exit(1, f"Seed creation stopped: {error}\n")
    print(f"Saved {args.output}. Keep this file private.")


if __name__ == "__main__":
    main()
