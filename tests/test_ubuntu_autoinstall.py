import base64
import json
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import test_install_target


recipe = runpy.run_path(Path(__file__).resolve().parents[1] / "usb" / "Ubuntu-Autoinstall.py")


class AutoinstallTests(unittest.TestCase):
    def run_guard(self, *, same_machine, name_taken=False):
        target = test_install_target.InstallTargetTests()
        target.setUp()
        with TemporaryDirectory() as directory:
            root = Path(directory)
            machine = root / "product_uuid"
            machine.write_text(test_install_target.MACHINE if same_machine else "12345678-1234-1234-1234-123456789abd")
            document = recipe["seed"](target.record, "test-pc", "supportowner", "$6$fake")
            config = root / "autoinstall.yaml"
            original = json.dumps(document)
            config.write_text(original)
            _, _, command, source, record = document["autoinstall"]["early-commands"][0]
            self.assertEqual(document["autoinstall"]["storage"]["layout"]["match"],
                             {"path": "/dev/support-usb-unverified"})

            def path_at_fixture(path):
                replacements = {"/sys/class/dmi/id/product_uuid": machine, "/autoinstall.yaml": config}
                return replacements[path] if path in replacements else type(root)(path)

            moved_disk = target.disk | {"path": "/dev/sdb"}

            def run_check(command, **kwargs):
                status = 0
                if command[0] == "getent":
                    status = 0 if name_taken and command[1] == "group" else 2
                return subprocess.CompletedProcess(command, status)

            with (
                patch("pathlib.Path", side_effect=path_at_fixture),
                patch.dict(sys.modules, {"yaml": SimpleNamespace(safe_load=json.loads)}),
                patch.object(sys, "argv", ["-c", source, record]),
                patch.object(subprocess, "run", side_effect=run_check),
                patch.object(subprocess, "check_output", side_effect=[
                    json.dumps({"blockdevices": [moved_disk]}), "ID_SERIAL=Example_[123]\n",
                ]) as commands,
            ):
                if name_taken:
                    with self.assertRaisesRegex(SystemExit, "already uses the account or group name"):
                        exec(compile(command, "autoinstall guard", "exec"), {})
                    commands.assert_not_called()
                elif same_machine:
                    exec(compile(command, "autoinstall guard", "exec"), {})
                else:
                    with self.assertRaisesRegex(SystemExit, "different computer"):
                        exec(compile(command, "autoinstall guard", "exec"), {})
                    self.assertEqual(commands.call_count, 1)
            if same_machine and not name_taken:
                settings = json.loads(config.read_text())["autoinstall"]
                self.assertEqual(settings["storage"]["layout"]["match"],
                                 {"path": "/dev/sdb", "serial": "Example_[[]123]"})
            else:
                self.assertEqual(config.read_text(), original)

    def test_guard_updates_storage_for_verified_disk(self):
        self.run_guard(same_machine=True)

    def test_guard_aborts_before_storage_on_different_machine(self):
        self.run_guard(same_machine=False)

    def test_guard_rejects_conflicting_account_name_before_reading_disks(self):
        self.run_guard(same_machine=True, name_taken=True)

    def test_seed_preserves_exact_wifi_name_and_uses_networkmanager(self):
        target = test_install_target.InstallTargetTests()
        target.setUp()
        name = 'Office "Guest" #5'
        network = recipe["wifi_network"]("02:00:00:AA:BB:CC", name, "fake passphrase", hidden=True)
        document = recipe["seed"](target.record, "test-pc", "supportowner", "$6$fake", network=network)
        rendered = json.loads(json.dumps(document))["autoinstall"]["network"]
        wifi = rendered["wifis"]["support-wifi"]
        self.assertEqual(rendered["renderer"], "NetworkManager")
        self.assertEqual(wifi["match"], {"macaddress": "02:00:00:aa:bb:cc"})
        self.assertEqual(wifi["access-points"], {name: {"password": "fake passphrase", "hidden": True}})
        self.assertEqual(document["autoinstall"]["interactive-sections"], [])

    def test_seed_refuses_duplicate_wifi_profiles(self):
        with self.assertRaisesRegex(ValueError, "Enter each Wi-Fi name once"):
            recipe["wifi_network"]("02:00:00:AA:BB:CC", "Office", "fixture passphrase",
                                   backups=[("Office", "duplicate backup", False)])

    def test_optional_hermes_seed_stages_bundled_installer_and_retry_timer(self):
        target = test_install_target.InstallTargetTests()
        target.setUp()
        config = recipe["seed"](target.record, "test-pc", "supportowner", "$6$fake", with_hermes=True)
        stage, enable = config["autoinstall"]["late-commands"]
        self.assertEqual(enable, ["systemctl", "--root=/target", "enable", "support-usb-hermes-bootstrap.timer"])
        with TemporaryDirectory() as directory:
            stage[3] = directory
            subprocess.run(stage, check=True)
            root = Path(directory)
            install = root / "usr/local/lib/support-usb-hermes/install.sh"
            timer = root / "etc/systemd/system/support-usb-hermes-bootstrap.timer"
            service = timer.with_suffix(".service")
            self.assertEqual(install.read_text(), (Path(__file__).parents[1] / "provision/hermes/install.sh").read_text())
            desktop = root / "usr/local/share/applications/support-usb-hermes-setup.desktop"
            command = next(line.removeprefix("Exec=") for line in desktop.read_text().splitlines()
                           if line.startswith("Exec="))
            python, launcher, mode = command.split()
            self.assertEqual(python, "/usr/bin/python3")
            self.assertEqual(mode, "setup")
            self.assertTrue((root / launcher.lstrip("/")).is_file())
            self.assertIn("OnUnitInactiveSec=5min", timer.read_text())
            self.assertIn("ConditionPathExists=!/var/lib/support-usb-hermes/first-boot-ready", service.read_text())

    def test_nocloud_seed_keeps_the_cloud_config_header_and_private_permissions(self):
        with TemporaryDirectory() as directory:
            root = Path(directory) / "seed"
            document = {"autoinstall": {"version": 1}}
            recipe["write_seed"](root, document, nocloud=True)
            user = root / "user-data"
            self.assertEqual(user.read_text().splitlines()[0], "#cloud-config")
            self.assertEqual(json.loads(user.read_text().split("\n", 1)[1]), document)
            self.assertTrue((root / "meta-data").read_text().startswith("instance-id: support-usb-"))
            self.assertEqual(user.stat().st_mode & 0o077, 0)
            with self.assertRaises(FileExistsError):
                recipe["write_seed"](root, document, nocloud=True)

    def test_seed_write_failure_leaves_no_partial_document(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "autoinstall.yaml"
            with patch.object(Path, "replace", side_effect=OSError("media disconnected")):
                with self.assertRaisesRegex(OSError, "media disconnected"):
                    recipe["write_seed"](path, {"autoinstall": {"version": 1}})
            self.assertEqual(list(path.parent.iterdir()), [])

    def test_ac_power_defaults_preserve_existing_profiles_and_battery_settings(self):
        stage_files, update_profiles, _ = recipe["ac_power_stage"]()
        with TemporaryDirectory() as directory:
            root = Path(directory)
            profiles = root / "etc/dconf/profile"
            profiles.mkdir(parents=True)
            (profiles / "user").write_text("user-db:user\nsystem-db:existing\n")
            for command in (stage_files, update_profiles, update_profiles):
                command[3] = directory
                subprocess.run(command, check=True)
            self.assertEqual((profiles / "user").read_text(),
                             "user-db:user\nsystem-db:supportusb\nsystem-db:existing\n")
            self.assertIn("system-db:supportusb\nsystem-db:gdm\n", (profiles / "gdm").read_text())
            power = (root / "etc/dconf/db/supportusb.d/00-power").read_text()
            self.assertIn("sleep-inactive-ac-type='nothing'", power)
            self.assertNotIn("battery", power)
            self.assertEqual((root / "etc/systemd/logind.conf.d/70-support-usb-ac.conf").read_text(),
                             "[Login]\nHandleLidSwitchExternalPower=ignore\n")

    def test_ssh_seed_stages_key_only_access_before_package_install(self):
        raw = b"\0\0\0\x0bssh-ed25519\0\0\0\x20" + b"t" * 32
        key = "ssh-ed25519 " + base64.b64encode(raw).decode()
        with self.assertRaises(ValueError):
            recipe["ssh_stage"]("operator", "ssh-ed25519 AAAAA")
        stage, enable = recipe["ssh_stage"]("operator", key + " optional comment")
        self.assertEqual(enable, ["systemctl", "--root=/target", "enable", "support-usb-ssh.timer"])
        with TemporaryDirectory() as directory:
            root = Path(directory)
            stage[3] = directory
            subprocess.run(stage, check=True)
            config = (root / "etc/ssh/sshd_config.d/00-support-usb.conf").read_text()
            self.assertIn("AuthenticationMethods publickey\n", config)
            self.assertIn("PasswordAuthentication no\n", config)
            self.assertIn("AllowUsers operator\n", config)
            self.assertEqual((root / "usr/local/lib/support-usb-ssh/controller.pub").read_text(), key + "\n")
            subprocess.run(["sh", "-n", root / "usr/local/lib/support-usb-ssh/install.sh"], check=True)
            desktop = root / "usr/local/share/applications/support-usb-ubuntu-connection.desktop"
            command = next(line.removeprefix("Exec=") for line in desktop.read_text().splitlines()
                           if line.startswith("Exec="))
            python, launcher, account, mode = command.split()
            self.assertEqual(python, "/usr/bin/python3")
            self.assertEqual(account, "operator")
            self.assertEqual(mode, "--desktop")
            self.assertTrue((root / launcher.lstrip("/")).is_file())
