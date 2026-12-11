from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch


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
                    rejected = {}
                    self.assertEqual(set(scan(rejected)), {"/dev/sdg"})
                    self.assertNotIn("/dev/sda", rejected)
                    self.assertIn("read-only", rejected["/dev/sdb"])
                    self.assertIn("Unmount", rejected["/dev/sde"])
                    (path / "holders" / "active").touch()
                    self.assertEqual(scan(), {})

    def test_missing_disk_sequence_excludes_the_device(self):
        scan = writer["linux_usb_disks"]
        with patch.object(subprocess, "check_output", return_value=json.dumps({"blockdevices": [disk("/dev/sdb")]})):
            with patch.dict(scan.__globals__, {"block_location": lambda _: Path("/sys/devices/usb12345/fixture")}):
                self.assertEqual(scan(), {})


    def test_list_mode_needs_no_privilege_and_checks_the_optional_image_size(self):
        command = writer["main"]

        def scan(_):
            return {"/dev/sdb": ("Fixture", 1024, 512, "identity")}

        with TemporaryDirectory() as directory:
            image = Path(directory) / "fixture.iso"
            image.write_bytes(bytes(1536))
            with patch.object(sys, "platform", "linux"):
                with patch.object(sys, "argv", ["writer", "--list", str(image)]):
                    with patch.dict(command.__globals__, linux_usb_disks=scan):
                        with patch("os.geteuid", side_effect=AssertionError("preflight asked for root")):
                            with patch("os.open", side_effect=AssertionError("preflight opened a raw device")):
                                with redirect_stdout(io.StringIO()) as output:
                                    self.assertEqual(command(), 1)
                                self.assertIn("image does not fit", output.getvalue())


    def test_preflight_waits_for_a_slow_usb_without_opening_it(self):
        scan = writer["list_usb_disks"]
        available = {"/dev/sdb": ("USB fixture", 1024, 512, "identity")}
        timer = Mock()
        timer.monotonic.side_effect = [0, 0, 1]
        discover = Mock(side_effect=[{}, available])
        with patch.dict(scan.__globals__, time=timer), redirect_stdout(io.StringIO()) as output:
            self.assertTrue(scan(discover, None, wait_seconds=3))
        self.assertEqual(discover.call_count, 2)
        timer.sleep.assert_called_once_with(1)
        self.assertIn("USB fixture", output.getvalue())
        self.assertNotIn("No external USB disk", output.getvalue())

    def test_preflight_reports_storage_interface_without_a_disk(self):
        scan = writer["list_usb_disks"]
        with TemporaryDirectory() as directory:
            sysfs = Path(directory)
            interface = sysfs / "1-2:1.0"
            interface.mkdir()
            (interface / "bInterfaceClass").write_text("08\n")
            with patch.object(sys, "platform", "linux"), patch.dict(scan.__globals__, USB_SYSFS=sysfs):
                with redirect_stdout(io.StringIO()) as output:
                    self.assertFalse(scan(lambda rejected: {}, None))
            self.assertIn("A USB storage interface is visible", output.getvalue())
