from hashlib import sha256
import io
import os
from pathlib import Path
import plistlib
import runpy
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


WRITER = runpy.run_path(Path(__file__).resolve().parents[1] / "usb" / "Write-Recovery-USB.py")


class MacUsbWriterTests(unittest.TestCase):
    def test_storage_interface_probe_distinguishes_other_usb_interfaces(self):
        probe = WRITER["usb_storage_interface_present"]
        with patch.object(sys, "platform", "darwin"), patch.object(subprocess, "check_output") as ioreg:
            ioreg.return_value = plistlib.dumps([{"bInterfaceClass": 3}, {"bInterfaceClass": 8}])
            self.assertTrue(probe())
            ioreg.return_value = plistlib.dumps([{"bInterfaceClass": 3}])
            self.assertFalse(probe())
            ioreg.return_value = b""
            self.assertFalse(probe())

    def test_only_writable_nonstartup_external_usb_disks_are_listed(self):
        def disk(identifier, **overrides):
            return {
                "DeviceIdentifier": identifier, "WholeDisk": True, "Internal": False,
                "BusProtocol": "USB", "WritableMedia": True, "DeviceTreePath": f"usb/{identifier}",
                "MediaName": "USB fixture", "TotalSize": 4_000_000_000, "DeviceBlockSize": 512,
            } | overrides

        def plist(action, option, *device):
            if action == "list":
                self.assertEqual(device, ("external", "physical"))
                return {"WholeDisks": ["disk1", "disk2", "disk4", "disk5", "disk6", "disk7", "disk8s1"]}
            return {
                "/": {"ParentWholeDisk": "disk7", "APFSPhysicalStores": [{"APFSPhysicalStore": "disk2s1"}]},
                "disk2s1": {"ParentWholeDisk": "disk2"},
                "disk1": disk("disk1", Internal=True),
                "disk4": disk("disk4", BusProtocol="Thunderbolt"),
                "disk5": disk("disk5", WritableMedia=False),
                "disk6": disk("disk6"),
            }[device[0]]

        lookup = WRITER["external_usb_disks"]
        with patch.dict(lookup.__globals__, diskutil_plist=plist):
            rejected = {}
            self.assertEqual(lookup(rejected), {"disk6": ("USB fixture", 4_000_000_000, 512, "usb/disk6")})
            self.assertIn("read-only", rejected["disk5"])
            self.assertIn("other than USB", rejected["disk4"])
            self.assertTrue({"disk2", "disk7"}.isdisjoint(rejected))

    def test_usb_disappearance_does_not_hide_other_disks(self):
        def diskutil(action, *_):
            if action == "list":
                return {"WholeDisks": ["disk4", "disk5"]}
            if _[-1] == "disk4":
                raise subprocess.CalledProcessError(1, "diskutil")
            return {"DeviceIdentifier": "disk5", "WholeDisk": True, "Internal": False,
                    "BusProtocol": "USB", "WritableMedia": True, "DeviceTreePath": "usb/disk5",
                    "MediaName": "Second disk", "TotalSize": 4096, "DeviceBlockSize": 512}

        lookup = WRITER["external_usb_disks"]
        with patch.dict(lookup.__globals__, startup_disks=lambda: {"disk0"}, diskutil_plist=diskutil):
            rejected = {}
            self.assertEqual(set(lookup(rejected)), {"disk5"})
            self.assertIn("disappeared", rejected["disk4"])

    def test_read_back_must_match_the_verified_iso(self):
        data = b"Support USB fixture" * 4096
        digest = sha256(data).hexdigest()
        with TemporaryDirectory() as directory:
            source = Path(directory) / "support-usb-amd64.iso"
            source.write_bytes(data)
            output = Path(directory) / "device-fixture"
            output.write_bytes(b"\xff" * (len(data) + 512))
            manifest = Path(directory) / "SHA256SUMS"
            manifest.write_text(f"{digest}  {source.name}\n")
            self.assertEqual(WRITER["expected_checksum"](manifest, source.name), digest)
            geometry = {"disk_size": len(data) + 512, "block_size": 512}
            with source.open("rb") as image, output.open("r+b", buffering=0) as mock_disk:
                WRITER["write_image"](image, mock_disk, len(data), digest, **geometry)
                with self.assertRaisesRegex(OSError, "Read-back verification failed"):
                    WRITER["write_image"](image, mock_disk, len(data), "0" * 64, **geometry)
            self.assertEqual(output.read_bytes(), data + b"\xff" * 512)

    def test_image_that_fills_the_disk_preserves_its_own_backup_header(self):
        data = b"\0" * 512 + b"EFI PART".ljust(512, b"\xff")
        with TemporaryDirectory() as directory:
            fixture = Path(directory) / "device-fixture"
            fixture.write_bytes(b"\xff" * len(data))
            with fixture.open("r+b", buffering=0) as stream:
                WRITER["write_image"](
                    io.BytesIO(data), stream, len(data), sha256(data).hexdigest(),
                    disk_size=len(data), block_size=512,
                )
            self.assertEqual(fixture.read_bytes(), data)

    @unittest.skipUnless(
        sys.platform == "darwin" and os.environ.get("SUPPORT_USB_TEST_MACOS_DEVICE") == "1",
        "Requires opt-in to create and attach a disposable macOS disk image",
    )
    def test_raw_macos_device_write_and_read_back(self):
        with TemporaryDirectory() as directory:
            image = Path(directory) / "fixture.sparseimage"
            hdiutil = "/usr/bin/hdiutil"
            subprocess.run([hdiutil, "create", "-quiet", "-size", "16m", "-layout", "NONE", "-type", "SPARSE",
                            str(image)], check=True)
            attached = plistlib.loads(subprocess.check_output([hdiutil, "attach", "-nomount", "-plist", str(image)]))
            device, = (entry["dev-entry"] for entry in attached["system-entities"] if "dev-entry" in entry)
            try:
                self.assertNotIn(Path(device).name, WRITER["external_usb_disks"]())
                raw = Path("/dev") / ("r" + Path(device).name)
                payload = b"\xa5" * (1024 * 1024)
                descriptor = os.open(raw, os.O_RDWR | os.O_EXCL | os.O_NOFOLLOW)
                with os.fdopen(descriptor, "r+b", buffering=0) as stream:
                    self.assertTrue(stat.S_ISCHR(os.fstat(stream.fileno()).st_mode))
                    info = WRITER["diskutil_plist"]("info", "-plist", device)
                    disk_size, block_size = info["TotalSize"], info["DeviceBlockSize"]
                    stream.seek(disk_size - block_size)
                    stream.write(b"EFI PART".ljust(block_size, b"\xff"))
                    WRITER["write_image"](
                        io.BytesIO(payload), stream, len(payload), sha256(payload).hexdigest(),
                        disk_size=disk_size, block_size=block_size,
                    )
                    stream.seek(disk_size - block_size)
                    self.assertEqual(stream.read(block_size), bytes(block_size))
            finally:
                subprocess.run([hdiutil, "detach", "-quiet", device], check=True)


if __name__ == "__main__":
    unittest.main()
