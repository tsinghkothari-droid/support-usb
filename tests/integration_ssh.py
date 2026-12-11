"""Real SSH test. Run as root ONLY in a disposable Linux container."""
import json
import os
from pathlib import Path
import select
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
from rdp_login_fixture import verify_rdp_login  # noqa: E402


def verify_desktop_tunnel(root, store, port):
    config = root / "sshd_config"
    config.write_text(config.read_text().replace("DisableForwarding yes",
                      "AllowTcpForwarding local\nPermitOpen 127.0.0.1:3389"))
    (root / "authorized_keys").write_text("restrict,port-forwarding " + store.ensure_identity() + "\n")
    server = subprocess.Popen(["/usr/sbin/sshd", "-D", "-e", "-f", str(config)],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(30):
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.1)
        scan = transport.scan("127.0.0.1", port)
        paired = dict(scan, label="RDP fixture", username="root", platform="linux",
                      transport="ssh", mode="assisted", minutes=5, verified_fingerprint=scan["fingerprint"])
        device = store.pair(paired)
        wrong_key = store.ensure_identity()
        wrong = store.pair(paired | {"host_key": wrong_key, "verified_fingerprint": transport.fingerprint(wrong_key)})
        command = [sys.executable, "-m", "support_usb", "--state", str(store.root), "desktop"]
        result = subprocess.run([*command, wrong["id"]], capture_output=True, timeout=15, text=True)
        assert result.returncode == 1 and "host key verification failed" in result.stderr.lower(), result
        print("PASS RDP tunnel rejects a different SSH host key")
        diagnostics_only = store.pair(paired | {"mode": "diagnostics"})
        result = subprocess.run([*command, diagnostics_only["id"]], capture_output=True, timeout=5, text=True)
        assert result.returncode == 1 and "requires a paired SSH server with repair access" in result.stderr

        with socket.socket() as target:
            target.bind(("127.0.0.1", 3389))
            target.listen()
            target.settimeout(3)
            tunnel = subprocess.Popen([*command, device["id"]], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                readable, _, _ = select.select([tunnel.stdout], [], [], 15)
                assert readable and b"127.0.0.1:13389" in tunnel.stdout.readline(), "RDP tunnel did not start"
                with socket.create_connection(("127.0.0.1", 13389), timeout=3) as client, target.accept()[0] as rdp:
                    with client.makefile("rb") as stream:
                        payload = b"loopback desktop fixture"
                        rdp.sendall(payload)
                        assert stream.read(len(payload)) == payload
                        store.revoke(device["id"])
                        assert tunnel.wait(timeout=5) == 0
                        assert stream.read(1) == b""
                print("PASS pinned loopback RDP forwarding closes on revocation")
            finally:
                if tunnel.poll() is None:
                    tunnel.terminate()
                tunnel.communicate(timeout=5)
        if os.environ.get("SUPPORT_USB_RDP_TEST") == "1":
            verify_rdp_login(root, command, store, store.pair(paired))
    finally:
        server.terminate()
        server.wait(timeout=5)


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
        verify_desktop_tunnel(root, store, port)


if __name__ == "__main__":
    main()
