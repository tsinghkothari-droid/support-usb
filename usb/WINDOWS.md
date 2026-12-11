# Pair a running Windows computer

Version 0.1 uses an existing OpenSSH server. It does not install a Windows agent or change firewall rules.
Use a standard local account where possible. Microsoft Entra accounts are not supported by Windows OpenSSH.

1. Follow [Microsoft's OpenSSH installation guide](https://learn.microsoft.com/en-us/windows-server/administration/openssh/openssh_install_firstuse).
2. Authorize only `controller.pub` using [Microsoft's key setup guide](https://learn.microsoft.com/en-us/windows-server/administration/openssh/openssh_keymanagement).
   Standard accounts use their `.ssh/authorized_keys`. Administrators use `%ProgramData%\ssh\administrators_authorized_keys`, with the documented ACLs.
3. Restrict inbound SSH in Windows Firewall to the controller's IP. Do not expose it to the public internet.
4. Open `Show-Windows-Connection.cmd` from the support folder. Compare its fingerprint in the owner console.
   If the SSH server uses a custom key path, run `Show-Windows-Connection.ps1` with `-HostPublicKey` and the configured Ed25519 public key file.
5. Choose an address and port from the table that the controller can reach. Pair with platform **Windows**, transport **Existing SSH server**, and the configured username.
6. When finished, revoke the console session and remove this controller key from the target's authorized keys.

The existing SSH server has no target-side expiry from this prototype. Console leases affect this app only.
Diagnostics use fixed PowerShell commands. Approved repair commands run as the configured Windows account.
UAC prompts and interactive commands cannot be handled through this non-interactive transport.
Do not weaken execution policy globally. If local policy blocks the script, read the script and run its read-only commands manually.

A normal storage USB cannot silently launch code on an unprepared Windows computer. This product does not emulate a keyboard or bypass consent.
