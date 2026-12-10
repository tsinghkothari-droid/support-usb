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
