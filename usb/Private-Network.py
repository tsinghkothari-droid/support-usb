"""Import a private, split-tunnel WireGuard profile into NetworkManager."""

import argparse
import base64
import binascii
import configparser
import fcntl
from ipaddress import ip_interface, ip_network
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import UUID


PROFILE = "support-wg"
LOCK = Path("/run/support-usb-wireguard.lock")
STATE = Path("/var/lib/support-usb-wireguard")
SECTION_FIELDS = {
    "Interface": {"PrivateKey", "Address"},
    "Peer": {"PublicKey", "PresharedKey", "AllowedIPs", "Endpoint", "PersistentKeepalive"},
}


def wireguard_key(value):
    try:
        raw = base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error):
        raise ValueError("The profile contains an invalid WireGuard key.") from None
    if len(raw) != 32 or not any(raw):
        raise ValueError("The profile contains an invalid WireGuard key.")
    return base64.b64encode(raw).decode("ascii")


def host_routes(value, parse_address):
    try:
        addresses = [parse_address(entry.strip()) for entry in value.split(",")]
    except ValueError:
        raise ValueError("Enter individual IP addresses with /32 or /128.") from None
    if any(address.network.prefixlen != address.max_prefixlen or address.ip.is_unspecified or
           address.ip.is_multicast for address in addresses):
        raise ValueError("Use only /32 or /128 routes for a support profile.")
    return ", ".join(str(address) for address in addresses)


def parse_network(value):
    return ip_interface(ip_network(value, strict=True).with_prefixlen)


def normalized_profile(raw):
    if len(raw) > 8192 or not raw.isascii():
        raise ValueError("Choose an ASCII WireGuard profile up to 8 KiB.")
    parser = configparser.ConfigParser(interpolation=None, inline_comment_prefixes=("#",))
    parser.optionxform = str
    try:
        parser.read_string(raw)
    except configparser.Error:
        raise ValueError("The WireGuard profile could not be read.") from None
    if parser.defaults() or set(parser.sections()) != SECTION_FIELDS.keys():
        raise ValueError("Use one Interface section and one Peer section.")
    for section, fields in SECTION_FIELDS.items():
        if set(parser[section]) - fields:
            raise ValueError("The support profile accepts only keys, addresses, endpoint and keepalive.")
    try:
        local = parser["Interface"]
        peer = parser["Peer"]
        private_key = wireguard_key(local["PrivateKey"])
        public_key = wireguard_key(peer["PublicKey"])
        local_addresses = host_routes(local["Address"], ip_interface)
        routes = host_routes(peer["AllowedIPs"], parse_network)
        endpoint = peer["Endpoint"]
    except KeyError:
        raise ValueError("The profile needs an address, both keys, peer routes, and an endpoint.") from None
    match = re.fullmatch(r"(?:[A-Za-z0-9.-]+|\[[A-Fa-f0-9:]+\]):([0-9]{1,5})", endpoint)
    if not match or not 1 <= int(match[1]) <= 65535:
        raise ValueError("Enter a WireGuard endpoint with a host and UDP port.")
    keepalive = peer.get("PersistentKeepalive", "25")
    if not re.fullmatch(r"[0-9]{1,5}", keepalive) or int(keepalive) > 65535:
        raise ValueError("Enter a keepalive interval from 0 to 65535 seconds.")
    psk = f"PresharedKey={wireguard_key(peer['PresharedKey'])}\n" if "PresharedKey" in peer else ""
    return (
        f"[Interface]\nPrivateKey={private_key}\nAddress={local_addresses}\n"
        f"[Peer]\nPublicKey={public_key}\n{psk}AllowedIPs={routes}\n"
        f"Endpoint={endpoint}\nPersistentKeepalive={keepalive}\n"
    )


def nmcli(*arguments, timeout=35):
    return subprocess.run(["nmcli", *arguments], capture_output=True, text=True, timeout=timeout,
                          env={**os.environ, "LC_ALL": "C"})


def profile_uuid():
    result = nmcli("-t", "-f", "NAME,UUID,TYPE", "connection", "show")
    if result.returncode:
        raise ValueError("NetworkManager is unavailable.")
    names = [line.split(":") for line in result.stdout.splitlines() if line.startswith(PROFILE + ":")]
    if not names:
        return None
    if len(names) != 1 or len(names[0]) != 3 or names[0][2] != "wireguard":
        raise ValueError(f"NetworkManager already uses the name {PROFILE}.")
    return str(UUID(names[0][1]))


def join(profile):
    with profile.open("r", encoding="ascii") as source:
        config = normalized_profile(source.read(8193))
    if profile_uuid():
        raise ValueError(f"Remove the existing {PROFILE} connection before importing a new one.")
    with TemporaryDirectory(prefix="support-usb-") as directory:
        target = Path(directory) / f"{PROFILE}.conf"
        with target.open("x", encoding="ascii") as output:
            output.write(config)
        target.chmod(0o600)
        result = nmcli("connection", "import", "type", "wireguard", "file", str(target))
    if result.returncode:
        raise ValueError("NetworkManager could not import the support profile.")
    identity = profile_uuid()
    if not identity:
        raise ValueError("NetworkManager did not return the imported support profile.")
    STATE.mkdir(mode=0o700, exist_ok=True)
    (STATE / "uuid").write_text(identity + "\n", encoding="ascii")
    activation = nmcli("--wait", "25", "connection", "up", "uuid", identity)
    if activation.returncode:
        if "unmanaged" in activation.stderr:
            raise ValueError(f"The profile is saved. NetworkManager policy blocks {PROFILE} from starting.")
        raise ValueError(f"The profile is saved. Connect to a network, then start {PROFILE} in NetworkManager.")
    print(f"{PROFILE} is active. Check the route to your paired controller and verify the SSH host fingerprint.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("join", help="Save and activate an owner-provided profile").add_argument("profile", type=Path)
    commands.add_parser("leave", help="Remove the saved support VPN profile")
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error("Run this command with sudo to manage a shared connection profile.")
    try:
        with LOCK.open("a") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            if args.command == "join":
                join(args.profile)
            else:
                identity = profile_uuid()
                record = STATE / "uuid"
                if identity:
                    if not record.is_file() or record.read_text(encoding="ascii").strip() != identity:
                        raise ValueError("The existing profile belongs to another setup. Review it in NetworkManager.")
                    if nmcli("connection", "delete", "uuid", identity).returncode:
                        raise ValueError("NetworkManager could not remove the support profile.")
                record.unlink(missing_ok=True)
                print(f"{PROFILE} is removed.")
    except UnicodeError:
        print("Choose an ASCII WireGuard profile.", file=sys.stderr)
        return 1
    except (OSError, subprocess.TimeoutExpired):
        print("Could not read the profile or contact NetworkManager.", file=sys.stderr)
        return 1
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
