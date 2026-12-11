import hashlib
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import patch


RECOVERY = runpy.run_path(str(Path(__file__).resolve().parents[1] / "usb" / "Download-Recovery.py"))
FETCH = RECOVERY["fetch_asset"]
DOWNLOAD = RECOVERY["download"]


class RecoveryDownloadTests(unittest.TestCase):
    def test_interrupted_transfer_uses_range_and_only_promotes_verified_bytes(self):
        payload = b"part one" + b"part two"
        checksum = hashlib.sha256(payload).hexdigest()
        with tempfile.TemporaryDirectory() as folder:
            destination = Path(folder) / "support-usb-amd64.iso"
            partial = destination.with_name(f".{destination.name}.{checksum}.part")

            def transfer(command, *, check):
                self.assertFalse(check)
                self.assertNotIn("--retry", command)
                self.assertFalse(destination.exists())
                if partial.exists():
                    self.assertEqual(partial.read_bytes(), payload[:8])
                    self.assertEqual(command[command.index("--continue-at") + 1], "-")
                    with partial.open("ab") as output:
                        output.write(payload[8:])
                    return subprocess.CompletedProcess(command, 0)
                self.assertNotIn("--continue-at", command)
                partial.write_bytes(payload[:8])
                return subprocess.CompletedProcess(command, 28)

            with patch("subprocess.run", side_effect=transfer) as curl, patch("time.sleep"):
                FETCH("https://example.test/download", destination, len(payload), checksum)
                self.assertEqual(curl.call_count, 2)
            self.assertEqual(destination.read_bytes(), payload)
            self.assertFalse(partial.exists())

    def test_invalid_partial_does_not_replace_a_destination(self):
        with tempfile.TemporaryDirectory() as folder:
            destination = Path(folder) / "support-usb-amd64.iso"
            checksum = hashlib.sha256(b"good").hexdigest()
            partial = destination.with_name(f".{destination.name}.{checksum}.part")
            partial.write_bytes(b"fake")
            with patch("subprocess.run") as command:
                with self.assertRaisesRegex(ValueError, "failed verification"):
                    FETCH("https://example.test/download", destination, 4, checksum)
                self.assertFalse(destination.exists())
                destination.write_bytes(b"existing download")
                with self.assertRaisesRegex(ValueError, "already exists"):
                    FETCH("https://example.test/download", destination, 4, checksum)
                self.assertEqual(destination.read_bytes(), b"existing download")
                command.assert_not_called()

    def test_asset_transfers_do_not_begin_when_attestation_fails(self):
        tag = "v0.1.0-alpha.36"
        metadata = '{"tagName":"v0.1.0-alpha.36","targetCommitish":"' + ("a" * 40) + '","assets":[]}'

        def command(args, *, check, **kwargs):
            if args[0] == "gh":
                self.assertIn("--source-digest", args)
                self.assertIn("a" * 40, args)
                raise subprocess.CalledProcessError(1, args)
            self.assertTrue(args[-1].endswith("/SHA256SUMS"))
            path = Path(args[args.index("--output") + 1])
            path.write_text("unverified checksums")
            return subprocess.CompletedProcess(args, 0)

        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            with patch("subprocess.check_output", return_value=metadata):
                with patch("subprocess.run", side_effect=command) as run:
                    with self.assertRaises(subprocess.CalledProcessError):
                        DOWNLOAD(tag, directory)
                    self.assertEqual(run.call_count, 2)
            self.assertFalse((directory / "SHA256SUMS").exists())
            self.assertFalse(list(directory.glob("support-usb-*")))
