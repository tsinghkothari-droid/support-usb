"""Verify the private installer configuration with Ubuntu's real Netplan renderer."""

import configparser
import json
from pathlib import Path
import runpy
import stat
import subprocess
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
MAC = "02:00:00:00:ca:fe"


def main():
    recipe = runpy.run_path(ROOT / "usb" / "Ubuntu-Autoinstall.py")
    expected = {
        'Main Wi-Fi "West"': ("fixture passphrase!", False),
        "Backup Office": ("backup fixture #2", False),
        "Hidden Network": ("hidden fixture #3", True),
    }
    (primary, (password, _)), *remaining = expected.items()
    backups = [(name, secret, hidden) for name, (secret, hidden) in remaining]
    network = recipe["wifi_network"](MAC, primary, password, backups=backups)
    with TemporaryDirectory() as directory:
        root = Path(directory)
        config_dir = root / "etc/netplan"
        config_dir.mkdir(parents=True)
        config = config_dir / "50-support-usb-fixture.yaml"
        config.write_text(json.dumps({"network": network}))
        config.chmod(0o600)
        subprocess.run(["netplan", "generate", "--root-dir", str(root)], check=True, timeout=30)
        rendered = root / "run/NetworkManager/system-connections"
        found = set()
        for file in rendered.glob("*.nmconnection"):
            profile = configparser.ConfigParser(interpolation=None)
            profile.read(file)
            wifi = profile["wifi"]
            ssid = wifi["ssid"]
            secret, hidden = expected[ssid]
            assert profile["wifi-security"]["psk"] == secret
            assert wifi.getboolean("hidden", fallback=False) == hidden
            assert wifi["mac-address"].lower() == MAC
            assert stat.S_IMODE(file.stat().st_mode) == 0o600
            found.add(ssid)
        assert found == set(expected)
    print("PASS Netplan rendered all three private Wi-Fi profiles with the correct adapter and hidden setting.")


if __name__ == "__main__":
    main()
