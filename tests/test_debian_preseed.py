from pathlib import Path
import runpy
import subprocess
import unittest


recipe = runpy.run_path(Path(__file__).resolve().parents[1] / "usb/Debian-Preseed.py")
MACHINE = "fd025d6d-e616-45a2-88ae-3fd05337c2ce"


class DebianPreseedTests(unittest.TestCase):
    def test_guard_shell_accepts_quoted_values_and_mbr_record(self):
        disk = {"serial": "Quoted ' literal `value`", "wwn": "", "size": 2097152,
                "partition_table": "abcdef01", "partitions": ["abcdef01-01"]}
        text = recipe["guard_for"]({"version": 1, "machine": MACHINE, "disk": disk})
        self.assertIn("table=abcdef01", text)
        self.assertIn("partitions=abcdef01-01", text)
        subprocess.run(["sh", "-n"], input=text, text=True, check=True)

    def test_windows_record_requires_gpt_and_a_partition(self):
        disk = {"serial": "test", "size": 2097152, "partition_table": "", "partitions": []}
        with self.assertRaises(ValueError):
            recipe["guard_for"]({"version": 1, "source": "windows", "machine": MACHINE, "disk": disk})

    def test_seed_selects_desktop_and_leaves_disk_choice_to_guard(self):
        text = recipe["seed"]("support-debian", "supportowner", "$6$salt$" + "x" * 86, "xfce")
        self.assertIn("standard, desktop, xfce-desktop", text)
        self.assertIn("partman/early_command", text)
        self.assertNotIn("d-i partman-auto/disk", text)
        self.assertNotIn("d-i grub-installer/bootdev", text)
