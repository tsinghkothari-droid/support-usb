Support USB is a development preview with a graphical owner console, pinned SSH sessions, and an amd64 Linux recovery desktop.

Download `support-usb-source.zip` for the controller and `support-usb-amd64.iso` for the target's live environment.
Verify the files against `SHA256SUMS`. Use a GitHub CLI attestation to verify that the release workflow on `main` produced the checksums.
`recovery-packages.cdx.json` is the CycloneDX inventory of Debian packages in this exact recovery ISO.
Support USB source and dependencies installed later by other installers are outside this inventory.

```sh
gh attestation verify SHA256SUMS --repo tsinghkothari-droid/support-usb \
  --signer-workflow tsinghkothari-droid/support-usb/.github/workflows/live-image.yml \
  --source-ref refs/heads/main
```

The image passed QEMU BIOS and UEFI boot checks with CD and USB storage, including UEFI Secure Boot from USB.
The suite also tests a USB that becomes visible late in boot and checks the network report after reaching XFCE.
Physical USB write, Secure Boot, and Wi-Fi tests remain pending for this image.
Some included hardware firmware is not open source. See the package manifest and distribution licenses.

Follow README.md and docs/LIVE-IMAGE.md. The source archive includes recovery USB writers for macOS, Linux, and Windows.
The writers require disk confirmation and verify the written bytes. The Linux and Windows writers passed tests on
disposable virtual disks.
The image does not start remote access automatically. Connect the network, choose Start support session, and authorize the controller.
The live account is `support` with the standard live password `live`. The normal SSH server is masked.
Use this temporary environment only for an attended support session. Do not use it as a permanently installed server.

## Setup and recovery

- On the recovery desktop, open **Check network** for connection status and driver details. Choose
  **Save shareable report** to export the summary and hardware IDs without network addresses or device names.
- On Windows, an administrator can open `Setup-Windows-OpenSSH.cmd` to configure key-only access from the controller on a Private network.
  Open `Configure-Windows-Key.cmd` as the standard support user. Compare the fingerprint in `Show-Windows-Connection.cmd`.
- Use the official Ubuntu Desktop 24.04 installer with the optional disk-verified seed. Add
  `--controller-public-key controller.pub` to install **Ubuntu Support Connection**. Add `--with-hermes` to install
  **Hermes Setup**, where you can check progress, retry, and connect a model account when the gateway is ready.
  Use `--backup-wifi` to save additional approved Wi-Fi networks.
- For an eligible paired Ubuntu computer, choose **Hermes** in the owner console to check the gateway and AC power.
  To open its web interface, run `python -m support_usb hermes-web DEVICE_ID` on the controller.
  Open the local URL printed by the command.
- For computers on the same private VPN, pair with the target's VPN address. To join an owner-managed WireGuard network
  from Linux, import its profile with `Private-Network.py`. Compare the target's SSH fingerprint when pairing.

The Fedora 44 Workstation recipe uses the official Everything network installer and wired networking. The release tests verify graphical login on the selected disk and confirm that a wrong machine record leaves both virtual disks unchanged.
This preview provides terminal diagnostics and repairs over SSH.
The owner can also open an RDP tunnel to a paired SSH target that already runs an RDP server.
Set up your VPN separately for access across networks.
This preview is intended for testing.
