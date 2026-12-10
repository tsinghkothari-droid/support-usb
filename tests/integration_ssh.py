"""Real SSH test. Run as root ONLY in a disposable Linux container."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from support_usb import transport  # noqa: E402
from support_usb.service import Service  # noqa: E402
from support_usb.state import Store  # noqa: E402


def main():
    if sys.platform != "linux" or os.geteuid() != 0 or os.environ.get("SUPPORT_USB_DISPOSABLE_TEST") != "1":
        raise SystemExit("Use a disposable Linux container with SUPPORT_USB_DISPOSABLE_TEST=1.")
    with tempfile.TemporaryDirectory(prefix="support-usb-test-", dir="/run") as directory:
        root = Path(directory)
        store = Store(root/"state")
        key = store.ensure_identity()
        (root/"authorized_keys").write_text("restrict " + key + "\n")
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(root/"host")], check=True)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        package_root = Path(__file__).resolve().parents[1]
        (root/"endpoint.py").write_text(f"import sys\nsys.path.insert(0,{str(package_root)!r})\n"
                                       "from support_usb.guard import main\n"
                                       f"sys.argv=['guard',{str(root/'policy.json')!r}]\nsys.exit(main())\n")
        policy = {"mode": "assisted", "expires": time.time()+300}
        (root/"policy.json").write_text(json.dumps(policy))
        (root/"sshd_config").write_text(f"""Port {port}
ListenAddress 127.0.0.1
ListenAddress 127.0.0.2
HostKey {root}/host
PidFile {root}/pid
AuthorizedKeysFile {root}/authorized_keys
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin prohibit-password
UsePAM yes
AllowUsers root@127.0.0.0/8
DisableForwarding yes
PermitTTY no
ForceCommand /usr/bin/python3 -I {root}/endpoint.py
""")
        Path("/run/sshd").mkdir(exist_ok=True)
        with (root/"sshd.log").open("w+") as log:
            server = subprocess.Popen(["/usr/sbin/sshd", "-D", "-e", "-f", str(root/"sshd_config")], stderr=log)
            try:
                for _ in range(30):
                    try:
                        with socket.create_connection(("127.0.0.1", port), timeout=.2):
                            break
                    except OSError:
                        time.sleep(.1)
                scan = transport.scan("127.0.0.1", port)
                assert scan["host_key"] == transport.public_key((root/"host.pub").read_text())
                device = store.pair(dict(scan, label="Disposable Linux", username="root", platform="linux",
                                         transport="session", mode="assisted", minutes=5,
                                         verified_fingerprint=scan["fingerprint"]))
                service = Service(store)
                result = service.diagnose(device["id"], "system")
                assert result["exit_code"] == 0 and "Linux" in result["stdout"], result
                print("PASS real SSH diagnostic with pinned host key")
                device = service.reconnect(device["id"], "127.0.0.2")
                assert device["host"] == "127.0.0.2" and device["fingerprint"] == scan["fingerprint"]
                assert service.diagnose(device["id"], "system")["exit_code"] == 0
                print("PASS reconnect to a new address with the original host key and account")
                offline = store.pair(dict(scan, host="127.0.0.3", label="Changed address",
                                          username="root", platform="linux", transport="session",
                                          mode="diagnostics", minutes=5, local_hostname="changed.local",
                                          verified_fingerprint=scan["fingerprint"]))
                with patch.object(transport, "resolve_local", return_value=["127.0.0.2"]):
                    assert service.diagnose(offline["id"], "system")["exit_code"] == 0
                assert store.device(offline["id"])["host"] == "127.0.0.2"
                print("PASS recovery after the old address refuses SSH")
                marker = root/"approved-marker"
                job = store.propose(device["id"], "printf approved > " + str(marker))
                assert not marker.exists()
                result = service.approve(job["id"], job["digest"])
                assert result["status"] == "finished" and marker.read_text() == "approved", result
                print("PASS approved repair executes exactly once through real SSH")
                try:
                    service.approve(job["id"], job["digest"])
                    raise AssertionError("Replay accepted")
                except PermissionError:
                    pass
                wrong_key = store.ensure_identity()
                result = transport.execute(device | {"host_key": wrong_key}, store.identity,
                                           {"operation": "diagnostic", "name": "system"})
                assert result["exit_code"] == 255 and "host key verification failed" in result["stderr"].lower(), result
                print("PASS changed host key rejected")
                (root/"policy.json").write_text(json.dumps(policy | {"mode": "diagnostics"}))
                result = transport.execute(device, store.identity, {"operation": "exec", "command": "id"})
                assert result["exit_code"] == 126 and "not allowed" in result["stderr"], result
                print("PASS target refuses exec in diagnostic-only mode")
                (root/"policy.json").write_text(json.dumps(policy | {"expires": time.time()-1}))
                result = service.diagnose(device["id"], "system")
                assert result["exit_code"] == 126 and "expired" in result["stderr"], result
                print("PASS target expiry rejects new commands")
                store.revoke(device["id"])
                try:
                    service.diagnose(device["id"], "system")
                    raise AssertionError("Revoked session accepted")
                except PermissionError:
                    pass
                print("PASS controller revocation blocks new operations")
            except BaseException:
                log.flush()
                log.seek(0)
                print(log.read(), file=sys.stderr)
                raise
            finally:
                server.terminate()
                server.wait(timeout=5)


if __name__ == "__main__":
    main()
