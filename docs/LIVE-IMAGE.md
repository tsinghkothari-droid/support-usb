# Bootable support environment

`live/build.sh` defines a Debian 13 amd64 live image with an XFCE desktop, terminal, Wi-Fi controls, and the support launchers.
The image recipe is experimental. GitHub can build and publish development images after automated boot tests.
GitHub attests the published ISO and checksum file. The release notes give verification commands and list the boot tests.
It does not include an OS installer, disk-erasure automation, controller private key, or unattended remote listener.

## Build

Use a disposable **Debian 13 amd64 VM** with at least 20 GiB free. Do not run the build on your daily workstation.

```sh
sudo apt-get update
sudo apt-get install --yes live-build git
git clone https://github.com/tsinghkothari-droid/support-usb.git
cd support-usb
sudo sh live/build.sh /var/tmp/support-usb-image
```

The destination must not exist. The build consumes package versions from the current Debian archives.
It is not yet a bit-for-bit reproducible build.
The default includes firmware packages for common Intel, Realtek, Atheros, MediaTek and Broadcom/Cypress hardware.
This includes the firmware file for MediaTek MT7601U USB Wi-Fi adapters. Test Wi-Fi on the target before relying on remote access.
Some firmware is not open source and has its own redistribution terms.
For a main-only build, use `sudo WITH_FIRMWARE=0 sh live/build.sh /var/tmp/support-usb-main-only`.
That choice can reduce Wi-Fi support. The product's original source remains MIT licensed.

## Boot and pair

1. Verify the generated SHA256SUMS against the image you transfer. A self-generated checksum detects copy damage, not publisher authenticity.
2. Run the BIOS and UEFI tests with both CD and USB media for custom builds. Check the release notes for published images.
3. Choose a USB with enough space. Write the hybrid ISO as a disk image using a USB image writer.
   Confirm the USB by model and capacity before writing. Writing the image replaces the USB contents.
