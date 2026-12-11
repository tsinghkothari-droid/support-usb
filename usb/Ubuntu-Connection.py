"""Show the connection settings from a Support USB Ubuntu installation."""

import argparse
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess


UNIT = "support-usb-ssh.service"
READY = Path("/var/lib/support-usb-ssh/ready")
HOST_KEY = "/etc/ssh/ssh_host_ed25519_key.pub"


def output(*argv):
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=3).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def addresses(bindings):
    raw = output("/usr/sbin/ip", "-j", "address", "show", "up", "scope", "global")
    result = []
    for interface in json.loads(raw or "[]"):
        for item in interface.get("addr_info", []):
            # ip can leave an empty entry when scope filtering removes an address.
            local = item.get("local")
            if not local:
                continue
            address = ipaddress.ip_address(local)
            if address.is_loopback or address.is_link_local or address.is_unspecified or address.is_multicast:
                continue
            wildcard = "0.0.0.0" if address.version == 4 else "::"
            if bindings.isdisjoint({"*", wildcard, str(address)}):
                continue
            if item.get("tentative") or item.get("dadfailed") or item.get("deprecated"):
                continue
            result.append((address.version, str(address), interface["ifname"]))
    return [f"{address} ({name})" for _, address, name in sorted(set(result))]


def connection_card(username):
    settings = f"Platform: Linux\nConnection: Existing SSH server\nAccount: {username}\nPort: 22"
    if not READY.is_file():
        state = output("/usr/bin/systemctl", "is-active", UNIT)
        if state == "failed":
            message = "SSH setup stopped. Check your Internet connection. Ubuntu will retry automatically."
        elif state == "activating":
            message = "Ubuntu is setting up SSH."
        else:
            message = "Ubuntu is waiting to set up SSH. Connect this computer to the Internet if needed."
        return False, f"{message}\n\n{settings}\n\nDetails: sudo journalctl -u {UNIT}"

    if "active" not in output("/usr/bin/systemctl", "is-active", "ssh.socket", "ssh.service").splitlines():
        return False, f"SSH is stopped. Check ssh.socket and ssh.service.\n\n{settings}"

    fingerprint = output("/usr/bin/ssh-keygen", "-l", "-f", HOST_KEY, "-E", "sha256").split()
    if len(fingerprint) < 2 or not re.fullmatch(r"SHA256:[A-Za-z0-9+/]{43}", fingerprint[1]):
        return False, f"Ubuntu could not read its public Ed25519 host key.\n\n{settings}"

    listeners = output("/usr/bin/ss", "-H", "-ltn", "sport = :22")
    bindings = {fields[3].rpartition(":")[0].strip("[]")
                for line in listeners.splitlines() if len(fields := line.split()) >= 5}
    if not bindings:
        return False, f"SSH has no listener on port 22. Check its configuration.\n\n{settings}"
    try:
        candidates = addresses(bindings)
    except (ValueError, KeyError, TypeError):
        candidates = []
    if not candidates:
        return False, f"SSH has no usable network address. Check Wi-Fi or Ethernet.\n\n{settings}"
    lines = "\n".join(candidates)
    return True, (
        f"{settings}\n\nAddresses on this computer\n{lines}\n\n"
        f"Ed25519 fingerprint\n{fingerprint[1]}\n\n"
        "Use an address your controller can reach. Compare the fingerprint before approving the pair."
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("account", help="Ubuntu account selected during installation")
    parser.add_argument("--desktop", action="store_true", help="Show a desktop dialog if available")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,30}", args.account):
        parser.error("Enter the Ubuntu account selected during installation")
    ready, message = connection_card(args.account)
    if args.desktop and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        zenity = Path("/usr/bin/zenity")
        if zenity.is_file():
            dialog = subprocess.run(
                [str(zenity), "--text-info", "--title=Ubuntu Support Connection", "--width=580", "--height=425"],
                input=message + "\n", text=True
            )
            if dialog.returncode in {0, 1}:
                return 0 if ready else 1
    print(message)
    if args.desktop:
        try:
            input("\nPress Enter to close.")
        except EOFError:
            pass
    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
