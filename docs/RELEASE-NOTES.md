Support USB development preview: graphical owner console, pinned SSH sessions, AI tools, and an amd64 Linux live desktop.

Download `support-usb-source.zip` for the controller and `support-usb-amd64.iso` for the target's live environment.
Verify the files against `SHA256SUMS`. These checksums are not an independent publisher signature.

The image passed QEMU BIOS and UEFI boot checks with CD and USB storage. These checks cover XFCE startup, NetworkManager, and a temporary diagnostic SSH session.
It does not have physical hardware certification or Secure Boot validation.
Some included hardware firmware is not open source. See the package manifest and distribution licenses.

Follow README.md and docs/LIVE-IMAGE.md. Prepare a separate USB using your chosen image writer or Ventoy.
The image does not start remote access automatically. Connect the network, choose Start support session, and authorize the controller.
The live account is `support` with the standard live password `live`. The normal SSH server is masked.
Use this temporary environment only for an attended support session. Do not use it as a permanently installed server.

Running Windows support requires an existing owner-configured OpenSSH server. OS installation, remote desktop, and internet relaying are not implemented.
This is a tested development prototype, not a finished commercial product.
