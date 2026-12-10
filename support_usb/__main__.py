import argparse
import json
import os
from pathlib import Path
import shutil
import webbrowser

from .state import Store


def main():
    parser = argparse.ArgumentParser(description="Support USB owner console and media kit")
    parser.add_argument("--state", default=os.environ.get("SUPPORT_USB_STATE", str(Path.home()/".local/share/support-usb")))
    commands = parser.add_subparsers(dest="action", required=True)
    serve = commands.add_parser("serve")
    serve.add_argument("--port", type=int, default=8731)
    serve.add_argument("--open", action="store_true")
    commands.add_parser("token", help="Show the private owner-console token locally")
    commands.add_parser("public-key", help="Show the public controller key")
    export = commands.add_parser("export-usb", help="Create a support folder; never formats a drive")
    export.add_argument("destination")
    args = parser.parse_args()
    store = Store(args.state)
    if args.action == "token":
        print(store.token)
    elif args.action == "public-key":
        print(store.ensure_identity())
    elif args.action == "export-usb":
        destination = Path(args.destination).expanduser()
        if destination.exists():
            parser.error("Destination already exists. Choose a new empty folder.")
        source = Path(__file__).resolve().parents[1]/"usb"
        shutil.copytree(source, destination)
        package = destination / "support_usb"
        package.mkdir()
        for name in ("__init__.py", "transport.py", "process.py", "guard.py", "diagnostics.py"):
            shutil.copy2(Path(__file__).with_name(name), package / name)
        (destination/"controller.pub").write_text(store.ensure_identity()+"\n")
        from .catalog import CATALOG
        (destination/"distributions.json").write_text(json.dumps(CATALOG,indent=2)+"\n")
        print(f"Support files exported to {destination}. No disk was formatted.")
    else:
        import uvicorn
        from .api import create_app
        store.ensure_identity()
        print(f"Owner console: http://127.0.0.1:{args.port}")
        print(f"Private login token: {store.token_file} (or run the token command)")
        if args.open:
            webbrowser.open(f"http://127.0.0.1:{args.port}/#token={store.token}")
        uvicorn.run(create_app(store), host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()
