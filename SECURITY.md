# Security scope

This is an early prototype. Do not use it as an unattended public administration endpoint.

## Protected boundaries

- Explicit target pairing with a manually compared Ed25519 host fingerprint.
- Loopback owner console, bearer token, origin checks, and no cross-origin API access.
- Expiring application leases and single-use command approvals.
- Optional owner-enabled timed AI control, checked again when each command is claimed.
- Target-enforced fixed diagnostics in the temporary Linux session's diagnostics mode.
- Key-only temporary Linux SSH listener restricted to the entered controller IP.
- No copied private controller keys, passwords, or personal Wi-Fi configuration on the USB.
- No implicit formatting, OS installation, key injection, USB keyboard emulation, or autorun bypass.

## Boundaries this prototype does not provide

The controller owner and all programs running as that owner are trusted. A local AI with unrestricted shell/filesystem access can bypass the UI workflow.
Assisted Linux sessions run as root. A malicious controller can perform any root action, including changing access controls.
Timed AI control is explicit delegated authority. Choose it only for an AI and controller you trust with that account's permissions.
Existing SSH mode inherits the target server's policy. Application revocation does not remove its authorized key.
The audit database is local and editable by its owner. It is not a compliance audit service.
Local logs, command text, IP addresses, and output may contain private data. Review them before sharing.
This version has no encrypted state store, automatic update channel, or internet relay.
The owner can open an RDP tunnel for an existing SSH pairing with repair access.
The tunnel listens only on the controller's loopback interface. RDP then checks the target's normal desktop credentials.
The supervising CLI closes the SSH tunnel when the pairing ends. Use Ctrl+C to stop it and allow cleanup.

The controller is supported on macOS/Linux. Windows controller ACL hardening is not implemented or claimed.
Use full-disk encryption and a private OS account for the controller. Do not share its state directory.

## End access

Revoke the device in the console. On a temporary Linux target, run the stop launcher or power off the live environment.
On existing SSH targets, remove the exported controller key from the configured account's authorized keys.
To rotate the owner token, stop the console and MCP processes, remove only `owner-token` from their private state directory, then restart.
To rotate a controller key, first remove its old public key from all authorized targets.

## Report a vulnerability

Use the repository's private vulnerability reporting feature when enabled.
Do not post secrets, live credentials, personal logs, or exploit details affecting users in public issues.
If private reporting is unavailable, open an issue requesting a private contact without sensitive details.
