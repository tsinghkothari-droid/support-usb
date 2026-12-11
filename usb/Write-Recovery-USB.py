"""Write a verified recovery ISO to an explicitly selected external USB on macOS or Linux."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import plistlib
import re
import stat
import subprocess
import sys
import time


DISKUTIL = "/usr/sbin/diskutil"
USB_SYSFS = Path("/sys/bus/usb/devices")
CHUNK_SIZE = 4 * 1024 * 1024


def diskutil_plist(*args):
    return plistlib.loads(subprocess.check_output([DISKUTIL, *args], timeout=20))


def startup_disks():
    info = diskutil_plist("info", "-plist", "/")
    whole = {info["ParentWholeDisk"]}
    for store in info.get("APFSPhysicalStores", []):
        physical = diskutil_plist("info", "-plist", store["APFSPhysicalStore"])
        whole.add(physical["ParentWholeDisk"])
    if not all(re.fullmatch(r"disk[0-9]+", disk) for disk in whole):
        raise ValueError("Could not identify the startup disks")
    return whole


def external_usb_disks(rejected=None):
    startup = startup_disks()
    disks = diskutil_plist("list", "-plist", "external", "physical")
    result = {}
    for identifier in disks["WholeDisks"]:
        if identifier in startup or not re.fullmatch(r"disk[0-9]+", identifier):
            continue
        try:
            info = diskutil_plist("info", "-plist", identifier)
        except (OSError, subprocess.SubprocessError):
            if rejected is not None:
                rejected[identifier] = "The disk disappeared or macOS could not read its identity."
            continue
        reason = None
        if info.get("DeviceIdentifier") != identifier or info.get("WholeDisk") is not True or info.get("Internal") is not False:
            reason = "Could not confirm a whole external disk."
        elif info.get("BusProtocol") != "USB":
            reason = "This disk uses a connection other than USB."
        elif info.get("WritableMedia") is not True:
            reason = "macOS reports this disk as read-only."
        elif not info.get("DeviceTreePath") or not info.get("TotalSize"):
            reason = "macOS did not report a usable disk identity and capacity."
        if reason:
            if rejected is not None:
                rejected[identifier] = reason
            continue
        result[identifier] = (info["MediaName"], info["TotalSize"], info["DeviceBlockSize"], info["DeviceTreePath"])
    return result


def block_location(device):
    numbers = device["maj:min"]
    if not re.fullmatch(r"[0-9]+:[0-9]+", numbers):
        raise ValueError("Linux did not report a valid block device number")
    return (Path("/sys/dev/block") / numbers).resolve(strict=True)


def linux_disk_identity(device):
    location = block_location(device)
    if not any(re.fullmatch(r"usb[0-9]+", part) for part in location.parts):
        return None
    sequence = int((location / "diskseq").read_text())
    if sequence < 1:
        return None
    major, minor = (int(number) for number in device["maj:min"].split(":"))
    return os.makedev(major, minor), sequence, location


def block_device_in_use(device):
    if any(device["mountpoints"] or ()) or any((block_location(device) / "holders").iterdir()):
        return True
    return any(child["type"] != "part" or block_device_in_use(child) for child in device.get("children", []))


def linux_usb_disks(rejected=None):
    devices = json.loads(subprocess.check_output([
        "/usr/bin/lsblk", "--json", "--bytes", "--tree",
        "--output", "NAME,PATH,TYPE,TRAN,RO,SIZE,LOG-SEC,MAJ:MIN,MODEL,MOUNTPOINTS",
    ], timeout=20))["blockdevices"]
    result = {}
    for device in devices:
        path = device["path"]
        if device["type"] != "disk" or device["tran"] != "usb" or not isinstance(path, str):
            continue
        if not re.fullmatch(r"/dev/sd[a-z]+", path) or not device["size"]:
            reason = "Linux did not report a supported disk path and capacity."
        elif device["ro"] not in (False, 0):
            reason = "Linux reports this disk as read-only."
        else:
            try:
                identity = linux_disk_identity(device)
                if identity is None:
                    reason = "Could not confirm the USB disk identity."
                elif block_device_in_use(device):
                    reason = "Unmount this disk's volumes and stop other users of the disk."
                else:
                    result[path] = (device.get("model") or "USB disk", device["size"], device["log-sec"], identity)
                    continue
            except (OSError, ValueError):
                reason = "The disk disappeared or its identity could not be read."
        if rejected is not None:
            rejected[path] = reason
    return result


def flush_linux_device(device):
    import fcntl

    # BLKFLSBUF discards cached disk buffers after fsync, before the read-back.
    fcntl.ioctl(device.fileno(), 0x1261)


def expected_checksum(manifest, filename):
    matches = []
    for line in manifest.read_text().splitlines():
        match = re.fullmatch(r"([0-9a-fA-F]{64}) [ *](.+)", line)
        if match and match[2] == filename:
            matches.append(match[1].lower())
    if len(matches) != 1:
        raise ValueError(f"The checksum file must contain one entry for {filename}")
    return matches[0]


def digest_bytes(stream, length):
    digest = sha256()
    while length:
        data = stream.read(min(length, CHUNK_SIZE))
        if not data:
            raise OSError("The device returned fewer bytes than expected")
        digest.update(data)
        length -= len(data)
    return digest.hexdigest()


def write_image(image, device, size, expected, *, disk_size, block_size, flush=None):
    tail_offset = disk_size - block_size
    old_gpt_backup = False
    if size <= tail_offset:
        device.seek(tail_offset)
        tail = device.read(block_size)
        if len(tail) != block_size:
            raise OSError("Could not read the USB's final logical block")
        old_gpt_backup = tail.startswith(b"EFI PART")

    image.seek(0)
    device.seek(0)
    remaining = size
    while remaining:
        data = image.read(min(CHUNK_SIZE, remaining))
        if not data:
            raise OSError("The source image ended before all bytes were written")
        view = memoryview(data)
        while view:
            written = device.write(view)
            if not written:
                raise OSError("The USB drive stopped accepting writes")
            view = view[written:]
        remaining -= len(data)
    if old_gpt_backup:
        device.seek(tail_offset)
        if device.write(bytes(block_size)) != block_size:
            raise OSError("Could not clear the previous backup partition table")
    os.fsync(device.fileno())
    if flush:
        flush(device)
    device.seek(0)
    if digest_bytes(device, size) != expected:
        raise OSError("Read-back verification failed. Rewrite the USB before using it")
    if old_gpt_backup:
        device.seek(tail_offset)
        if device.read(block_size) != bytes(block_size):
            raise OSError("The previous backup partition table could not be cleared")


def image_fits(image_size, size, block_size):
    return block_size > 0 and 0 < image_size <= size and image_size % block_size == 0 and size % block_size == 0


def usb_storage_interface_present():
    if sys.platform == "darwin":
        try:
            raw = subprocess.check_output([
                "/usr/sbin/ioreg", "-a", "-r", "-c", "IOUSBHostInterface", "-l",
            ], timeout=5)
            interfaces = plistlib.loads(raw) if raw else []
        except (OSError, subprocess.SubprocessError, plistlib.InvalidFileException):
            return False
        return isinstance(interfaces, list) and any(
            isinstance(interface, dict) and interface.get("bInterfaceClass") == 8 for interface in interfaces
        )

    for interface in USB_SYSFS.glob("*:*/bInterfaceClass"):
        try:
            if interface.read_text().strip() == "08":
                return True
        except OSError:
            continue
    return False


def list_usb_disks(usb_disks, image_path, wait_seconds=0):
    image_size = image_path.stat().st_size if image_path else None
    deadline = time.monotonic() + wait_seconds
    waiting = False
    while True:
        rejected = {}
        available = {}
        for name, (model, size, block_size, _) in usb_disks(rejected).items():
            if image_size is not None and not image_fits(image_size, size, block_size):
                rejected[name] = "The image does not fit the disk or its block size."
            else:
                available[name] = (model, size)
        remaining = deadline - time.monotonic()
        if available or remaining <= 0:
            break
        if not waiting:
            print(f"Waiting up to {wait_seconds} seconds for a USB disk to become ready.", flush=True)
            waiting = True
        time.sleep(min(1, remaining))
    for name, (model, size) in available.items():
        print(f"{name}  {model}  {size / 1_000_000_000:.2f} GB  Available")
    for name, reason in rejected.items():
        print(f"{name}  {reason}")
    if not available and not rejected:
        if usb_storage_interface_present():
            print("A USB storage interface is visible. No external USB disk is available.")
            print("The interface could be an empty card reader. Reconnect the intended drive to a direct USB port.")
        else:
            print("No external USB disk was detected. Check the connection or try another USB port.")
    return bool(available)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iso", nargs="?", type=Path)
    parser.add_argument("--list", action="store_true", help="Check USB availability without opening a disk for writing")
    parser.add_argument("--wait", type=int, default=0, metavar="SECONDS", help="Wait for a USB disk in list mode")
    parser.add_argument("--checksums", type=Path, help="The verified release SHA256SUMS file")
    args = parser.parse_args()
    if args.wait < 0 or (args.wait and not args.list):
        parser.error("Use --wait with --list and choose a nonnegative number of seconds")
    macos = sys.platform == "darwin"
    if not macos and sys.platform != "linux":
        parser.error("Run this on macOS or Linux from the verified Support USB source bundle")
    if not args.list and (args.iso is None or os.geteuid() != 0):
        parser.error("Supply an ISO and run the writer with sudo")
    usb_disks = external_usb_disks if macos else linux_usb_disks
    try:
        if args.list:
            return 0 if list_usb_disks(usb_disks, args.iso, args.wait) else 1
        manifest = args.checksums or args.iso.with_name("SHA256SUMS")
        expected = expected_checksum(manifest, args.iso.name)
        with args.iso.open("rb") as image:
            source = os.fstat(image.fileno())
            image.seek(16 * 2048)
            if not stat.S_ISREG(source.st_mode) or image.read(7) != b"\x01CD001\x01":
                raise ValueError("Select a recovery ISO file")
            image.seek(0)
            print("Checking the recovery image against SHA256SUMS…", flush=True)
            if digest_bytes(image, source.st_size) != expected:
                raise ValueError("The recovery ISO does not match its checksum")
            disks = usb_disks()
            if not disks:
                raise ValueError("No writable, unused USB disk was detected. Run with --list for details.")
            for name, (model, size, _, _) in disks.items():
                print(f"{name}  {model}  {size / 1_000_000_000:.2f} GB")
            name = input("External USB disk to replace: ").strip()
            if name not in disks:
                raise ValueError("Select a whole disk from the external USB list")
            model, size, block_size, identity = disks[name]
            if not image_fits(source.st_size, size, block_size):
                raise ValueError("The ISO does not fit this USB disk or its block size")
            if input(f"Type ERASE {name} to replace all files on {model}: ") != f"ERASE {name}":
                raise ValueError("USB replacement was cancelled")
            if usb_disks().get(name) != disks[name]:
                raise ValueError("The selected USB changed. Start again and confirm the current disk")
            if macos:
                subprocess.run([DISKUTIL, "unmountDisk", name], check=True, timeout=30)
            raw = Path("/dev") / f"r{name}" if macos else Path(name)
            descriptor = os.open(raw, os.O_RDWR | os.O_EXCL | os.O_NOFOLLOW)
            with os.fdopen(descriptor, "r+b", buffering=0) as device:
                info = os.fstat(device.fileno())
                matches_device = (stat.S_ISCHR(info.st_mode) if macos else
                                  stat.S_ISBLK(info.st_mode) and info.st_rdev == identity[0])
                if not matches_device or usb_disks().get(name) != disks[name]:
                    raise ValueError("The selected USB changed before writing")
                print("Writing and verifying the USB. Keep it connected…", flush=True)
                write_image(image, device, source.st_size, expected, disk_size=size, block_size=block_size,
                            flush=None if macos else flush_linux_device)
            if macos:
                subprocess.run([DISKUTIL, "eject", name], check=True, timeout=30)
    except (EOFError, OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        parser.exit(1, f"USB preparation stopped: {error}\n")
    print("The recovery USB passed read-back verification and was ejected." if macos else
          "The recovery USB passed read-back verification. You can now unplug it.")


if __name__ == "__main__":
    sys.exit(main())
