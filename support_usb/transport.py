"""OpenSSH transport. Every operation pins a host key and uses one dedicated identity."""
import base64
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

from .process import run_bounded


RECONNECT_HOSTNAME_MAX_LENGTH = 135
DNS_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
TAILSCALE_NETWORKS = (ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48"))


def host_address(value):
    if not isinstance(value, str) or "%" in value:
        raise ValueError("Use a literal IP address without a zone identifier")
    return str(ipaddress.ip_address(value))


def local_hostname(value):
    error = "Enter a .local hostname or the full MagicDNS name from your private VPN."
    if not isinstance(value, str) or len(value) > RECONNECT_HOSTNAME_MAX_LENGTH:
        raise ValueError(error)
    name = value.strip().lower().removesuffix(".")
    if not re.fullmatch(rf"{DNS_LABEL}\.(?:local|{DNS_LABEL}\.ts\.net)", name):
        raise ValueError(error)
    return name


def resolve_local(name):
    name = local_hostname(name)
    # Use the system resolver so local DNS and VPN DNS settings apply.
    code = (
        "import json,socket,sys; "
        "print(json.dumps([a[4][0] for a in socket.getaddrinfo(sys.argv[1], None, type=socket.SOCK_STREAM) "
        "if len(a[4]) == 2 or a[4][3] == 0]))"
    )
    try:
        output = subprocess.check_output([sys.executable, "-c", code, name], text=True,
                                         stderr=subprocess.DEVNULL, timeout=4)
    except (OSError, subprocess.SubprocessError):
        return []
    addresses = dict.fromkeys(ipaddress.ip_address(address) for address in json.loads(output))
    if name.endswith(".ts.net"):
        addresses = [address for address in addresses if any(address in network for network in TAILSCALE_NETWORKS)]
    return [str(address) for address in sorted(addresses, key=lambda address: address.version)
            if not address.is_link_local or address.version == 4]


def public_key(value):
    fields = value.strip().split()
    if len(fields) < 2 or fields[0] != "ssh-ed25519" or "\n" in value.strip():
        raise ValueError("An OpenSSH Ed25519 public key is required")
    try:
        raw = base64.b64decode(fields[1], validate=True)
    except ValueError as error:
        raise ValueError("Invalid public key encoding") from error
    if len(raw) != 51 or raw[:19] != b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20":
        raise ValueError("Invalid Ed25519 public key")
    return " ".join(fields[:2])


def fingerprint(value):
    raw = base64.b64decode(public_key(value).split()[1])
    return "SHA256:" + base64.b64encode(hashlib.sha256(raw).digest()).decode().rstrip("=")


def scan(host, port):
    host = host_address(host)
    if not 1 <= port <= 65535:
        raise ValueError("Invalid SSH port")
    result = subprocess.run(["ssh-keyscan", "-T", "5", "-p", str(port), "-t", "ed25519", host],
                            capture_output=True, text=True, timeout=12)
    keys = set()
    for line in result.stdout.splitlines():
        if line and not line.startswith("#"):
            parts = line.split()
            if len(parts) >= 3:
                keys.add(public_key(" ".join(parts[1:3])))
    if len(keys) != 1:
        raise ValueError("Could not read one SSH host key. Check the address, port, and support session.")
    key = keys.pop()
    return {"host": host, "port": port, "host_key": key, "fingerprint": fingerprint(key)}


def pinned_ssh_args(device, identity, known):
    host = host_address(device["host"])
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.@\\-]{0,63}", device["username"]):
        raise ValueError("Invalid remote username")
    port = int(device["port"])
    key = public_key(device["host_key"])
    known.write_text(f"[{host}]:{port} {key}\n" if port != 22 else f"{host} {key}\n")
    known.chmod(0o600)
    args = [shutil.which("ssh") or "ssh", "-F", os.devnull,
            "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes", "-o", "IdentityAgent=none",
            "-o", "ForwardAgent=no", "-o", "ConnectTimeout=8",
            "-o", "StrictHostKeyChecking=yes", "-o", "HostKeyAlgorithms=ssh-ed25519",
            "-o", f"UserKnownHostsFile={known}", "-o", f"GlobalKnownHostsFile={os.devnull}",
            "-i", str(identity), "-p", str(port), "-l", device["username"]]
    return args, host


def execute(device, identity, packet):
    timeout = max(1, min(int(packet.get("timeout", 60)), 120))
    if device["transport"] == "session":
        command = "support-usb:" + base64.b64encode(json.dumps(packet).encode()).decode()
    elif device["platform"] == "windows":
        script = packet["command"]
        encoded = base64.b64encode(script.encode("utf-16le")).decode()
        command = "powershell.exe -NoLogo -NoProfile -NonInteractive -EncodedCommand " + encoded
    else:
        command = "sh -lc " + shlex.quote(packet["command"])
    with tempfile.TemporaryDirectory(prefix="support-usb-ssh-") as directory:
        args, host = pinned_ssh_args(device, identity, Path(directory) / "known_hosts")
        return run_bounded([*args, "-o", "ClearAllForwardings=yes", host, command], timeout + 10)
