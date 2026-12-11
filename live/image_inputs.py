"""Record and verify the source files copied into a reusable live image."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    names = subprocess.check_output(["git", "ls-files", "usb", "provision/hermes"], text=True).splitlines()
    names += ["live/build.sh", "live/live-media-retry.hook.chroot"] + ["support_usb/" + name for name in
                                 ("__init__.py", "transport.py", "process.py", "diagnostics.py", "guard.py", "recovery_report.py")]
    inputs = {name: hashlib.sha256(Path(name).read_bytes()).hexdigest() for name in names}
    if args.check:
        previous = json.loads(args.manifest.read_text())
        if inputs != previous["inputs"]:
            raise SystemExit("Live-image source changed. Rebuild without reuse_run_id.")
        print("Reused image inputs match this checkout; original image commit: " + previous["source_commit"])
    else:
        args.manifest.write_text(json.dumps({"source_commit": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True).strip(), "inputs": inputs}, indent=2)+"\n")


if __name__ == "__main__":
    main()
