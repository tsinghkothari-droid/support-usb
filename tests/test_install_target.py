from pathlib import Path
import runpy
import unittest


script = runpy.run_path(Path(__file__).resolve().parents[1] / "usb" / "Install-Target.py")
capture = script["capture"]
verify = script["verify"]
MACHINE = "12345678-1234-1234-1234-123456789abc"


class InstallTargetTests(unittest.TestCase):
    def setUp(self):
        self.part = {"type": "part", "partuuid": "1234abcd-01", "mountpoints": [None]}
        self.disk = {
            "path": "/dev/sda", "type": "disk", "ro": False, "rm": False, "tran": "sata",
            "serial": "serial-a", "wwn": "0x1234", "size": 512000000000, "ptuuid": "1234abcd",
            "mountpoints": [None], "children": [self.part],
        }
        self.record = capture([self.disk], self.disk["path"], MACHINE)

    def test_device_path_can_change_but_disk_identity_cannot(self):
        moved = self.disk | {"path": "/dev/sdb"}
        different = self.disk | {"serial": "serial-b"}
        self.assertEqual(verify([different, moved], self.record, MACHINE), "/dev/sdb")
        for changed in (different, moved | {"ptuuid": None}, moved | {"children": []}):
            with self.assertRaises(ValueError):
                verify([changed], self.record, MACHINE)

    def test_rejects_ambiguous_disks_and_changed_machine(self):
        with self.assertRaises(ValueError):
            verify([self.disk, self.disk | {"path": "/dev/sdb"}], self.record, MACHINE)
        with self.assertRaises(ValueError):
            verify([self.disk], self.record, "12345678-1234-1234-1234-123456789abd")

    def test_rejects_unavailable_target(self):
        for changed in (
            self.disk | {"ro": True},
            self.disk | {"tran": "usb"},
            self.disk | {"mountpoints": None},
            self.disk | {"children": [self.part | {"mountpoints": ["[SWAP]"]}]},
            self.disk | {"children": [self.part | {"children": [{"type": "crypt"}]}]},
        ):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                verify([changed], self.record, MACHINE)

    def test_empty_mount_lists_match_an_unmounted_disk_with_a_hardware_identifier(self):
        blank = self.disk | {"mountpoints": [], "ptuuid": None, "children": []}
        record = capture([blank], "/dev/sda", MACHINE)
        self.assertEqual(record["disk"]["wwn"], "0x1234")
        self.assertEqual(verify([blank], record, MACHINE), "/dev/sda")

    def test_windows_record_matches_guid_serial_and_capacity(self):
        windows_disk = self.disk | {
            "ptuuid": "7d940828-c5e1-4bd8-8676-b5f52487523d",
            "children": [self.part | {"partuuid": "68d20702-0fa1-4284-be6e-b53c3690ec88"}],
        }
        record = capture([windows_disk], windows_disk["path"], MACHINE) | {"source": "windows"}
        record["disk"].pop("wwn")
        self.assertEqual(verify([windows_disk], record, MACHINE), "/dev/sda")
        with self.assertRaises(ValueError):
            verify([windows_disk | {"serial": "replacement-disk"}], record, MACHINE)
