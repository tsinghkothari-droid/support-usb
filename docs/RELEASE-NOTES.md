Support USB development preview: graphical owner console, pinned SSH sessions, AI tools, and an amd64 Linux live desktop.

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
These checks cover XFCE startup, NetworkManager, and a temporary diagnostic SSH session.
Physical Secure Boot and Wi-Fi verification are still pending.
Some included hardware firmware is not open source. See the package manifest and distribution licenses.

Follow README.md and docs/LIVE-IMAGE.md. Prepare a separate USB using your chosen image writer or Ventoy.
The image does not start remote access automatically. Connect the network, choose Start support session, and authorize the controller.
The live account is `support` with the standard live password `live`. The normal SSH server is masked.
Use this temporary environment only for an attended support session. Do not use it as a permanently installed server.

On Windows, configure OpenSSH, then open `Show-Windows-Connection.cmd` in the exported support folder. It shows the SSH address, port, account, and host-key fingerprint for pairing.
The Windows disk capture launcher can prepare the record for Ubuntu setup.
For computers already on the same Tailscale network, pair with the target's VPN IP and save its full MagicDNS hostname. Reconnection still checks the original SSH host key and session expiry.
The source archive includes an experimental Ubuntu Desktop installer seed with optional Wi-Fi and first boot Hermes setup.
Use the official Ubuntu Desktop 24.04 installer with that recipe. The Support USB live image is the support environment.
The Fedora 44 Workstation recipe uses the official Everything network installer and wired networking. The release tests verify graphical login on the selected disk and confirm that a wrong machine record leaves both virtual disks unchanged.
This preview provides terminal diagnostics and repairs over SSH.
The owner can also open an RDP tunnel to a paired SSH target that already runs an RDP server.
Set up your VPN separately for access across networks.
This is a tested development prototype, not a finished commercial product.
