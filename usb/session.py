#!/usr/bin/env python3
"""Owner-launched isolated sshd session. Requires Linux, systemd, and root."""
import argparse
import ipaddress
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path("/run/support-usb-session")
UNIT = "support-usb-session.service"


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["start", "stop"])
    parser.add_argument("--controller-ip")
    parser.add_argument("--public-key")
    parser.add_argument("--mode", choices=["diagnostics", "assisted"], default="diagnostics")
    parser.add_argument("--minutes", type=int, default=30)
    args = parser.parse_args()
    if sys.platform != "linux" or os.geteuid() != 0:
        parser.error("Run this on Linux with sudo or the graphical launcher.")
    if ROOT.is_symlink() or (ROOT.exists() and ROOT.stat().st_uid != 0):
        parser.error("Unsafe session directory. No files were changed.")
    if args.action == "stop":
        if not ROOT.exists():
            parser.error("No Support USB session directory exists.")
        load_state = subprocess.check_output(
            ["systemctl", "show", "--property=LoadState", "--value", UNIT], text=True).strip()
        if load_state != "not-found":
            run("systemctl", "stop", UNIT)
        if ROOT.exists():
            shutil.rmtree(ROOT)
        print("Support session stopped.")
        return
    if ROOT.exists():
        parser.error("A session directory already exists. Stop the previous session first.")
    if not args.controller_ip or not args.public_key or not 1 <= args.minutes <= 120:
        parser.error("Specify --controller-ip, --public-key, and a duration of 1–120 minutes.")
    try:
        controller_ip = str(ipaddress.ip_address(args.controller_ip))
    except ValueError:
        parser.error("Enter the controller's IPv4 or IPv6 address.")
    if "%" in controller_ip:
        parser.error("Use an address without a zone identifier.")
    bundle = Path(__file__).resolve().parent
    sys.path.insert(0, str(bundle))
    from support_usb.transport import public_key, fingerprint
    try:
        key = public_key(Path(args.public_key).read_text())
    except (OSError, ValueError):
        parser.error("Select a readable Ed25519 controller public key exported by Support USB.")
    for executable in ("systemctl", "systemd-run", "ssh-keygen", "/usr/sbin/sshd"):
        if not shutil.which(executable):
            parser.error(f"Missing {executable}. Install OpenSSH server and systemd first.")
    if not Path("/run/systemd/system").is_dir():
        parser.error("This launcher requires a running systemd system.")
    os.umask(0o077)
    ROOT.mkdir(mode=0o700)
    started = False
    try:
        shutil.copytree(bundle / "support_usb", ROOT / "support_usb", ignore=shutil.ignore_patterns("__pycache__"))
        (ROOT / "authorized_keys").write_text("restrict " + key + "\n")
        policy = {"expires": time.time() + args.minutes * 60, "mode": args.mode}
        (ROOT / "policy.json").write_text(json.dumps(policy))
        run("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(ROOT / "host_key"))
        (ROOT / "sshd_config").write_text(f"""Port 22222
HostKey {ROOT}/host_key
PidFile {ROOT}/sshd.pid
AuthorizedKeysFile {ROOT}/authorized_keys
PasswordAuthentication no
KbdInteractiveAuthentication no
PubkeyAuthentication yes
AuthenticationMethods publickey
PermitRootLogin prohibit-password
AllowUsers root@{controller_ip}
UsePAM yes
StrictModes yes
PermitUserEnvironment no
DisableForwarding yes
PermitTTY no
X11Forwarding no
MaxAuthTries 3
MaxSessions 2
MaxStartups 3:30:6
LoginGraceTime 20
ClientAliveInterval 15
ClientAliveCountMax 2
ForceCommand /usr/bin/python3 -I {ROOT}/endpoint.py
""")
        (ROOT / "endpoint.py").write_text(
            f"import sys\nsys.path.insert(0, {str(ROOT)!r})\n"
            "from support_usb.guard import main\n"
            f"sys.argv = ['guard', {str(ROOT / 'policy.json')!r}]\nsys.exit(main())\n")
        Path("/run/sshd").mkdir(mode=0o755, exist_ok=True)
        run("/usr/sbin/sshd", "-t", "-f", str(ROOT / "sshd_config"))
        run("systemd-run", "--unit=" + UNIT, "--collect", "--property=Type=exec",
            "--property=RuntimeMaxSec=" + str(args.minutes * 60), "--property=KillMode=control-group",
            "--property=TimeoutStopSec=5", "/usr/sbin/sshd", "-D", "-e", "-f", str(ROOT / "sshd_config"))
        started = True
        time.sleep(1)
        run("systemctl", "is-active", "--quiet", UNIT)
        addresses = subprocess.check_output(["hostname", "-I"], text=True).strip()
        card = {"addresses": addresses, "port": 22222, "username": "root", "transport": "session",
                "fingerprint": fingerprint((ROOT / "host_key.pub").read_text()), **policy}
        print(json.dumps(card, indent=2))
    except BaseException:
        if started:
            subprocess.run(["systemctl", "stop", UNIT], check=False)
        shutil.rmtree(ROOT)
        raise


if __name__ == "__main__":
    main()
