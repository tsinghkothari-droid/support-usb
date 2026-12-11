from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch


CHECK = runpy.run_path(str(Path(__file__).resolve().parents[1] / "usb" / "Boot-Check.py"))


class BootReportTests(unittest.TestCase):
    def test_firmware_distinguishes_disabled_from_unreadable(self):
        with tempfile.TemporaryDirectory() as folder:
            efi = Path(folder) / "efi"
            self.assertEqual(CHECK["firmware"](efi)[0], "Legacy BIOS")
            variables = efi / "efivars"
            variables.mkdir(parents=True)
            variable = variables / f"SecureBoot-{CHECK['EFI_GLOBAL']}"
            self.assertEqual(CHECK["firmware"](efi), ("UEFI", "Unknown"))
            for byte, state in ((b"\x00", "Disabled"), (b"\x01", "Enabled"), (b"\x02", "Unknown")):
                variable.write_bytes(bytes(4) + byte)
                self.assertEqual(CHECK["firmware"](efi), ("UEFI", state))

    def test_report_keeps_partition_types_without_exposing_disk_identifiers(self):
        partition = {
            "type": "part", "size": 1024 ** 3, "fstype": "vfat",
            "parttype": "c12a7328-f81f-11d2-ba4b-00a0c93ec93b", "name": "/dev/private-path",
        }
        windows = partition | {"parttype": None, "fstype": "BitLocker"}
        disk = {
            "type": "disk", "size": 128 * 1024 ** 3, "tran": "nvme", "ro": False, "serial": "PRIVATE_SERIAL",
            "children": [partition, windows],
        }
        empty = {"type": "disk", "size": 0, "tran": "usb", "ro": False}
        report = CHECK["report"](("UEFI", "Enabled"), "ISO 9660", [empty, disk, {"type": "loop"}])
        self.assertIn("Drive 1: USB · 0 MiB · no media capacity reported", report)
        self.assertIn("Drive 2: NVMe · 128.0 GiB · writable", report)
        self.assertIn("FAT · EFI System Partition", report)
        self.assertIn("BitLocker encrypted container", report)
        self.assertNotIn("/dev/", report)
        self.assertNotIn("PRIVATE_SERIAL", report)

    def test_storage_check_reports_unavailable_when_tool_times_out(self):
        response = {"exit_code": 124, "truncated": False, "timed_out": True, "stdout": ""}
        with patch.dict(CHECK["inspect_drives"].__globals__, {"run_bounded": lambda *args, **kwargs: response}):
            self.assertIsNone(CHECK["inspect_drives"]())
        self.assertIn("Storage information is unavailable", CHECK["report"](("UEFI", "Unknown"), "Not detected", None))
