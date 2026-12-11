import os
from pathlib import Path
import runpy
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch


launcher = runpy.run_path(Path(__file__).resolve().parents[1] / "provision/hermes/support-usb-hermes-desktop")


class HermesDesktopTests(unittest.TestCase):
    def test_opens_private_file_without_passing_the_link_to_the_browser_process(self):
        link = "http://127.0.0.1:9120/#launch=sample&next=home"
        with TemporaryDirectory() as directory, patch.dict(os.environ, {"XDG_RUNTIME_DIR": directory}):
            with patch.object(subprocess, "run", return_value=SimpleNamespace(stdout=f"Open Hermes\n  {link}\n")) as run:
                launcher["open_browser"]()
            argv = run.call_args.args[0]
            self.assertEqual(argv[0], "/usr/bin/xdg-open")
            self.assertNotIn(link, argv)
            page = Path(argv[1])
            self.assertEqual(page.parent.stat().st_mode & 0o077, 0)
            self.assertEqual(page.stat().st_mode & 0o077, 0)
            self.assertIn("#launch=sample&amp;next=home", page.read_text())

    def test_refuses_a_link_to_another_host(self):
        with self.assertRaises(ValueError):
            launcher["open_handoff"]("http://127.0.0.1:9120@untrusted.invalid/")

    def test_failed_install_reports_the_first_unfinished_stage(self):
        status = launcher["setup_status"]
        with TemporaryDirectory() as directory, patch.dict(status.__globals__, {"STATE": Path(directory)}):
            (Path(directory) / "dependencies-ready").touch()
            with patch.dict(status.__globals__, {"service_state": lambda unit: "failed"}):
                state, message = status()
            self.assertEqual(state, "retry")
            self.assertIn("Download and install Hermes", message)

    def test_completed_install_with_stopped_service_offers_gateway_start(self):
        status = launcher["setup_status"]
        with TemporaryDirectory() as directory, patch.dict(status.__globals__, {"STATE": Path(directory)}):
            (Path(directory) / "first-boot-ready").touch()
            with patch.dict(status.__globals__, {"service_state": lambda unit: "inactive"}):
                state, _ = status()
        self.assertEqual(state, "stopped")

    def test_retry_starts_only_the_bootstrap_service(self):
        with patch.object(subprocess, "run") as run:
            launcher["run_setup_action"]("Retry setup", "retry")
        run.assert_called_once_with(
            ["/usr/bin/sudo", "/usr/bin/systemctl", "start", "--no-block", launcher["BOOTSTRAP"]],
            check=True,
        )
