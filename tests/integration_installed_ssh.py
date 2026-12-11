"""Exercise installed Ubuntu SSH setup inside the disposable CI container."""

import os
from pathlib import Path
import runpy
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from support_usb import transport  # noqa: E402


def run(*args):
    return subprocess.check_output(args, text=True, timeout=240)


def main():
    if os.environ.get("SUPPORT_USB_DISPOSABLE_TEST") != "1" or os.geteuid() != 0 or os.getpid() == 1:
        raise SystemExit("Run this test in the disposable Ubuntu test container")
    identity = Path("/root/controller-state/controller_ed25519")
    recipe = runpy.run_path(ROOT / "usb" / "Ubuntu-Autoinstall.py")
    account = "supportowner"
    run("useradd", "--create-home", "--shell", "/bin/bash", account)
    stage, enable = recipe["ssh_stage"](account, identity.with_suffix(".pub").read_text())
    stage[3] = "/"
    run(*stage)
    run(*(arg.replace("--root=/target", "--root=/") for arg in enable))
    run("systemctl", "daemon-reload")
    run("systemctl", "start", "support-usb-ssh.service")
    run("systemctl", "is-enabled", "ssh.socket", "support-usb-ssh.timer")
    assert Path("/var/lib/support-usb-ssh/ready").is_file()

    endpoint = transport.scan("127.0.0.1", 22)
    device = dict(endpoint, username=account, transport="ssh", platform="linux")
    result = transport.execute(device, identity, {"operation": "diagnostic", "name": "system", "command": "id -un"})
    assert result["exit_code"] == 0 and result["stdout"].strip() == account, result
    refused = transport.execute(device | {"username": "root"}, identity,
                                {"operation": "diagnostic", "name": "system", "command": "id -un"})
    assert refused["exit_code"] == 255, refused
    settings = run("/usr/sbin/sshd", "-T")
    assert "authenticationmethods publickey\n" in settings and "passwordauthentication no\n" in settings
    print("PASS: first-boot SSH accepts the controller key for the intended user and rejects root.")


if __name__ == "__main__":
    main()
