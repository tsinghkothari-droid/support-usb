import json
from pathlib import Path
import runpy
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


writer = runpy.run_path(Path(__file__).resolve().parents[1] / "usb/Write-Recovery-USB.py")


def disk(path, **overrides):
    return {
        "path": path, "type": "disk", "tran": "usb", "ro": False, "size": 8_000_000_000,
        "log-sec": 512, "model": "USB disk", "maj:min": "8:0", "mountpoints": [None],
    } | overrides


class LinuxUsbWriterTests(unittest.TestCase):
    def test_lists_only_unused_writable_whole_usb_disks(self):
        disks = [
            disk("/dev/sda", tran="sata"),
            disk("/dev/nvme0n1", tran="nvme"),
            disk("/dev/sdb", ro=True),
            disk("/dev/sdc1", type="part"),
            disk("/dev/sdd", mountpoints=["/"]),
            disk("/dev/sde", children=[disk("/dev/sde1", type="part", mountpoints=["/run/live/medium"])]),
            disk("/dev/sdf", children=[disk("/dev/mapper/data", type="crypt")]),
            disk("/dev/sdg", children=[disk("/dev/sdg1", type="part", **{"maj:min": "8:97"})]),
        ]
        scan = writer["linux_usb_disks"]
        with TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "holders").mkdir()
            for name in ("8:0", "8:97"):
                location = path / name
                location.symlink_to(path)
            with patch.object(subprocess, "check_output", return_value=json.dumps({"blockdevices": disks})):
                with patch.dict(scan.__globals__, {
                    "linux_disk_identity": lambda _: (1, 2, path),
                    "block_location": lambda device: path / device["maj:min"],
                }):
                    self.assertEqual(set(scan()), {"/dev/sdg"})
                    (path / "holders" / "active").touch()
                    self.assertEqual(scan(), {})

    def test_missing_disk_sequence_excludes_the_device(self):
        scan = writer["linux_usb_disks"]
        with patch.object(subprocess, "check_output", return_value=json.dumps({"blockdevices": [disk("/dev/sdb")]})):
            with patch.dict(scan.__globals__, {"block_location": lambda _: Path("/sys/devices/usb12345/fixture")}):
                self.assertEqual(scan(), {})
