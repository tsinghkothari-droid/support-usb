"""Exercise the controller against the isolated Windows CI fixture."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from support_usb import diagnostics, transport  # noqa: E402


def main():
    port, username, identity_path, host_key_path = sys.argv[1:5]
    expect_denied = "--expect-denied" in sys.argv[5:]
    identity = Path(identity_path)
    expected_key = Path(host_key_path).with_suffix(".pub").read_text()
    paired = transport.scan("127.0.0.1", int(port))
    assert paired["fingerprint"] == transport.fingerprint(expected_key)
    device = dict(paired, username=username, transport="existing", platform="windows")
    packet = {"command": diagnostics.diagnostic("windows", "system"), "timeout": 15}
    system = transport.execute(device, identity, packet)
    if expect_denied:
        assert system["exit_code"] != 0 and "Permission denied (publickey)" in system["stderr"], system
        print("PASS Windows rejects the controller key")
        return
    assert system["exit_code"] == 0, system
    assert "Windows" in json.loads(system["stdout"])["Caption"], system
    print("PASS pinned SSH login and PowerShell system diagnostics on Windows")

    wrong_key = transport.public_key(identity.with_suffix(".pub").read_text())
    rejected = transport.execute(dict(device, host_key=wrong_key), identity, packet)
    assert rejected["exit_code"] != 0 and "Host key verification failed" in rejected["stderr"], rejected
    print("PASS unrecognized Windows host key is rejected")


if __name__ == "__main__":
    main()
