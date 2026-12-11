import base64
from pathlib import Path
import runpy
import unittest


network = runpy.run_path(Path(__file__).resolve().parents[1] / "usb/Private-Network.py")
key = base64.b64encode(bytes(range(32))).decode()
PROFILE = f"""[Interface]
PrivateKey={key}
Address=10.253.0.2/32
[Peer]
PublicKey={key}
AllowedIPs=10.253.0.1/32
Endpoint=192.0.2.2:51820
"""


class PrivateNetworkTests(unittest.TestCase):
    def test_accepts_an_individual_peer_route(self):
        result = network["normalized_profile"](PROFILE)
        self.assertIn("AllowedIPs=10.253.0.1/32", result)
        self.assertIn("PersistentKeepalive=25", result)

    def test_refuses_default_routes_and_remote_script_hooks(self):
        profiles = [
            PROFILE.replace("10.253.0.1/32", "0.0.0.0/0"),
            PROFILE.replace("10.253.0.1/32", "::/0"),
            PROFILE.replace("[Peer]", "PostUp=some-command\n[Peer]"),
            PROFILE.replace("[Peer]", "DNS=192.0.2.1\n[Peer]"),
        ]
        for profile in profiles:
            with self.assertRaises(ValueError):
                network["normalized_profile"](profile)

    def test_invalid_profile_error_does_not_repeat_key_content(self):
        with self.assertRaises(ValueError) as error:
            network["normalized_profile"](PROFILE.replace("PrivateKey=", ""))
        self.assertNotIn(key, str(error.exception))
