"""Create a private Ubuntu Desktop autoinstall seed for a recorded disk."""

import argparse
import base64
from getpass import GetPassWarning, getpass
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import NamedTemporaryFile
import uuid
import warnings


GUARD = r"""
import glob
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import yaml

target_guard = {"__name__": "target_guard"}
exec(compile(sys.argv[1], "Install-Target.py", "exec"), target_guard)
try:
    path = Path("/autoinstall.yaml")
    document = yaml.safe_load(path.read_text())
    settings = document.get("autoinstall", document)
    username = settings["identity"]["username"]
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,30}", username):
        raise ValueError("Choose a valid Ubuntu account name")
    for registry in ("passwd", "group"):
        check = subprocess.run(["getent", registry, username], timeout=10, stdout=subprocess.DEVNULL)
        if check.returncode == 0:
            raise ValueError(f"Ubuntu already uses the account or group name {username!r}")
        if check.returncode != 2:
            raise ValueError("Could not check the Ubuntu account name")

    subprocess.run(["udevadm", "settle", "--timeout=20"], check=True, timeout=25)
    machine = Path("/sys/class/dmi/id/product_uuid").read_text().strip()
    disk = target_guard["verify"](target_guard["inventory"](), json.loads(sys.argv[2]), machine)
    props = subprocess.check_output(
        ["udevadm", "info", "--query=property", "--name", disk], text=True, timeout=10,
    )
    serials = [line.partition("=")[2] for line in props.splitlines() if line.startswith("ID_SERIAL=")]
    if len(serials) != 1 or not serials[0].strip():
        raise ValueError("The verified disk has no installer-visible serial number")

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


STAGE_FILES = """
import json
from pathlib import Path
import sys

root = Path(sys.argv[1])
for relative, content in json.loads(sys.argv[2]).items():
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    path.chmod(0o644)
"""


AC_POWER_STAGE = """
from pathlib import Path
import sys

root = Path(sys.argv[1])
profiles = root / "etc/dconf/profile"
profiles.mkdir(parents=True, exist_ok=True)
defaults = {
    "user": ["user-db:user"],
    "gdm": ["user-db:user", "system-db:gdm", "file-db:/usr/share/gdm/greeter-dconf-defaults"],
}
for name, fallback in defaults.items():
    path = profiles / name
    lines = path.read_text().splitlines() if path.exists() else fallback
    if "system-db:supportusb" in lines:
        continue
    # Place the shared defaults after the user's database and before later system defaults.
    index = next((i for i, line in enumerate(lines) if line.strip() and not line.lstrip().startswith("#")), None)
    if index is None or not lines[index].startswith(("user-db:", "service-db:")):
        raise SystemExit("Could not identify the user database in the Ubuntu dconf profile")
    lines.insert(index + 1, "system-db:supportusb")
    path.write_text("\\n".join(lines) + "\\n")
"""


SSH_INSTALL = r"""#!/bin/sh
set -eu
account=$1
key=$(cat /usr/local/lib/support-usb-ssh/controller.pub)
runuser -u "$account" -- /bin/sh -c '
    umask 077
    mkdir -p "$HOME/.ssh"
    chmod 0700 "$HOME/.ssh"
    keys=$HOME/.ssh/authorized_keys
    touch "$keys"
    chmod 0600 "$keys"
    grep -qxF -- "$1" "$keys" || printf "\n%s\n" "$1" >> "$keys"
