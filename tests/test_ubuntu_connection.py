import json
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


card = runpy.run_path(Path(__file__).resolve().parents[1] / "usb/Ubuntu-Connection.py")
FINGERPRINT = "SHA256:" + "a" * 43


class UbuntuConnectionTests(unittest.TestCase):
    def test_only_lists_addresses_matching_the_listener(self):
        data = [
            {"ifname": "wlp1s0", "addr_info": [
                {"local": "192.168.1.42"},
                {"local": "2001:db8::42"},
                {"local": "169.254.1.42"},
                {},
            ]},
            {"ifname": "enp2s0", "addr_info": [
                {"local": "192.168.2.42"},
                {"local": "2001:db8::43", "tentative": True},
            ]},
        ]
        addresses = card["addresses"]
        with patch.dict(addresses.__globals__, {"output": lambda *_: json.dumps(data)}):
            self.assertEqual(addresses({"192.168.1.42", "::"}), ["192.168.1.42 (wlp1s0)", "2001:db8::42 (wlp1s0)"])
            self.assertEqual(addresses({"127.0.0.1"}), [])

    def test_waiting_for_first_boot_lists_account_without_fingerprint(self):
        connection_card = card["connection_card"]
        with TemporaryDirectory() as directory:
            with patch.dict(connection_card.__globals__,
                            {"READY": Path(directory) / "ready", "output": lambda *_: "activating"}):
                ready, message = connection_card("supportowner")
        self.assertFalse(ready)
        self.assertIn("Ubuntu is setting up SSH.", message)
        self.assertIn("Account: supportowner", message)
        self.assertNotIn("Ed25519 fingerprint", message)

    def test_shows_public_fingerprint_when_ready(self):
        connection_card = card["connection_card"]

        def command(program, *_):
            return {
                "/usr/bin/systemctl": "active\ninactive",
                "/usr/bin/ssh-keygen": f"256 {FINGERPRINT} root@test (ED25519)",
                "/usr/bin/ss": "LISTEN 0 4096 *:22 *:*",
                "/usr/sbin/ip": '[{"ifname":"eno1","addr_info":[{"local":"192.168.1.42"}]}]',
            }[program]

        with TemporaryDirectory() as directory:
            marker = Path(directory) / "ready"
            marker.touch()
            with patch.dict(connection_card.__globals__, {"READY": marker, "output": command}):
                ready, message = connection_card("supportowner")
        self.assertTrue(ready)
        self.assertIn("Ed25519 fingerprint\n" + FINGERPRINT, message)
        self.assertIn("192.168.1.42 (eno1)", message)
