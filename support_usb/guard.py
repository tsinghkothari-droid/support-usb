"""Forced-command endpoint for temporary Linux support sessions. Standard library only."""
import base64
import json
import os
from pathlib import Path
import sys
import time

from .diagnostics import diagnostic
from .process import run_bounded


def resolve_command(original, policy, now=None):
    now = time.time() if now is None else now
    remaining = int(policy["expires"] - now)
    if remaining < 1:
        raise PermissionError("Support session expired")
    if not original.startswith("support-usb:") or len(original) > 50000:
        raise PermissionError("Only Support USB packets are accepted")
    packet = json.loads(base64.b64decode(original.split(":", 1)[1], validate=True))
    if not isinstance(packet, dict):
        raise ValueError("Packet must be an object")
    if packet.get("operation") == "diagnostic":
        command = diagnostic("linux", packet.get("name"))
    elif packet.get("operation") == "exec" and policy["mode"] == "assisted":
        command = packet.get("command")
        if not isinstance(command, str) or not command.strip() or len(command) > 8192 or "\0" in command:
            raise ValueError("Invalid command")
    else:
        raise PermissionError("Operation is not allowed in this session")
    timeout = min(max(1, int(packet.get("timeout", 45))), 120, remaining)
    return command, timeout


def main():
    try:
        policy = json.loads(Path(sys.argv[1]).read_text())
        command, timeout = resolve_command(os.environ.get("SSH_ORIGINAL_COMMAND", ""), policy)
        result = run_bounded(["/bin/sh", "-lc", command], timeout, group=True)
        sys.stdout.write(result["stdout"])
        sys.stderr.write(result["stderr"])
        if result["truncated"]:
            sys.stderr.write("\n[Support USB: target output truncated at 64 KiB per stream]\n")
        if result["timed_out"]:
            sys.stderr.write("\n[Support USB: command timed out]\n")
        return result["exit_code"] if result["exit_code"] >= 0 else 1
    except (ValueError, PermissionError, OSError, KeyError, TypeError) as error:
        print(f"Support USB refused this request: {error}", file=sys.stderr)
        return 126


if __name__ == "__main__":
    sys.exit(main())
