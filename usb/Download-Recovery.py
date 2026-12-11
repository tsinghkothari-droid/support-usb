#!/usr/bin/env python3
"""Download and verify a Support USB release. Interrupted ISO downloads can resume."""

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from tempfile import TemporaryDirectory
import time


REPO = "tsinghkothari-droid/support-usb"
WORKFLOW = f"{REPO}/.github/workflows/live-image.yml"
ASSETS = ("support-usb-source.zip", "support-usb-amd64.iso")
CURL = ("curl", "-q", "--fail", "--location", "--silent", "--show-error",
        "--proto", "=https", "--proto-redir", "=https", "--connect-timeout", "20")
RETRYABLE = {5, 6, 7, 18, 28, 35, 52, 55, 56, 92}


def size_on_disk(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"Expected a regular file at {path}.")
    return info.st_size


@contextmanager
def download_lock(directory):
    lock = directory / ".support-usb-download.lock"
    size_on_disk(lock)
    with lock.open("a+b") as handle:
        try:
            if os.name == "nt":
                import msvcrt
                if handle.tell() == 0:
                    handle.write(b"\0")
                    handle.flush()
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise ValueError("Could not lock this download folder. Check for another active download.") from error
        yield


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def verified_release(tag, manifest):
    details = json.loads(subprocess.check_output(
        ["gh", "release", "view", tag, "--repo", f"github.com/{REPO}",
         "--json", "tagName,targetCommitish,assets"], text=True, timeout=90))
    commit = details["targetCommitish"]
    if details["tagName"] != tag or not re.fullmatch(r"[a-f0-9]{40}", commit):
        raise ValueError("The release does not identify an exact source commit.")
    base = f"https://github.com/{REPO}/releases/download/{tag}"
    subprocess.run([*CURL, "--max-time", "90", "--max-filesize", "1048576",
                    "--output", str(manifest), f"{base}/SHA256SUMS"], check=True)
    subprocess.run(["gh", "attestation", "verify", str(manifest), "--repo", REPO, "--hostname", "github.com",
                    "--signer-workflow", WORKFLOW, "--source-ref", "refs/heads/main",
                    "--source-digest", commit], check=True, timeout=90)
    return base, {asset["name"]: asset["size"] for asset in details["assets"]}


def asset_checksums(manifest):
    checksums = {}
    for line in manifest.read_text(encoding="ascii").splitlines():
        match = re.fullmatch(r"([a-f0-9]{64}) [ *](.+)", line)
        if match and match[2] in ASSETS:
            if match[2] in checksums:
                raise ValueError(f"Duplicate checksum for {match[2]}.")
            checksums[match[2]] = match[1]
    if set(checksums) != set(ASSETS):
        raise ValueError("The verified manifest is missing a recovery asset checksum.")
    return checksums


def fetch_asset(url, destination, expected_size, checksum):
    existing = size_on_disk(destination)
    if existing is not None:
        if existing != expected_size or digest(destination) != checksum:
            raise ValueError(f"{destination.name} already exists and does not match this release. Choose another folder.")
        return

    partial = destination.with_name(f".{destination.name}.{checksum}.part")
    for attempt in range(4):
        offset = size_on_disk(partial) or 0
        if offset >= expected_size:
            break
        print(f"{destination.name}: {offset:,} of {expected_size:,} bytes", flush=True)
        options = ["--continue-at", "-"] if offset else []
        result = subprocess.run([*CURL, "--max-time", "900", "--speed-limit", "1024", "--speed-time", "45",
                                 "--max-filesize", str(expected_size), *options, "--output", str(partial), url],
                                check=False)
        received = size_on_disk(partial) or 0
        if received >= expected_size:
            break
        if result.returncode == 0 and received == offset:
            raise ValueError(f"{destination.name} returned no new data. The partial download is saved.")
        if result.returncode and result.returncode not in RETRYABLE:
            raise ValueError(f"{destination.name} transfer stopped (curl exit {result.returncode}). The partial download is saved.")
        if attempt < 3:
            time.sleep(2)

    actual = size_on_disk(partial)
    if actual is None or actual < expected_size:
        raise ValueError(f"{destination.name} is incomplete. Run the same command to resume.")
    if actual != expected_size or digest(partial) != checksum:
        partial.unlink()
        raise ValueError(f"{destination.name} failed verification. The invalid download was removed.")
    if size_on_disk(destination) is not None:
        raise ValueError(f"{destination.name} appeared during the transfer. The verified partial download is saved.")
    partial.replace(destination)


def download(tag, directory):
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+-alpha\.[0-9]+", tag):
        raise ValueError("Enter an exact Support USB preview tag, such as v0.1.0-alpha.36.")
    directory.mkdir(parents=True, exist_ok=True)
    manifest_path = directory / "SHA256SUMS"
    with download_lock(directory), TemporaryDirectory(dir=directory, prefix=".support-usb-manifest-") as temporary:
        manifest = Path(temporary) / "SHA256SUMS"
        base, asset_sizes = verified_release(tag, manifest)
        checksums = asset_checksums(manifest)
        if any(type(asset_sizes.get(name)) is not int or asset_sizes[name] <= 0 for name in ASSETS):
            raise ValueError("A recovery asset is missing from the release.")
        if size_on_disk(manifest_path) is None:
            manifest.replace(manifest_path)
        elif manifest_path.read_bytes() != manifest.read_bytes():
            raise ValueError("This folder contains a checksum file from another download. Choose another folder.")
        for name in ASSETS:
            fetch_asset(f"{base}/{name}", directory / name, asset_sizes[name], checksums[name])
            print(f"Verified {name}.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag", help="Exact release tag")
    parser.add_argument("directory", type=Path, help="Folder for the verified downloads")
    args = parser.parse_args()
    try:
        download(args.tag, args.directory.expanduser().resolve())
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Download stopped: {error}\n")
    except KeyboardInterrupt:
        parser.exit(130, "Download paused. Run the same command to resume.\n")


if __name__ == "__main__":
    main()
