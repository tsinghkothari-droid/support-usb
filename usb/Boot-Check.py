"""Show firmware, recovery media and storage from the running Linux system."""

import argparse
import json
from pathlib import Path

from support_usb.process import run_bounded
from support_usb.recovery_report import desktop_report, save_report


EFI_GLOBAL = "8be4df61-93ca-11d2-aa0d-00e098032b8c"
EFI_PARTITION_TYPES = {"c12a7328-f81f-11d2-ba4b-00a0c93ec93b", "0xef"}
FILESYSTEM_TYPES = {
    "bitlocker": "BitLocker encrypted container",
    "crypto_luks": "LUKS encrypted container",
    "ntfs": "NTFS",
    "vfat": "FAT",
    "exfat": "exFAT",
    "ext4": "ext4",
    "btrfs": "Btrfs",
    "xfs": "XFS",
    "iso9660": "ISO 9660",
    "udf": "UDF",
    "linux_raid_member": "Linux RAID member",
    "lvm2_member": "Linux LVM member",
    "swap": "Linux swap",
}
BUS_TYPES = {"usb": "USB", "nvme": "NVMe", "sata": "SATA", "ata": "ATA",
             "sas": "SAS", "scsi": "SCSI", "mmc": "MMC"}


def firmware(efi_path):
    if not efi_path.is_dir():
        return "Legacy BIOS", "Unavailable in BIOS mode"
    try:
        flag = (efi_path / "efivars" / f"SecureBoot-{EFI_GLOBAL}").read_bytes()[4:]
    except OSError:
        flag = b""
    return "UEFI", {b"\x00": "Disabled", b"\x01": "Enabled"}.get(flag, "Unknown")


def check(command):
    try:
        result = run_bounded(command, 5, group=True)
    except OSError:
        return None
    if result["exit_code"] != 0 or result["truncated"] or result["timed_out"]:
        return None
    return result["stdout"].strip()


def inspect_drives():
    output = check(["lsblk", "--json", "--bytes",
                    "--output", "NAME,TYPE,SIZE,TRAN,RO,FSTYPE,PARTTYPE"])
    if output is None:
        return None
    try:
        return json.loads(output)["blockdevices"]
    except (ValueError, KeyError):
        return None


def filesystem_label(node):
    filesystem = (node.get("fstype") or "").lower()
    kind = FILESYSTEM_TYPES.get(filesystem, "Unrecognized filesystem" if filesystem else "No filesystem reported")
    partition_type = (node.get("parttype") or "").lower()
    return f"{kind} · EFI System Partition" if partition_type in EFI_PARTITION_TYPES else kind


def size_label(node):
    size = node.get("size")
    if not isinstance(size, int):
        return "size unavailable"
    if size >= 1024 ** 3:
        return f"{size / 1024 ** 3:.1f} GiB"
    return f"{size / 1024 ** 2:.0f} MiB"


def report(firmware_state, live_medium, devices):
    mode, secure_boot = firmware_state
    lines = ["Support USB boot and storage check", f"Boot mode: {mode}", f"Secure Boot: {secure_boot}",
             f"Live recovery medium: {live_medium}", "", "Storage detected by Linux"]
    if devices is None:
        lines.append("Storage information is unavailable.")
    else:
        drives = [node for node in devices if node["type"] in ("disk", "rom")]
        if not drives:
            lines.append("No disks or optical drives detected.")
        for number, drive in enumerate(drives, 1):
            bus = BUS_TYPES.get(drive.get("tran"), "Unknown bus")
            device_type = "Optical drive" if drive["type"] == "rom" else "Drive"
            access = {True: "read-only", False: "writable"}.get(drive.get("ro"), "write status unavailable")
            if drive.get("size") == 0:
                access = "no media capacity reported"
            lines.append(f"{device_type} {number}: {bus} · {size_label(drive)} · {access}")
            if drive.get("fstype"):
                lines.append(f"  {filesystem_label(drive)}")
            parts = [node for node in drive.get("children", []) if node["type"] == "part"]
            for partition, node in enumerate(parts, 1):
                lines.append(f"  Partition {partition}: {size_label(node)} · {filesystem_label(node)}")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    display = parser.add_mutually_exclusive_group()
    display.add_argument("--save", type=Path, help="Save the report to a new file")
    display.add_argument("--desktop", action="store_true", help="Show the report with an option to save it")
    args = parser.parse_args()
    medium = check(["findmnt", "--noheadings", "--output", "FSTYPE", "--mountpoint", "/run/live/medium"])
    medium_label = FILESYSTEM_TYPES.get(medium, "Mounted" if medium else "Not detected")
    summary = report(firmware(Path("/sys/firmware/efi")), medium_label, inspect_drives())
    try:
        if args.desktop:
            desktop_report(summary, summary, title="Support USB boot and storage check",
                           filename="support-usb-boot.txt", saved_message="The boot and storage report is saved.")
        elif args.save:
            save_report(args.save, summary)
        else:
            print(summary, end="")
    except OSError as error:
        parser.exit(1, f"Could not show or save the report: {error}\n")


if __name__ == "__main__":
    main()
