import runpy
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
SUMMARY = runpy.run_path(ROOT / "usb" / "Network-Check.py")["network_summary"]


class NetworkSummaryTests(unittest.TestCase):
    def test_blocked_wifi_has_a_specific_recovery_step(self):
        device = "wlan0:wifi:unavailable\n"
        for radio, hint in (
            ("wlan unblocked blocked\n", "hardware switch"),
            ("wlan blocked unblocked\n", "airplane mode"),
            (None, "driver details"),
        ):
            with self.subTest(radio=radio):
                result = SUMMARY(device, radio, "", "", None)
                self.assertIn(hint, result[0])
                self.assertIn("Local support can still work", result[1])

    def test_wifi_already_connected_ignores_another_blocked_radio(self):
        result = SUMMARY("wlan0:wifi:unavailable\nwlan1:wifi:connected\n", "wlan unblocked blocked\n",
                         "default via 192.0.2.1 dev wlan1", "", True)
        self.assertEqual(result[0], "Connected through Wi-Fi.")
        self.assertIn("Linux has a route to the controller", result[1])
        self.assertEqual(len(result), 2)

    def test_unknown_adapter_state_is_distinct_from_no_devices(self):
        self.assertIn("could not list", SUMMARY(None, None, None, "", False)[0])
        self.assertIn("no Wi-Fi adapter", SUMMARY("lo:loopback:connected (externally)", "", None, "", False)[0])
        self.assertIn("no route to the controller", SUMMARY(None, None, None, "", False)[1])
