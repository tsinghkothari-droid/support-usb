"""Open a graphical service over a paired, existing SSH server."""

import os
from pathlib import Path
import signal
import subprocess
from tempfile import TemporaryDirectory
import time

from .transport import pinned_ssh_args


GRAPHICAL_SERVICES = {
    "desktop": (3389, "Open {address} in your Remote Desktop client."),
    "hermes-web": (9120, "Open http://{address} in your browser to sign into Hermes."),
}


def tunnel_allowed(device, service):
    return (device["active"] and device["transport"] == "ssh" and device["mode"] in {"assisted", "delegated"}
            and (service != "hermes-web" or device["platform"] == "linux"))


def open_tunnel(store, device_id, local_port, service):
    device = store.device(device_id, require_active=True)
    if not tunnel_allowed(device, service):
        raise PermissionError("This tunnel requires an eligible paired SSH server with repair access.")
    if not 1024 <= local_port <= 65535:
        raise ValueError("Choose a local port from 1024 to 65535.")
    if not store.identity.is_file():
        raise ValueError("The paired controller key is missing.")

    remote_port, instructions = GRAPHICAL_SERVICES[service]
    event = service.replace("-", "_") + "_tunnel_"
    with TemporaryDirectory(prefix="support-usb-ui-", dir="/tmp") as directory:
        control = Path(directory) / "control"
        args, host = pinned_ssh_args(device, store.identity, Path(directory) / "known_hosts")
        destination = f"127.0.0.1:{local_port}"
        command = [*args, "-S", str(control), "-M", "-T", "-N",
                   "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=10",
                   "-o", "ServerAliveCountMax=2", "-L", f"{destination}:127.0.0.1:{remote_port}", host]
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
                        store.record(event + "opened", device_id, {"local_port": local_port})
                        print(instructions.format(address=destination) + " Press Ctrl+C here to close.", flush=True)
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
                    store.record(event + "closed", device_id)


def tunnel_cli(store, device_id, local_port, service):
    if not device_id:
        for device in store.devices():
            if tunnel_allowed(device, service):
                print(f'{device["id"]}\t{device["label"]}')
        return

    def stop(_signal, _frame):
        raise KeyboardInterrupt

    previous = signal.signal(signal.SIGTERM, stop)
    try:
        open_tunnel(store, device_id, local_port, service)
    except KeyboardInterrupt:
        pass
    finally:
        signal.signal(signal.SIGTERM, previous)
