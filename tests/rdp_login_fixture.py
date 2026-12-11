"""Check a real X session through FreeRDP in the disposable integration container."""

from contextlib import ExitStack, contextmanager
import os
from pathlib import Path
import re
import secrets
import socket
import select
import subprocess
import time


@contextmanager
def child(*command, **kwargs):
    with subprocess.Popen(command, **kwargs) as process:
        try:
            yield process
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()


def verify_rdp_login(root, command, store, device):
    if os.geteuid() != 0 or os.environ.get("SUPPORT_USB_DISPOSABLE_TEST") != "1":
        raise RuntimeError("The RDP fixture requires a disposable root Linux container.")

    user = "support-rdp-fixture"
    password = secrets.token_hex(16)
    subprocess.run(["useradd", "--create-home", "--shell", "/bin/sh", user], check=True)
    subprocess.run(["chpasswd"], input=f"{user}:{password}\n", text=True, check=True)
    home = Path("/home") / user
    session = home / ".xsession"
    session.write_text(
        '#!/bin/sh\n'
        'xterm -title "Support USB RDP" -e sh -c \'touch "$HOME/rdp-session-started"; exec sh\' &\n'
        'exec openbox\n'
    )
    session.chmod(0o755)
    subprocess.run(["chown", user, str(session)], check=True)
    subprocess.run(["usermod", "-aG", "ssl-cert", "xrdp"], check=True)
    config = Path("/etc/xrdp/xrdp.ini")
    contents, replacements = re.subn(r"^port=3389$", "port=tcp://127.0.0.1:3389", config.read_text(), flags=re.M)
    assert replacements == 1, "The default xrdp port configuration changed"
    config.write_text(contents)
    subprocess.run(["sh", "/usr/share/xrdp/socksetup"], check=True)

    client_log = root / "rdp-client.log"
    daemons_log = root / "rdp-daemons.log"
    try:
        with ExitStack() as stack:
            log = stack.enter_context(client_log.open("wb"))
            daemon_output = stack.enter_context(daemons_log.open("wb"))
            sesman = stack.enter_context(child("xrdp-sesman", "--nodaemon",
                                               stdout=daemon_output, stderr=subprocess.STDOUT))
            xrdp = stack.enter_context(child("xrdp", "--nodaemon",
                                             stdout=daemon_output, stderr=subprocess.STDOUT))
            deadline = time.monotonic() + 8
            while sesman.poll() is None and xrdp.poll() is None and time.monotonic() < deadline:
                try:
                    with socket.create_connection(("127.0.0.1", 3389), timeout=0.2):
                        break
                except OSError:
                    time.sleep(0.2)
            else:
                raise RuntimeError("The disposable RDP server did not open its loopback port")

            xvfb = stack.enter_context(child("Xvfb", ":93", "-screen", "0", "1024x768x24", "-nolisten", "tcp"))
            deadline = time.monotonic() + 8
            while not Path("/tmp/.X11-unix/X93").is_socket():
                assert xvfb.poll() is None and time.monotonic() < deadline, "The RDP client display did not start"
                time.sleep(0.2)

            tunnel = stack.enter_context(child(*command, device["id"], stdout=subprocess.PIPE))
            readable, _, _ = select.select([tunnel.stdout], [], [], 15)
            assert readable and b"127.0.0.1:13389" in tunnel.stdout.readline(), "The paired RDP tunnel did not start"
            client = stack.enter_context(child("xfreerdp3", "/args-from:stdin", env={**os.environ, "DISPLAY": ":93"},
                                               stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT))
            # The ephemeral test certificate and password belong to this container only.
            client.stdin.write(f"/v:127.0.0.1:13389\n/u:{user}\n/p:{password}\n/cert:ignore\n/sec:tls\n".encode())
            client.stdin.close()
            deadline = time.monotonic() + 35
            while not (home / "rdp-session-started").exists():
                assert client.poll() is None and time.monotonic() < deadline, "FreeRDP did not start the xterm session"
                time.sleep(0.25)
            assert client.poll() is None
            store.revoke(device["id"])
            assert tunnel.wait(timeout=5) == 0
            client.wait(timeout=8)
            print("PASS FreeRDP logged into xrdp, started a graphical session, and disconnected on revocation")
    except BaseException:
        for path in (client_log, daemons_log, Path("/var/log/xrdp.log"), Path("/var/log/xrdp-sesman.log")):
            if path.is_file():
                print(path.read_text(errors="replace")[-7000:].replace(password, "[test password]"), flush=True)
        raise
