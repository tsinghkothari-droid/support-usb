"""Open a graphical service over a paired, existing SSH server."""

from http.client import HTTPConnection, HTTPException
import os
from pathlib import Path
import signal
import socket
import subprocess
from tempfile import TemporaryDirectory
from threading import Event, Lock, Thread
import time

from .transport import pinned_ssh_args


GRAPHICAL_SERVICES = {
    "desktop": (3389, "Open {address} in your Remote Desktop client."),
    "hermes-web": (9120, "Open http://{address} in your browser to sign into Hermes."),
}


def tunnel_allowed(device, service):
    return (device["active"] and device["transport"] == "ssh" and device["mode"] in {"assisted", "delegated"}
            and (service != "hermes-web" or device["platform"] == "linux"))


def check_tunnel_access(store, device_id, service):
    device = store.device(device_id, require_active=True)
    if not tunnel_allowed(device, service):
        raise PermissionError("This tunnel requires an eligible paired SSH server with repair access.")
    if not store.identity.is_file():
        raise ValueError("The paired controller key is missing.")
    return device


def open_tunnel(store, device_id, local_port, service, *, on_ready=None, stop=None, expected_device=None):
    device = check_tunnel_access(store, device_id, service)
    if expected_device is not None and expected_device != device:
        raise PermissionError("The paired connection changed. Open Hermes again.")
    if not 1024 <= local_port <= 65535:
        raise ValueError("Choose a local port from 1024 to 65535.")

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
                    if (stop and stop.is_set()) or store.device(device_id) != device:
                        break
                    if not ready and control.exists():
                        subprocess.run(check, check=True, capture_output=True, timeout=3)
                        store.record(event + "opened", device_id, {"local_port": local_port})
                        ready = True
                        if on_ready is None:
                            print(instructions.format(address=destination) + " Press Ctrl+C here to close.", flush=True)
                        else:
                            on_ready()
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
                        tunnel.wait()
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


class HermesTunnel:
    def __init__(self, store, device):
        self.stop = Event()
        self.started = Event()
        self.error = None
        # Give each new session its own browser origin. OpenSSH must bind
        # successfully before the owner console receives the address.
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            self.port = listener.getsockname()[1]
        self.worker = Thread(target=self.run, args=(store, device), daemon=True)
        self.worker.start()

    @property
    def address(self):
        return f"http://127.0.0.1:{self.port}"

    def confirm_gateway(self):
        connection = HTTPConnection("127.0.0.1", self.port, timeout=3)
        try:
            connection.request("HEAD", "/")
            connection.getresponse().close()
        finally:
            connection.close()
        self.started.set()

    def run(self, store, device):
        try:
            open_tunnel(store, device["id"], self.port, "hermes-web",
                        on_ready=self.confirm_gateway, stop=self.stop, expected_device=device)
        except (OSError, RuntimeError, ValueError, HTTPException, subprocess.SubprocessError):
            self.error = "Could not open Hermes. Check SSH forwarding and the selected computer."
        finally:
            self.stop.set()
            self.started.set()

    def wait_for_url(self):
        if not self.started.wait(20):
            self.stop.set()
            raise ValueError("Starting Hermes timed out. Check the selected computer.")
        if self.stop.is_set():
            raise ValueError(self.error or "The Hermes tunnel closed.")
        return self.address


class HermesTunnels:
    def __init__(self, store):
        self.store = store
        self.lock = Lock()
        self.tunnels = {}

    def open(self, device_id):
        device = check_tunnel_access(self.store, device_id, "hermes-web")
        with self.lock:
            self.tunnels = {key: tunnel for key, tunnel in self.tunnels.items() if tunnel.worker.is_alive()}
            tunnel = self.tunnels.get(device_id)
            if tunnel is None:
                tunnel = self.tunnels[device_id] = HermesTunnel(self.store, device)
        return tunnel.wait_for_url()

    def addresses(self):
        with self.lock:
            return {key: tunnel.address for key, tunnel in self.tunnels.items()
                    if tunnel.started.is_set() and not tunnel.stop.is_set()}

    def close(self, device_id=None):
        with self.lock:
            if device_id is None:
                selected = list(self.tunnels.values())
            else:
                selected = [self.tunnels[device_id]] if device_id in self.tunnels else []
            for tunnel in selected:
                tunnel.stop.set()
        for tunnel in selected:
            tunnel.worker.join()
