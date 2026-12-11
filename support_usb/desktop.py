"""Open a local RDP port for the owner of a paired, existing SSH server."""

import os
from pathlib import Path
import signal
import subprocess
from tempfile import TemporaryDirectory
import time

from .transport import pinned_ssh_args


def desktop_allowed(device):
    return device["active"] and device["transport"] == "ssh" and device["mode"] in {"assisted", "delegated"}


def desktop_tunnel(store, device_id, local_port):
    device = store.device(device_id, require_active=True)
    if not desktop_allowed(device):
        raise PermissionError("Remote desktop requires a paired SSH server with repair access.")
    if not 1024 <= local_port <= 65535:
        raise ValueError("Choose a local port from 1024 to 65535.")
    if not store.identity.is_file():
        raise ValueError("The paired controller key is missing.")

    with TemporaryDirectory(prefix="support-usb-rdp-", dir="/tmp") as directory:
        control = Path(directory) / "control"
        args, host = pinned_ssh_args(device, store.identity, Path(directory) / "known_hosts")
        destination = f"127.0.0.1:{local_port}"
        command = [*args, "-S", str(control), "-M", "-T", "-N",
                   "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=10",
                   "-o", "ServerAliveCountMax=2", "-L", f"{destination}:127.0.0.1:3389", host]
        check = [args[0], "-F", os.devnull, "-S", str(control), "-O", "check", host]
        with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL) as tunnel:
            ready = False
            deadline = time.monotonic() + 12
            try:
                while tunnel.poll() is None:
                    if store.device(device_id) != device:
                        break
                    if not ready and control.exists():
                        subprocess.run(check, check=True, capture_output=True, timeout=3)
                        store.record("desktop_tunnel_opened", device_id, {"local_port": local_port})
                        print(f"Open {destination} in your Remote Desktop client. Press Ctrl+C here to close.",
                              flush=True)
                        ready = True
                    if not ready and time.monotonic() >= deadline:
                        raise TimeoutError("The paired SSH tunnel did not start.")
                    time.sleep(0.25)
                else:
                    raise RuntimeError("The paired SSH tunnel closed. Check SSH and the local port.")
            finally:
                if tunnel.poll() is None:
                    tunnel.terminate()
                    try:
                        tunnel.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        tunnel.kill()
                if ready:
                    store.record("desktop_tunnel_closed", device_id)


def desktop_cli(store, device_id, local_port):
    if not device_id:
        for device in store.devices():
            if desktop_allowed(device):
                print(f'{device["id"]}\t{device["label"]}')
        return

    def stop(_signal, _frame):
        raise KeyboardInterrupt

    previous = signal.signal(signal.SIGTERM, stop)
    try:
        desktop_tunnel(store, device_id, local_port)
    except KeyboardInterrupt:
        pass
    finally:
        signal.signal(signal.SIGTERM, previous)
