"""Record or verify an owner-selected disk from the Linux live environment."""

import argparse
import json
from pathlib import Path
import re
import subprocess
from uuid import UUID


def identifier(value):
    try:
        parsed = UUID(value)
    except (ValueError, TypeError, AttributeError):
        raise ValueError("A valid machine or partition UUID is required") from None
    if parsed.int in (0, (1 << 128) - 1):
        raise ValueError("The machine or partition UUID is a placeholder")
    return str(parsed)


def available(device):
    mountpoints = device.get("mountpoints")
    if not isinstance(mountpoints, list) or any(point is not None for point in mountpoints):
        return False
    return all(
        child.get("type") == "part" and available(child)
        for child in device.get("children", [])
    )


def partition_identifier(value):
    if isinstance(value, str) and re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{2}", value):
        return value.lower()
    return identifier(value)


def capture(disks, path, machine):
    matches = [disk for disk in disks if disk["path"] == path]
    if len(matches) != 1:
        raise ValueError("Select one whole disk from the current inventory")
    disk = matches[0]
    if (disk["type"] != "disk" or disk["ro"] is not False or disk["rm"] is not False
            or disk["tran"] not in {"ata", "sata", "nvme", "sas", "mmc", "virtio"}):
        raise ValueError("Select a writable internal disk")
    if not available(disk):
        raise ValueError("The disk has mounted filesystems, swap or active device mappings")
    serial = (disk.get("serial") or "").strip()
    wwn = (disk.get("wwn") or "").strip().lower()
    if not serial and not wwn:
        raise ValueError("The disk must expose a hardware serial number or WWN")
    if type(disk["size"]) is not int or disk["size"] <= 0:
        raise ValueError("The disk size is unavailable")
    return {
        "version": 1,
        "machine": identifier(machine),
        "disk": {
            "serial": serial,
            "wwn": wwn,
            "size": disk["size"],
            "partition_table": (disk.get("ptuuid") or "").lower(),
            "partitions": sorted(partition_identifier(child.get("partuuid"))
                                 for child in disk.get("children", [])),
        },
    }


def verify(disks, manifest, machine):
    if not isinstance(manifest, dict) or manifest.get("version") != 1:
        raise ValueError("Unsupported disk record")
    if manifest.get("machine") != identifier(machine):
        raise ValueError("The disk record belongs to a different computer")
    windows = manifest.get("source") == "windows"
    if windows:
        recorded = manifest["disk"]
        if not recorded["serial"] or not recorded["partitions"]:
            raise ValueError("Windows records require a disk serial and at least one GPT partition")
        identifier(recorded["partition_table"])
        for part in recorded["partitions"]:
            identifier(part)
    matches = []
    for disk in disks:
        try:
            current = capture(disks, disk["path"], machine)
        except ValueError:
            continue
        if windows:
            # The Windows disk API may present WWN identifiers differently.
            current["source"] = "windows"
            current["disk"].pop("wwn")
        if current == manifest:
            matches.append(disk["path"])
    if len(matches) != 1:
        raise ValueError("Could not verify exactly one eligible disk against the record")
    return matches[0]


def inventory():
    fields = "PATH,TYPE,SIZE,SERIAL,WWN,TRAN,RM,RO,PTUUID,PARTUUID,MOUNTPOINTS"
    output = subprocess.check_output(
        ["lsblk", "--json", "--tree", "--bytes", "--output", fields], timeout=15,
    )
    return json.loads(output)["blockdevices"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("list", help="Show the current Linux disk inventory")
    actions.add_parser("capture", help="Print a disk identity record").add_argument("disk")
    actions.add_parser("verify", help="Print the matching device path").add_argument("record", type=Path)
    args = parser.parse_args()
    try:
        disks = inventory()
        if args.action == "list":
            print(json.dumps(disks, indent=2))
            return
        machine = Path("/sys/class/dmi/id/product_uuid").read_text().strip()
        if args.action == "capture":
            print(json.dumps(capture(disks, args.disk, machine), indent=2))
        else:
            record = json.loads(args.record.read_text())
            print(verify(disks, record, machine))
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"Disk check stopped: {error}\n")


if __name__ == "__main__":
    main()
