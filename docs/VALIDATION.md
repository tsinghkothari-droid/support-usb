# Validation

## Controller and access controls

The unit tests cover:

- Owner-token authentication, cross-origin requests, Host-header rejection, and content security policy.
- Pairing fingerprint mismatch, address/username validation, session expiry, and revocation.
- Exact-command approval, expiry, concurrent claims, replay rejection, and saved transport errors.
- Target-side diagnostic command selection, malformed packets, and execution-mode restrictions.
- Bounded stdout/stderr, process timeout, pinned SSH options, and secret-free USB export.
- MCP tool inventory without pairing or approval tools.
- Delegated AI execution requires explicit owner-selected mode; revocation and mode mismatch block it.
- Installation planning without transport calls or disk writes.

The [release candidate CI run](https://github.com/tsinghkothari-droid/support-usb/actions/runs/48675360604) passed at commit `2ef3aee`.
It ran the unit suite on macOS and Linux with Python 3.11 and 3.13, plus real SSH and systemd session tests.
The Windows runner tested disk capture and removable-media rejection with a storage fixture.
The installed Ubuntu SSH test accepted the selected user's controller key and refused root login.

## Graphical workflow

The console was exercised in a real browser using a temporary simulated target and transport.
Pairing, diagnostics, command request, owner approval, result display, distribution planning, and revocation worked.
Desktop and mobile layouts were checked at 1280 and 390 CSS pixels. Neither had horizontal page overflow.
No browser console errors appeared during that workflow. No actual computer was modified by the UI fixture.

## Real SSH integration

`tests/integration_ssh.py` starts an isolated OpenSSH server inside a disposable Linux container.
This test passed against Ubuntu 24.04 OpenSSH in the local isolated Linux test VM.
It checks a real diagnostic, approved marker-file write, replay rejection, changed-host-key rejection, target-side mode restrictions, expiry, and controller revocation.
The test must be run with `SUPPORT_USB_DISPOSABLE_TEST=1`. It does not change the host SSH configuration.

## Linux session lifecycle

`tests/integration_session.py` passed inside a disposable Ubuntu 24.04 container running systemd as PID 1.
The real launcher started a diagnostic-only session and accepted its pinned controller key.
It refused arbitrary commands. Manual stop removed the session directory and preserved the existing SSH configuration and service state.
A second session reached its real one-minute systemd deadline. Its listener closed, and cleanup succeeded after expiry.
The desktop Zenity/PolicyKit prompts were not exercised in this headless container.

## Complete live image

The [live-image workflow](https://github.com/tsinghkothari-droid/support-usb/actions/runs/48627415717) built the Debian 13 amd64 ISO from commit `964705d`.
Both QEMU legacy BIOS and OVMF UEFI boot tests passed without boot-menu input.
Each test verified XFCE startup, active LightDM and NetworkManager, and the masked normal SSH service.
Each also started the actual temporary support endpoint, compared its host-key fingerprint, ran diagnostics, rejected arbitrary commands, and stopped the session.
The virtual machines had no host disks attached. Their network adapter was virtual Ethernet; these results do not validate physical Wi-Fi hardware.

The [updated live image](https://github.com/tsinghkothari-droid/support-usb/actions/runs/48674109453) passed the BIOS and UEFI boot tests as a CD and as USB storage.
The UEFI USB test ran the offline network report.

In a separate local QEMU test, the `v0.1.0-alpha.8` kernel and initramfs started with no USB storage attached.
After 30 seconds, QEMU attached the release ISO as a read-only USB drive.
Debian found the drive and reached the login prompt. This test covered delayed live-media discovery after the kernel started.

The `v0.1.0-alpha.8` ISO embeds signed EFI copies of shim and GRUB.
The shim certificate names Microsoft Corporation UEFI CA 2011, and the GRUB certificate names the Debian Secure Boot CA.
Inspection of these certificates confirms their presence in the image. The Secure Boot VM test checks whether firmware accepts the image and starts Debian.

The [Secure Boot VM run](https://github.com/tsinghkothari-droid/support-usb/actions/runs/48675120614) booted an updated image as USB storage with enrolled OVMF keys.
Debian reported that Secure Boot was enabled and the kernel entered lockdown.
The test confirmed the EFI Secure Boot flags, started XFCE, and exercised the temporary SSH diagnostic session.

## Ubuntu installation and Hermes

The [Hermes test](https://github.com/tsinghkothari-droid/support-usb/actions/runs/48675360275) passed at commit `2ef3aee`.
It checked setup on Ubuntu, the loopback listener, desktop launcher installation, repeat setup, and gateway restart.
It did not authorize a model account or open a browser from a graphical session.

The [Ubuntu VM test](https://github.com/tsinghkothari-droid/support-usb/actions/runs/48675360378) verified installation from a Windows-style GPT record.
The intended virtual disk booted Ubuntu Desktop with an active display manager. QEMU confirmed that the spare virtual disk remained blank.
The VM was offline. This test does not cover Wi-Fi association or Hermes model authorization.

### Physical MSI deployment

One MSI Modern 14 A10M ran installed Ubuntu 24.04.5 LTS with Secure Boot enabled and the desktop display manager active.
On AC power, the machine stayed reachable over owner-paired SSH. The Hermes gateway was active and answered its local HTTP status check.
The owner also connected a ChatGPT account and verified a model response.
This machine used a separately configured Hermes service.
The [public Ubuntu recipe test](https://github.com/tsinghkothari-droid/support-usb/actions/runs/48724525682)
verified first-boot retry, automatic gateway restart, and a successful request to the web interface over localhost.

The internal Intel Wi-Fi driver logged an initialization failure. A MediaTek MT7601U USB adapter
(USB ID `148f:7601`, Linux driver `mt7601u`) connected with an automatically started NetworkManager profile.
If the internal adapter is missing from the Ubuntu network menu on this model, check `nmcli device status`.
Try wired networking or a supported USB Wi-Fi adapter if Ubuntu cannot see the internal adapter.

The original HP v210w stopped appearing as a disk. A physical write and boot of the current recovery image remain pending.
The installed Ubuntu desktop and Hermes checks apply to the MSI's internal disk.

## Debian installation

The [Debian 13.8 VM run](https://github.com/tsinghkothari-droid/support-usb/actions/runs/48711883085) loaded the
installer using UEFI and booted the installed target into XFCE. It confirmed that the spare disk stayed unchanged.
A separate negative run confirmed that a disk identity mismatch stops before any disk writes.
The run tested the EFI Linux boot path in QEMU. The physical USB boot menu and other desktop selections still need coverage.

## Remaining gaps

The [RDP integration test](https://github.com/tsinghkothari-droid/support-usb/actions/runs/48697789710/job/149689354469)
signed into an xrdp session with FreeRDP over the pinned SSH tunnel. It started a graphical X session and confirmed that revocation disconnected the client.
Windows RDP and physical desktop sessions still need coverage.

- No physical Windows target was available for end-to-end PowerShell testing.
- Desktop permission prompts and physical-hardware lifecycle behavior still need validation.
- Firmware, Secure Boot, disk encryption, Wi-Fi chipset coverage, and display drivers need a hardware matrix.
- Other distribution installers, an internet relay, and managed long-running repairs remain outside this preview.

These gaps are release gates for a commercial product, not guarantees implied by the prototype.
