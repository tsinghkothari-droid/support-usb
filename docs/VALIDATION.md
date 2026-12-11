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

## Ubuntu installation and Hermes

The [Hermes test](https://github.com/tsinghkothari-droid/support-usb/actions/runs/48675360275) passed at commit `2ef3aee`.
It checked setup on Ubuntu, the loopback listener, desktop launcher installation, repeat setup, and gateway restart.
It did not authorize a model account or open a browser from a graphical session.

The [Ubuntu VM test](https://github.com/tsinghkothari-droid/support-usb/actions/runs/48675360378) verified installation from a Windows-style GPT record.
The intended virtual disk booted Ubuntu Desktop with an active display manager. QEMU confirmed that the spare virtual disk remained blank.
The VM was offline. This test does not cover Wi-Fi association or Hermes model authorization.

## Remaining gaps

- No physical Windows target was available for end-to-end PowerShell testing.
- Desktop permission prompts and physical-hardware lifecycle behavior still need validation.
- Firmware, Secure Boot, disk encryption, Wi-Fi chipset coverage, and display drivers need a hardware matrix.
- Other distribution installers, an internet relay, remote desktop, and managed long-running repairs remain outside this preview.

These gaps are release gates for a commercial product, not guarantees implied by the prototype.