' sh "$key"
export DEBIAN_FRONTEND=noninteractive
apt-get -o Acquire::Retries=2 -o Acquire::http::Timeout=20 -o Acquire::https::Timeout=20 update
apt-get -o Acquire::Retries=2 -o DPkg::Lock::Timeout=180 install -y --no-install-recommends openssh-server
install -d -m 0755 /run/sshd
/usr/sbin/sshd -t
systemctl enable --now ssh.socket
"""


def controller_key(value):
    fields = value.strip().split()
    if len(fields) < 2 or fields[0] != "ssh-ed25519" or "\n" in value.strip() or "\r" in value.strip():
        raise ValueError("Select the exported controller.pub Ed25519 public key")
    try:
        raw = base64.b64decode(fields[1], validate=True)
    except ValueError:
        raise ValueError("The controller public key has invalid encoding") from None
    if len(raw) != 51 or raw[:19] != b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20":
        raise ValueError("The controller public key is not a valid Ed25519 key")
    return " ".join(fields[:2])


def ssh_stage(username, public_key):
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,30}", username):
        raise ValueError("Choose a valid Ubuntu account name")
    card = "/usr/local/lib/support-usb-ssh/Ubuntu-Connection.py"
    service = (
        "[Unit]\nDescription=Set up key-only Support USB SSH\n"
        "Wants=network-online.target\nAfter=network-online.target cloud-final.service\n"
        "ConditionPathExists=!/var/lib/support-usb-ssh/ready\n"
        "[Service]\nType=oneshot\nUMask=0077\nStateDirectory=support-usb-ssh\nTimeoutStartSec=10min\n"
        f"ExecStart=/bin/sh /usr/local/lib/support-usb-ssh/install.sh {username}\n"
        "ExecStartPost=/usr/bin/touch /var/lib/support-usb-ssh/ready\n"
    )
    timer = (
        "[Unit]\nDescription=Retry Support USB SSH setup\n"
        "ConditionPathExists=!/var/lib/support-usb-ssh/ready\n"
        "[Timer]\nOnBootSec=30s\nOnUnitInactiveSec=5min\n"
        "[Install]\nWantedBy=timers.target\n"
    )
    files = {
        "etc/ssh/sshd_config.d/00-support-usb.conf":
            "PermitRootLogin no\nPasswordAuthentication no\nKbdInteractiveAuthentication no\n"
            "AuthenticationMethods publickey\nAllowAgentForwarding no\nX11Forwarding no\n"
            f"AllowTcpForwarding local\nPermitOpen 127.0.0.1:9120\nAllowUsers {username}\n",
        "usr/local/lib/support-usb-ssh/controller.pub": controller_key(public_key) + "\n",
        "usr/local/lib/support-usb-ssh/install.sh": SSH_INSTALL,
        "etc/systemd/system/support-usb-ssh.service": service,
        "etc/systemd/system/support-usb-ssh.timer": timer,
        card.lstrip("/"): Path(__file__).with_name("Ubuntu-Connection.py").read_text(),
        "usr/local/share/applications/support-usb-ubuntu-connection.desktop": (
            "[Desktop Entry]\nType=Application\nName=Ubuntu Support Connection\n"
            "Comment=Show the address and fingerprint for owner-approved support\n"
            f"Exec=/usr/bin/python3 {card} {username} --desktop\n"
            "Icon=network-workgroup\nTerminal=true\nCategories=System;Network;\n"
        ),
    }
    return [
        ["python3", "-c", STAGE_FILES, "/target", json.dumps(files)],
        ["systemctl", "--root=/target", "enable", "support-usb-ssh.timer"],
    ]


def ac_power_stage():
    files = {
        "etc/systemd/logind.conf.d/70-support-usb-ac.conf":
            "[Login]\nHandleLidSwitchExternalPower=ignore\n",
        "etc/dconf/db/supportusb.d/00-power":
            "[org/gnome/settings-daemon/plugins/power]\n"
            "sleep-inactive-ac-type='nothing'\nsleep-inactive-ac-timeout=0\nlid-close-ac-action='nothing'\n",
    }
    return [
        ["python3", "-c", STAGE_FILES, "/target", json.dumps(files)],
        ["python3", "-c", AC_POWER_STAGE, "/target"],
        ["curtin", "in-target", "--target=/target", "--", "dconf", "update"],
    ]


def hermes_stage():
    source = Path(__file__).with_name("hermes")
    if not source.is_dir():
        source = Path(__file__).resolve().parents[1] / "provision" / "hermes"
    launcher = "support-usb-hermes-desktop"
    setup = "support-usb-hermes-setup.desktop"
    checkout = ("install.sh", "support-usb-hermes", "support-usb-hermes.service", launcher, setup,
                "support-usb-hermes-web.desktop", "support-usb-hermes-terminal.desktop")
    units = ("support-usb-hermes-bootstrap.service", "support-usb-hermes-bootstrap.timer")
    files = {f"usr/local/lib/support-usb-hermes/{name}": (source / name).read_text() for name in checkout}
    files.update({f"etc/systemd/system/{name}": (source / name).read_text() for name in units})
    files[f"usr/local/bin/{launcher}"] = files[f"usr/local/lib/support-usb-hermes/{launcher}"]
    files[f"usr/local/share/applications/{setup}"] = files[f"usr/local/lib/support-usb-hermes/{setup}"]
    return [
        ["python3", "-c", STAGE_FILES, "/target", json.dumps(files)],
        ["systemctl", "--root=/target", "enable", "support-usb-hermes-bootstrap.timer"],
    ]


def wifi_access_point(ssid, password, *, hidden=False):
    if not 1 <= len(ssid.encode("utf-8")) <= 32 or any(not char.isprintable() for char in ssid):
        raise ValueError("Enter the exact Wi-Fi name, up to 32 bytes")
    if not (re.fullmatch(r"[ -~]{8,63}", password) or re.fullmatch(r"[0-9a-fA-F]{64}", password)):
        raise ValueError("Enter a WPA personal passphrase of 8 to 63 ASCII characters or a 64-digit hex key")
    access_point = {"password": password}
    if hidden:
        access_point["hidden"] = True
    return access_point


def wifi_network(mac, ssid, password, *, hidden=False, backups=()):
    if not re.fullmatch(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", mac):
        raise ValueError("Enter the Wi-Fi adapter's permanent MAC address")
    if int(mac[:2], 16) & 1 or mac == "00:00:00:00:00:00":
        raise ValueError("Enter a unicast Wi-Fi adapter address")
    points = {}
    for name, secret, is_hidden in ((ssid, password, hidden), *backups):
        if name in points:
            raise ValueError("Enter each Wi-Fi name once")
        points[name] = wifi_access_point(name, secret, hidden=is_hidden)
    return {
        "version": 2,
        "renderer": "NetworkManager",
        "wifis": {
            "support-wifi": {
                "match": {"macaddress": mac.lower()},
                "dhcp4": True,
                "dhcp6": True,
                "access-points": points,
            },
        },
    }


def seed(record, hostname, username, password_hash, *, interactive_network=False, network=None, with_hermes=False,
         keep_awake_on_ac=False, ssh_public_key=None):
    if not isinstance(record, dict) or record.get("version") != 1:
        raise ValueError("Select a version 1 record from Install-Target.py")
    disk = record.get("disk")
    if not record.get("machine") or not isinstance(disk, dict) or not (disk.get("serial") or disk.get("wwn")):
        raise ValueError("The record must contain the machine and disk identities")
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,30}", username):
        raise ValueError("Choose a lowercase Ubuntu username that begins with a letter")
    if username in {"root", "operator", "admin", "sudo", "users", "nobody", "ubuntu"}:
        raise ValueError("Choose a username that Ubuntu does not reserve in the installer")
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", hostname):
        raise ValueError("Choose a lowercase hostname of up to 63 characters")
    if not password_hash.startswith("$6$"):
        raise ValueError("A SHA-512 password hash is required")
    disk_guard = Path(__file__).with_name("Install-Target.py").read_text()
    document = {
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
    if network is not None:
        document["autoinstall"]["network"] = network
    if with_hermes:
        document["autoinstall"]["late-commands"] = hermes_stage()
    if keep_awake_on_ac:
        document["autoinstall"].setdefault("late-commands", []).extend(ac_power_stage())
    if ssh_public_key is not None:
        document["autoinstall"].setdefault("late-commands", []).extend(ssh_stage(username, ssh_public_key))
    return document


def write_private(path, content):
    reserved = False
    staging = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                prefix=".support-usb-", delete=False) as output:
            staging = Path(output.name)
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
        # Reserve the name exclusively, then publish the completed document.
        # This also works on removable media that do not support hard links.
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        reserved = True
        os.close(descriptor)
        staging.replace(path)
        reserved = False
    finally:
        if staging is not None:
            staging.unlink(missing_ok=True)
        if reserved:
            path.unlink(missing_ok=True)


def write_seed(path, document, *, nocloud=False):
    content = json.dumps(document, indent=2) + "\n"
    if not nocloud:
        write_private(path, content)
        return
    path.mkdir(mode=0o700)
    metadata = path / "meta-data"
    try:
        write_private(metadata, f"instance-id: support-usb-{uuid.uuid4()}\n")
        write_private(path / "user-data", "#cloud-config\n" + content)
    except BaseException:
        metadata.unlink(missing_ok=True)
        path.rmdir()
        raise


def private_prompt(prompt):
    with warnings.catch_warnings():
        warnings.simplefilter("error", GetPassWarning)
        try:
            return getpass(prompt)
        except GetPassWarning:
            raise ValueError("Open a terminal that can hide passwords before creating the seed") from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path)
    parser.add_argument("output", type=Path, help="New private autoinstall.yaml file or NoCloud directory")
    parser.add_argument("--nocloud", action="store_true", help="Generate user-data and meta-data for a CIDATA volume")
    parser.add_argument("--hostname", required=True)
    parser.add_argument("--username", required=True)
    parser.add_argument("--interactive-network", action="store_true", help="Open Ubuntu's network screen")
    parser.add_argument("--wifi-mac", help="Permanent MAC address of the target Wi-Fi adapter")
    parser.add_argument("--wifi-ssid", help="Exact Wi-Fi network name")
    parser.add_argument("--wifi-hidden", action="store_true", help="Connect to a hidden Wi-Fi network")
    parser.add_argument("--backup-wifi", action="append", default=[], metavar="SSID",
                        help="Save another WPA personal network for the same adapter. Repeat for each network.")
    parser.add_argument("--hidden-backup-wifi", action="append", default=[], metavar="SSID",
                        help="Save another hidden WPA personal network for the same adapter.")
    parser.add_argument("--with-hermes", action="store_true", help="Install Hermes automatically after Ubuntu boots")
    parser.add_argument("--keep-awake-on-ac", action="store_true", help="Keep Ubuntu awake and running on charger power")
    parser.add_argument("--controller-public-key", type=Path, help="Authorize this Ed25519 public key on first boot")
    args = parser.parse_args()
    backups = [(name, False) for name in args.backup_wifi] + [(name, True) for name in args.hidden_backup_wifi]
    if ((args.wifi_mac is None) != (args.wifi_ssid is None) or
            ((args.wifi_hidden or backups) and args.wifi_mac is None)):
        parser.error("Provide both --wifi-mac and --wifi-ssid to configure Wi-Fi.")
    names = [args.wifi_ssid, *(name for name, _hidden in backups)]
    if len(names) != len(set(names)):
        parser.error("Enter each Wi-Fi name once.")
    try:
        if args.output.exists() or args.output.is_symlink():
            raise ValueError("Choose a new output file")
        record = json.loads(args.record.read_text())
        print("Using this seed will erase the recorded disk when Ubuntu installs.")
        if input("Type ERASE RECORDED DISK to prepare the seed: ") != "ERASE RECORDED DISK":
            raise ValueError("Disk replacement was not requested")
        password = private_prompt("New Ubuntu password: ")
        if len(password) < 12 or "\r" in password or "\n" in password:
            raise ValueError("Use a password of at least 12 characters")
        if password != private_prompt("Repeat the new password: "):
            raise ValueError("The passwords did not match")
        password_hash = subprocess.check_output(
            ["openssl", "passwd", "-6", "-stdin"], input=password + "\n", text=True, timeout=10,
        ).strip()
        network = None
        if args.wifi_mac is not None:
            primary = private_prompt(f"Wi-Fi password for {args.wifi_ssid!r}: ")
            additional = [(name, private_prompt(f"Wi-Fi password for {name!r}: "), hidden)
                          for name, hidden in backups]
            network = wifi_network(args.wifi_mac, args.wifi_ssid, primary,
                                   hidden=args.wifi_hidden, backups=additional)
        document = seed(record, args.hostname, args.username, password_hash,
                        interactive_network=args.interactive_network, network=network, with_hermes=args.with_hermes,
                        keep_awake_on_ac=args.keep_awake_on_ac,
                        ssh_public_key=args.controller_public_key.read_text() if args.controller_public_key else None)
        write_seed(args.output, document, nocloud=args.nocloud)
    except (EOFError, OSError, subprocess.SubprocessError, ValueError) as error:
        parser.exit(1, f"Seed creation stopped: {error}\n")
    print(f"Saved {args.output}. Keep this file private.")


if __name__ == "__main__":
    main()
