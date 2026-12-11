# Pair a running Windows computer

Version 0.1 uses an existing OpenSSH server. It does not install a Windows agent or change firewall rules.
Use a standard local account where possible. Microsoft Entra accounts are not supported by Windows OpenSSH.

1. Follow [Microsoft's OpenSSH installation guide](https://learn.microsoft.com/en-us/windows-server/administration/openssh/openssh_install_firstuse).
2. Restrict inbound SSH in Windows Firewall to the controller's IP. Keep the listener on a private network.
3. Sign in to the standard local account for support. Open `Configure-Windows-Key.cmd` from the exported folder.
   Enter the controller's IP if the export did not include it. Check the IP and approve the prompt. This authorizes `controller.pub` from that address for command-line support.
   For other account types or to set up RDP forwarding, use [Microsoft's key setup guide](https://learn.microsoft.com/en-us/windows-server/administration/openssh/openssh_keymanagement).
4. Open `Show-Windows-Connection.cmd` from the support folder. Compare its fingerprint in the owner console.
   If the SSH server uses a custom key path, run `Show-Windows-Connection.ps1` with `-HostPublicKey` and the configured Ed25519 public key file.
5. Choose an address and port from the table that the controller can reach. Pair with platform **Windows**, transport **Existing SSH server**, and the configured username.
6. When finished, revoke the console session. Run `Configure-Windows-Key.cmd -Remove` with the same controller IP.
   If you configured the key by hand, remove that entry from the target's authorized keys.

The existing SSH server has no target-side expiry from this prototype. Console leases affect this app only.
Diagnostics use fixed PowerShell commands. Approved repair commands run as the configured Windows account.
UAC prompts and interactive commands cannot be handled through this non-interactive transport.
Do not weaken execution policy globally. If local policy blocks the script, read the script and run its read-only commands manually.

A normal storage USB cannot silently launch code on an unprepared Windows computer. This product does not emulate a keyboard or bypass consent.