4. Keep the exported support folder on a separate drive for a direct image write. Use `support-usb-amd64.iso` from releases or `live-image-amd64.hybrid.iso` from a local build.
   For a multi-boot drive, follow the [Ventoy guide](https://www.ventoy.net/en/doc_start.html), then copy over the ISO and the support folder.
5. Use the target's firmware boot menu to boot the image. Connect Wi-Fi through the desktop network menu.
   The image's default boot entry starts after five seconds.
6. Open **Start support session**. Select the exported `controller.pub` if prompted.
7. Enter the controller's reachable IP and choose the access mode.
   In the owner console, open **Pair a computer** and paste the target's JSON into **Use a connection card**.
   Read the host key, compare the fingerprint with the target, and approve the pairing.
8. Open **Stop support session** when finished. Powering off the live environment also ends access.

### Download on an interrupted connection

With Python 3.11+, curl, and an authenticated GitHub CLI, run the downloader from the source checkout.

```sh
python3 usb/Download-Recovery.py v0.1.0-alpha.36 ./support-usb-alpha36
```

Use the release tag you want. If the transfer stops, run the same command with the same folder.
The downloader verifies the release's attestation before downloading the source archive and ISO.
It gives each file its final name only after checking its size and SHA-256 digest.
When the download finishes, use the writer for your operating system.

### Write the recovery USB from macOS or Linux

Download the release ISO, `SHA256SUMS`, and `support-usb-source.zip`.
Verify the checksum file using the attestation command in the release notes.
Run the same command with `support-usb-source.zip` in place of `SHA256SUMS` before opening the writer.
Place `SHA256SUMS` next to the ISO and extract the verified source archive.
On macOS, open **Write Recovery USB.command** and select the ISO.

From a terminal, run this command in the extracted folder.

```sh
sudo /usr/bin/python3 usb/Write-Recovery-USB.py /path/to/support-usb-amd64.iso
```

Place `SHA256SUMS` next to the ISO or select it with `--checksums`.
The script checks the ISO, lists writable external USB drives, and asks you to confirm the exact drive.
The write replaces the selected drive's partition layout. The script reads back the image before reporting success.
On macOS, it ejects the verified drive. The macOS writer passed a full write and read-back on a virtual disk.

On Linux, unmount the USB volumes before running the terminal command. Choose its whole-device path, such as `/dev/sdb`.
The writer checks exclusive access before it writes. It flushes the Linux block cache before it reads back the data.

Physical USB writing and booting with this writer still need hardware tests.

To check USB availability before downloading an image or using sudo, run this command from the verified source folder.

```sh
python3 usb/Write-Recovery-USB.py --list
```

On Linux, the check reports USB disks with mounted volumes or active users.
On macOS, the graphical writer runs this check and waits up to 15 seconds before it asks you to choose an image.
On both systems, the check can report a USB storage interface that appears before its disk becomes available.
Try another direct USB port or another computer if the disk stays missing.
Add `--wait 15` to wait for a USB disk from the terminal.
Add the ISO path after `--list` to check whether the image fits.

### Write the recovery USB from Windows

Verify the signed checksums and source archive as described in the release notes. Extract the archive onto the Windows system drive.
To check disk availability first, run this command in the extracted source folder.

```powershell
.\usb\Write-Windows-Recovery-USB.cmd -List
```

Add `-WaitSeconds 15` to wait for a USB disk. Add `-Iso` and the image path to check whether the image fits.

Right-click **Write-Windows-Recovery-USB.cmd** in the extracted source's `usb` folder and select **Run as administrator**.
Enter the ISO path, close applications using the USB, and confirm its disk number in the writer.
Windows locks the selected volumes while the writer replaces and checks the data. Use **Safely Remove Hardware** after it succeeds.

The owner console runs on a separate computer. A trusted VPN can provide reachability across networks.
For your own WireGuard network, [import a private profile](PRIVATE-NETWORK.md) on the Linux target.

## Recover from a boot or network failure

- **USB missing from the boot menu.** Plug the drive directly into the computer. If it disappears, try another port. Check that your image writer still sees it before attempting another write. Use another drive if it continues to disconnect.
- **Unable to find a medium containing a live file system.** The kernel started but could not find the live filesystem. Check the image checksum and try a direct image write if you used a multi-boot loader.
- **The installed operating system does not start.** Open **Check boot and storage** in the recovery desktop.
  The report shows firmware mode, Secure Boot status, detected drives, EFI partitions, and visible encryption containers.
  It omits drive paths, serial numbers, and mount locations. From a terminal, run `python3 /opt/support-usb/Boot-Check.py`.
  Add `--save boot-report.txt` to save a copy that you can share.
- **Desktop does not load.** Open a text console with Ctrl+Alt+F2. Use the live account `support` and password `live`.
  Run `sh /opt/support-usb/Start-Linux.sh --terminal` to start a session.
  Follow the prompts to select the controller key, enter its IP, and approve access.
  Run `sh /opt/support-usb/Stop-Linux.sh --terminal` to stop the session.
- **Wi-Fi or SSH is unavailable.** Open **Check network** on the live desktop. From a text console, run `python3 /opt/support-usb/Network-Check.py`. Check whether Linux sees the adapter, shows an active driver, and has an IP address. The report also shows blocked wireless radios. If the adapter cannot start, use wired Ethernet or a USB Wi-Fi adapter that Linux already supports. If both computers can reach the internet but cannot reach each other, check whether the router or hotspot isolates clients.
  Add `--controller IP` to check the local route to the controller. Use the controller's LAN or VPN address.
  Select **Save shareable report** to save the network summary and hardware IDs without addresses, names, or raw tool output.
  From a text console, use `python3 /opt/support-usb/Network-Check.py --save network-report.txt`.

The [Debian live-boot manual](https://manpages.debian.org/trixie/live-boot-doc/live-boot.7.en.html) describes live filesystem discovery and boot options.

### Recover an older GRUB configuration

The recovery build starts scanning immediately and allows up to 150 checks for slow USB detection.
Older images used Debian's stock 60-check window. In those images, `live-media-timeout=120` can delay detection until after the scan ends.

1. Highlight the normal live entry in GRUB and press **e**.
2. Remove `live-media-timeout=120` from the line that starts with `linux`.
3. Press **Ctrl+X** or **F10** to boot with the temporary edit.

If scanning still fails, try another direct USB port or a verified image on another USB drive.
[Debian live-boot discovery loop](https://sources.debian.org/src/live-boot/1%3A20250815~deb13u1/components/9990-main.sh) · [Delay handling](https://sources.debian.org/src/live-boot/1%3A20250815~deb13u1/components/9990-misc-helpers.sh)

## Validation and remaining release checks

The complete image passed BIOS and UEFI VM boot tests. Real SSH and systemd lifecycle tests also passed.
See [VALIDATION.md](VALIDATION.md) for evidence and exact coverage.

- Test firmware boot and Wi-Fi on representative Windows/Linux laptops.
- Repeat session expiry and cleanup tests on physical hardware.
- Test display scaling, keyboard layouts, accessibility, and sleep behavior.
- Review each firmware license and ship the required notices.
- Extend the package SBOM to cover bundled application code and optional installed components.
- Define how to notify users about security updates and revoke affected releases.

The recipe follows the [Debian Live Manual](https://live-team.pages.debian.net/live-manual/html/live-manual.en.html).

## Build workflow and retries

The manual **Build and test live image** workflow retains the ISO before testing it as a CD and as USB storage under BIOS and UEFI.
It publishes from `main` when the owner selects `publish` and the live image, controller, Ubuntu, Debian, Fedora, and Hermes checks all pass.
For a test-only correction, `reuse_run_id` can retrieve a previous image from this workflow on `main`.
The workflow verifies artifact checksums and rejects reuse when any live-image input file changed.
`image-build.json` records the original image commit and input hashes. The source archive contains the release checkout.
