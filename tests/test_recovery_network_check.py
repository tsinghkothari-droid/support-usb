import runpy
import stat
from tempfile import TemporaryDirectory
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
REPORT = runpy.run_path(ROOT / "usb" / "Network-Check.py")
SUMMARY = REPORT["network_summary"]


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



class ShareableNetworkReportTests(unittest.TestCase):
    def test_saves_only_static_notes_and_allowlisted_hardware_tokens(self):
        def check(stdout):
            return {"exit_code": 0, "stdout": stdout, "stderr": "", "truncated": False}

        results = {
            "Network devices": check("wlp2s0:wifi:connected"),
            "IPv4 routes": check("default via 192.168.1.1"),
            "IPv6 routes": check(""),
            "Local addresses": check("wlp2s0 inet 192.168.1.99 ether 22:33:44:55:66:77"),
            "PCI network devices and drivers": check("Wi-Fi device [8086:1234]\n  Kernel driver in use: iwlwifi"),
            "USB devices": check("Bus 001 Device 003: ID 0123:4567 Secret USB label"),
            "Route to controller": {"error": "Private hostname and 192.168.1.100"},
        }
        report = REPORT["format_report"](results, True, shareable=True)
        self.assertIn("Connected through Wi-Fi.", report)
        self.assertIn("8086:1234", report)
        self.assertIn("0123:4567", report)
        self.assertIn("iwlwifi", report)
        for value in ("wlp2s0", "192.168.", "22:33:44:55:66:77", "Secret USB label", "Private hostname"):
            self.assertNotIn(value, report)

    def test_reports_unbound_internal_hardware_alongside_working_usb_wifi(self):
        pci = (
            "0000:00:14.3 Network controller [0280]: sample [8086:02f0]\n"
            "    Kernel modules: iwlwifi\n"
            "0000:00:17.0 Ethernet controller [0200]: sample [8086:1234]\n"
            "    Kernel driver in use: e1000\n"
        )
        results = {
            "Network devices": {"exit_code": 0, "stdout": "wlan1:wifi:connected"},
            "PCI network devices and drivers": {"exit_code": 0, "stdout": pci},
        }
        report = REPORT["format_report"](results, False, shareable=True)
        self.assertIn("Connected through Wi-Fi.", report)
        self.assertIn("1 PCI network device has no active driver.", report)
        self.assertIn("e1000", report)

    def test_save_uses_a_private_file_and_keeps_existing_files(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "test-report.txt"
            REPORT["save_report"](path, "test report")
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            with self.assertRaises(FileExistsError):
                REPORT["save_report"](path, "other data")
            self.assertEqual(path.read_text(), "test report")
