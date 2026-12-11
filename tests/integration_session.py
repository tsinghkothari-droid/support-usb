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


def run(*args, input_text=None):
    return subprocess.run(args, check=True, capture_output=True, text=True, input=input_text).stdout


def main():
    if os.environ.get("SUPPORT_USB_DISPOSABLE_TEST") != "1" or os.geteuid() != 0:
        raise SystemExit("Disposable root Linux/systemd test only")
    bundle = Path("/opt/support-usb-kit")
    identity = Path("/root/controller-state/controller_ed25519")
    baseline = hashlib.sha256(Path("/etc/ssh/sshd_config").read_bytes()).digest()
    unit_before = run("systemctl", "show", "ssh.service", "--property=ActiveState", "--value")

    def check_diagnostics(card):
        assert card["port"] == 22222
        scan = transport.scan("127.0.0.1", 22222)
        assert scan["fingerprint"] == card["fingerprint"]
        target = dict(scan, username="root", transport="session", platform="linux")
        result = transport.execute(target, identity, {"operation": "diagnostic", "name": "system"})
        assert result["exit_code"] == 0, result
        result = transport.execute(target, identity, {"operation": "exec", "command": "id"})
        assert result["exit_code"] == 126, result

    start = ("sh", str(bundle/"Start-Linux.sh"), "--terminal")
    declined = run(*start, input_text="127.0.0.1\n\nn\n")
    assert "Session cancelled" in declined
    assert not Path("/run/support-usb-session").exists()
    invalid = subprocess.run(start, input="not-an-address\n\ny\n", text=True, capture_output=True)
    assert invalid.returncode == 2 and "Enter the controller's IPv4 or IPv6 address." in invalid.stderr
    assert not Path("/run/support-usb-session").exists()
    output = run(*start, input_text="127.0.0.1\n\ny\n")
    card = json.loads(output[output.index("{\n"):])
    assert card["mode"] == "diagnostics"
    check_diagnostics(card)
    print("PASS terminal launcher requires approval and starts a pinned diagnostic session", flush=True)
    run("sh", str(bundle/"Stop-Linux.sh"), "--terminal")
    assert not Path("/run/support-usb-session").exists()
    assert hashlib.sha256(Path("/etc/ssh/sshd_config").read_bytes()).digest() == baseline
    assert run("systemctl", "show", "ssh.service", "--property=ActiveState", "--value") == unit_before
    print("PASS manual stop removes session and preserves the existing SSH service", flush=True)
    output = run("python3", str(bundle/"session.py"), "start", "--controller-ip", "127.0.0.1",
                 "--public-key", str(bundle/"controller.pub"), "--mode", "diagnostics", "--minutes", "1")
    check_diagnostics(json.loads(output))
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
