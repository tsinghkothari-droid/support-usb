# Install Ubuntu Desktop on a chosen computer

This experimental recipe prepares Ubuntu Desktop 24.04 amd64 to replace a selected internal disk.
The seed contains a hardware record, password hash and any saved Wi-Fi password. Keep it private.
Test the recipe on a disposable computer first.

If Windows still starts, you can capture its internal GPT disk first. Open `Capture-Windows-Disk.cmd` from the
writable Support USB folder. It saves `windows-disk.json` without changing the Windows disk or rebooting.
Use that file as the disk record in step 4. Run the Linux capture in steps 1–3 if the Windows record cannot be verified.

1. Boot the computer into Support USB. Open a terminal.
2. Run `sudo python3 /opt/support-usb/Install-Target.py list`. Find the intended internal disk.
3. Run `sudo python3 /opt/support-usb/Install-Target.py capture /dev/DISK`.
   Save the output to a private file. Review the disk size and hardware identifiers.
4. Generate a seed from the Support USB folder. Enter the replacement confirmation and new Ubuntu password.

   ```sh
   python3 usb/Ubuntu-Autoinstall.py disk.json autoinstall.yaml --hostname ubuntu-desktop --username supportowner
   ```

   Add `--wifi-mac MAC --wifi-ssid "Network Name"` to save a WPA personal connection. Enter the password at the prompt.
   Use the adapter's permanent address from `ethtool -P INTERFACE`. The network name is case-sensitive.
   Add `--wifi-hidden` for a hidden network. Add `--interactive-network` to choose or change Wi-Fi in the installer.
   Add `--backup-wifi "Backup Name"` for each additional approved network with the same adapter.
   Use `--hidden-backup-wifi "Backup Name"` for a hidden network. Enter each password at its prompt.
   NetworkManager can use the saved profiles before desktop login.
   Leave the network options out for offline installation.
   Add `--with-hermes` to start [Hermes setup](HERMES-ON-UBUNTU.md) automatically on the first boot.
   Add `--keep-awake-on-ac` for a laptop that should stay online while connected to a charger.
   This sets the GNOME defaults before and after login. Ubuntu keeps its battery sleep settings.
   Add `--controller-public-key controller.pub` to set up key-only SSH for the Ubuntu account.
   Use the public key from your exported Support USB folder.
5. Verify an official Ubuntu Desktop 24.04 image. Put `autoinstall.yaml` next to the `casper` directory
   if the installer media is writable. For read-only media, generate a new directory using `--nocloud`.
   Copy its `user-data` and `meta-data` files to the root of a separate FAT volume labeled `CIDATA`.
   Connect the `CIDATA` volume before booting the Ubuntu installer. [Ubuntu configuration delivery guide](https://canonical-subiquity.readthedocs-hosted.com/en/latest/tutorial/providing-autoinstall.html)
6. Boot the chosen computer from the Ubuntu installer and review its erase confirmation.
   The installer checks the recorded machine and disk before using the storage layout.
   It stops before partitioning if the Ubuntu account name conflicts with a system user or group.
7. When the installation powers off, remove the installer media. Start the computer from its internal drive.
   Connect Wi-Fi if needed. Remove the seed from the media before sharing it.

With `--with-hermes`, the first boot installs Hermes when the network is available. If setup fails,
it retries after five minutes. Open **Hermes Setup** in Ubuntu Applications to check progress or retry sooner.
You can also run `python3 /usr/local/bin/support-usb-hermes-desktop setup` from a terminal.
Check detailed logs with `sudo journalctl -u support-usb-hermes-bootstrap -f`.
The gateway runs before login once setup completes. Connect your model account in Hermes when ready.

If you selected SSH, Ubuntu installs OpenSSH after first boot when it can reach the package archive.
Open **Ubuntu Support Connection** in Applications. It shows setup progress, then lists the account, addresses,
port, and fingerprint the owner console needs. From a terminal, run
`python3 /usr/local/lib/support-usb-ssh/Ubuntu-Connection.py YOUR_UBUNTU_USERNAME`.
Compare the fingerprint in the owner console before you approve pairing.
Use a trusted LAN or private VPN for access. The controller's public key authorizes the Ubuntu account.

If disk verification fails, read the early-command error in the installer logs. Check the original disk and its
partition layout before creating a replacement record. Mounting a partition or activating a disk mapping makes
the disk ineligible. A changed partition table must be reviewed before another attempt.

The VM test boots the official installer with a NoCloud seed disk. It verifies that Ubuntu starts
its display manager from the selected virtual disk and that a second virtual disk remains blank.
See the GitHub Actions run for the result and its serial logs.
