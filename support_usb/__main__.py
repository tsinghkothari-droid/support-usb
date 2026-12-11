import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import threading
import webbrowser

from .state import Store
from .desktop import tunnel_cli
from .transport import host_address


def open_when_ready(server, url, stopped):
    """Never hand a login fragment to a browser before our server owns the port."""
    while not stopped.wait(0.05):
        if server.started:
            if not server.should_exit:
                webbrowser.open(url)
            return


def main():
    parser = argparse.ArgumentParser(description="Support USB owner console and media kit")
    parser.add_argument("--state", default=os.environ.get("SUPPORT_USB_STATE", str(Path.home()/".local/share/support-usb")))
    commands = parser.add_subparsers(dest="action", required=True)
    serve = commands.add_parser("serve")
    serve.add_argument("--port", type=int, default=8731)
    serve.add_argument("--open", action="store_true")
    commands.add_parser("token", help="Show the private owner-console token locally")
    commands.add_parser("public-key", help="Show the public controller key")
    desktop = commands.add_parser("desktop", help="List or open a paired computer's RDP tunnel")
    desktop.add_argument("device_id", nargs="?")
    desktop.add_argument("--local-port", type=int, default=13389)
    hermes_web = commands.add_parser("hermes-web", help="List or open a paired Ubuntu computer's Hermes web app")
    hermes_web.add_argument("device_id", nargs="?")
    hermes_web.add_argument("--local-port", type=int, default=19120)
    export = commands.add_parser("export-usb", help="Create a support folder; never formats a drive")
    export.add_argument("destination")
    export.add_argument("--controller-ip", type=host_address, help="Prefill this IPv4 or IPv6 address on the target")
    args = parser.parse_args()
    if args.action == "serve" and not 1 <= args.port <= 65535:
        parser.error("Choose a port from 1 to 65535.")
    store = Store(args.state)
    if args.action == "token":
        print(store.token)
    elif args.action == "public-key":
        print(store.ensure_identity())
    elif args.action in {"desktop", "hermes-web"}:
        try:
            tunnel_cli(store, args.device_id, args.local_port, args.action)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            parser.exit(1, f"Support tunnel stopped: {error}\n")
    elif args.action == "export-usb":
        destination = Path(args.destination).expanduser()
        if destination.exists():
            parser.error("Destination already exists. Choose a new empty folder.")
        source = Path(__file__).resolve().parents[1]/"usb"
        shutil.copytree(source, destination)
        shutil.copytree(source.parent / "provision" / "hermes", destination / "hermes")
        package = destination / "support_usb"
        package.mkdir()
        for name in ("__init__.py", "transport.py", "process.py", "guard.py", "diagnostics.py", "recovery_report.py"):
            shutil.copy2(Path(__file__).with_name(name), package / name)
        (destination/"controller.pub").write_text(store.ensure_identity()+"\n")
        if args.controller_ip:
            (destination/"controller.ip").write_text(args.controller_ip + "\n")
        from .catalog import CATALOG
        (destination/"distributions.json").write_text(json.dumps(CATALOG,indent=2)+"\n")
        print(f"Support files exported to {destination}. No disk was formatted.")
    else:
        import uvicorn
        from .api import create_app
        store.ensure_identity()
        print(f"Owner console: http://127.0.0.1:{args.port}")
        print(f"Private login token: {store.token_file} (or run the token command)")
        server = uvicorn.Server(uvicorn.Config(create_app(store), host="127.0.0.1", port=args.port,
                                               access_log=False))
        stopped = threading.Event()
        if args.open:
            threading.Thread(target=open_when_ready, args=(server,
                f"http://127.0.0.1:{args.port}/#token={store.token}", stopped), daemon=True).start()
        try:
            server.run()
        finally:
            stopped.set()


if __name__ == "__main__":
    main()
