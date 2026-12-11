import json
from pathlib import Path
import runpy
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
FEDORA = runpy.run_path(ROOT / "usb" / "Fedora-Kickstart.py")
DISKS = runpy.run_path(ROOT / "usb" / "Install-Target.py")
MACHINE = "a90a76f6-c2a8-469d-a662-873988efeeab"
PASSWORD_HASH = "$6$fixture$" + "a" * 86


class FedoraKickstartTest(unittest.TestCase):
    def test_storage_is_written_only_for_the_matching_machine_and_disk(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            machine_file = root / "product_uuid"
            passwd = root / "passwd"
            group = root / "group"
            by_id = root / "by-id"
            storage = root / "storage.ks"
            by_id.mkdir()
            passwd.write_text("root:x:0:0:root:/root:/bin/bash\n")
            group.write_text("root:x:0:\n")
            disks = []
            for serial in ("target", "spare"):
                device = root / serial
                device.touch()
                (by_id / f"nvme-{serial}").symlink_to(device)
                disks.append({
                    "path": str(device), "type": "disk", "tran": "nvme", "rm": False, "ro": False,
                    "size": 64 * 1024**3, "serial": serial, "wwn": "", "mountpoints": [],
                })
            record = DISKS["capture"](disks, str(root / "target"), MACHINE)
            recipe = FEDORA["kickstart"](record, "support-fedora", "supportowner", PASSWORD_HASH)
            pre_script = recipe.split("%pre ", 1)[1].split("\n", 1)[1].split("\n%end", 1)[0]
            self.assertIn("from pathlib import Path\n", pre_script)
            pre_script = pre_script.replace("from pathlib import Path\n", "", 1)
            mapped_paths = {
                "/etc/passwd": passwd,
                "/etc/group": group,
                "/sys/class/dmi/id/product_uuid": machine_file,
                "/dev/disk/by-id": by_id,
                "/tmp/support-usb-storage.ks": storage,
            }

            def path_for(value):
                return mapped_paths[value] if value in mapped_paths else Path(value)

            def run_command(command, **_kwargs):
                self.assertEqual(command, ["udevadm", "settle", "--timeout=20"])
                return subprocess.CompletedProcess(command, 0)

            with (
                patch.object(subprocess, "run", side_effect=run_command),
                patch.object(subprocess, "check_output", side_effect=lambda *_a, **_kw:
                             json.dumps({"blockdevices": disks})),
            ):
                machine_file.write_text("32a17f66-2992-4cb2-b895-58eb49566863")
                with self.assertRaisesRegex(SystemExit, "different computer"):
                    exec(pre_script, {"Path": path_for})
                self.assertFalse(storage.exists())

                machine_file.write_text(MACHINE)
                for registry, entry in (
                    (passwd, "supportowner:x:1000:1000::/home/supportowner:/bin/bash\n"),
                    (group, "supportowner:x:1000:\n"),
                ):
                    with self.subTest(registry=registry.name):
                        original = registry.read_text()
                        registry.write_text(original + entry)
                        with self.assertRaisesRegex(SystemExit, "already uses this account or group"):
                            exec(pre_script, {"Path": path_for})
                        self.assertFalse(storage.exists())
                        registry.write_text(original)

                disks[0]["mountpoints"] = ["/mnt/in-use"]
                with self.assertRaisesRegex(SystemExit, "Could not verify exactly one eligible disk"):
                    exec(pre_script, {"Path": path_for})
                self.assertFalse(storage.exists())

                disks[0]["mountpoints"] = []
                exec(pre_script, {"Path": path_for})

            target = by_id / "nvme-target"
            self.assertEqual(storage.read_text().splitlines(), [
                f"ignoredisk --only-use={target}",
                f"clearpart --all --initlabel --drives={target}",
                f"bootloader --boot-drive={target}",
                "autopart --type=lvm --fstype=ext4",
            ])


if __name__ == "__main__":
    unittest.main()
