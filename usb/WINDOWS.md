# Pair a running Windows computer

Use a standard local account for setup. Microsoft Entra accounts do not support Windows OpenSSH key authentication.

1. On a Windows PC with a trusted Private network, right-click `Setup-Windows-OpenSSH.cmd` in the exported folder.
   Select **Run as administrator**. Enter the standard account for support and review the controller address before you approve.
2. If Windows requests a restart, reboot it, then run the same setup again. For an existing custom server, follow
   [Microsoft's OpenSSH installation guide](https://learn.microsoft.com/en-us/windows-server/administration/openssh/openssh_install_firstuse).
   Restrict its inbound SSH rule to the controller's IP.
3. Sign in to the standard local account for support. Open `Configure-Windows-Key.cmd` from the exported folder.
   Enter the controller's IP if the export did not include it. Check the IP and approve the prompt. This authorizes `controller.pub` from that address for command-line support.
   For other account types or to set up RDP forwarding, use [Microsoft's key setup guide](https://learn.microsoft.com/en-us/windows-server/administration/openssh/openssh_keymanagement).
4. Open `Show-Windows-Connection.cmd` from the support folder while signed in to the account you configured.
   Paste its JSON into **Use a connection card** in the owner console. Read the host key and compare the fingerprint before pairing.
   If the SSH server uses a custom key path, run `Show-Windows-Connection.ps1` with `-HostPublicKey` and the configured Ed25519 public key file.
5. Choose an address and port from the table that the controller can reach. Pair with platform **Windows**, transport **Existing SSH server**, and the configured username.
6. When finished, revoke the console session. Run `Configure-Windows-Key.cmd -Remove` with the same controller IP.
   If you configured the key by hand, remove that entry from the target's authorized keys.

The guided setup uses port 22, enables key-only login for the chosen account and controller address, and starts OpenSSH at boot.
To stop the listener and disable its next startup, run these commands in an administrator PowerShell window.

```powershell
Stop-Service -Name sshd
Set-Service -Name sshd -StartupType Manual
Remove-NetFirewallRule -Name SupportUSB-SSH-Private
```

The existing SSH server has no target-side expiry from this prototype. Console leases affect this app only.
Diagnostics use fixed PowerShell commands. Approved repair commands run as the configured Windows account.
UAC prompts and interactive commands cannot be handled through this non-interactive transport.
Do not weaken execution policy globally. If local policy blocks the script, read the script and run its read-only commands manually.

A normal storage USB cannot silently launch code on an unprepared Windows computer. This product does not emulate a keyboard or bypass consent.
