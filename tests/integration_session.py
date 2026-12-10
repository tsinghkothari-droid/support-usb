"""Run inside a disposable Linux container booted with systemd as PID 1."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from support_usb import transport  # noqa: E402


def run(*args):
    return subprocess.run(args, check=True, capture_output=True, text=True).stdout


def main():
    if os.environ.get("SUPPORT_USB_DISPOSABLE_TEST") != "1" or os.geteuid() != 0:
        raise SystemExit("Disposable root Linux/systemd test only")
    bundle = Path("/opt/support-usb-kit")
    identity = Path("/root/controller-state/controller_ed25519")
    baseline = hashlib.sha256(Path("/etc/ssh/sshd_config").read_bytes()).digest()
    unit_before = run("systemctl", "show", "ssh.service", "--property=ActiveState", "--value")

    def start():
        output = run("python3", str(bundle/"session.py"), "start", "--controller-ip", "127.0.0.1",
                     "--public-key", str(bundle/"controller.pub"), "--mode", "diagnostics", "--minutes", "1")
        card = json.loads(output)
        assert card["port"] == 22222
        scan = transport.scan("127.0.0.1", 22222)
        assert scan["fingerprint"] == card["fingerprint"]
        target = dict(scan, username="root", transport="session", platform="linux")
        result = transport.execute(target, identity, {"operation": "diagnostic", "name": "system"})
        assert result["exit_code"] == 0, result
        result = transport.execute(target, identity, {"operation": "exec", "command": "id"})
        assert result["exit_code"] == 126, result
        return card

    start()
    print("PASS actual launcher starts a key-pinned diagnostic session", flush=True)
    run("python3", str(bundle/"session.py"), "stop")
    assert not Path("/run/support-usb-session").exists()
    assert hashlib.sha256(Path("/etc/ssh/sshd_config").read_bytes()).digest() == baseline
    assert run("systemctl", "show", "ssh.service", "--property=ActiveState", "--value") == unit_before
    print("PASS manual stop removes session and preserves the existing SSH service", flush=True)
    start()
    print("Waiting for the real one-minute systemd expiry…", flush=True)
    deadline = time.monotonic() + 75
    while time.monotonic() < deadline:
        state = run("systemctl", "show", "support-usb-session.service", "--property=ActiveState", "--value").strip()
        if state not in ("active", "activating", "deactivating"):
            break
        time.sleep(2)
    else:
        raise AssertionError("Session did not expire")
    try:
        transport.scan("127.0.0.1", 22222)
        raise AssertionError("Expired listener still accepts connections")
    except ValueError:
        pass
    run("python3", str(bundle/"session.py"), "stop")
    assert not Path("/run/support-usb-session").exists()
    print("PASS real systemd expiry closes listener; cleanup works after expiry", flush=True)


if __name__ == "__main__":
    main()
