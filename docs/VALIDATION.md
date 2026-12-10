# Validation

## Controller and access controls

The local unit suite passed on macOS with Python 3.13. It covers:

- Owner-token authentication, cross-origin requests, Host-header rejection, and content security policy.
- Pairing fingerprint mismatch, address/username validation, session expiry, and revocation.
- Exact-command approval, expiry, concurrent claims, replay rejection, and saved transport errors.
- Target-side diagnostic command selection, malformed packets, and execution-mode restrictions.
- Bounded stdout/stderr, process timeout, pinned SSH options, and secret-free USB export.
- MCP tool inventory without pairing or approval tools.
- Delegated AI execution requires explicit owner-selected mode; revocation and mode mismatch block it.
- Installation planning without transport calls or disk writes.

CI repeats the unit suite on macOS/Linux and Python 3.11/3.13. A workflow definition is not proof of a passing remote run.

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

## Remaining gaps

- No physical Windows target was available for end-to-end PowerShell testing.
- The complete amd64 live ISO has not been built or boot-tested in this workspace.
- Desktop permission prompts and physical-hardware lifecycle behavior still need validation.
- Firmware, Secure Boot, disk encryption, Wi-Fi chipset coverage, and display drivers need a hardware matrix.
- Internet relay, remote desktop, long-running repairs, and OS installation adapters are not implemented.

These gaps are release gates for a commercial product, not guarantees implied by the prototype.
