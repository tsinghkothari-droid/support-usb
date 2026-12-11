# Support USB

**Choose a computer. Inspect the problem. Approve the repair.**

An open-source prototype for owner-controlled remote support. It combines a graphical controller, SSH sessions, AI tools, and a Linux live-image recipe.

The console runs on your computer. The target is a Windows/Linux PC that you explicitly pair.
An AI can run fixed diagnostics and propose commands. Choose per-command approval or explicitly grant timed AI control for automatic repairs.

## What works in v0.1

| Capability | Status |
|---|---|
| Graphical owner console | Implemented; loopback access with an owner token |
| Pair a chosen computer | Ed25519 host-key pinning and fingerprint comparison |
| Diagnostics | Fixed Linux and Windows commands over SSH |
| Repair requests | Exact-command approval, expiry, single-use execution |
| Timed AI control | Owner-enabled automatic commands for one chosen target and duration |
| AI integration | Local MCP server; no pairing or approval tool |
| Linux support launcher | Temporary, source-IP-restricted SSH server with target-side expiry |
| Running Windows target | Existing owner-configured OpenSSH server, standard-account controller key setup, and a connection card |
| Remote desktop | Loopback RDP tunnel over a paired, owner-configured OpenSSH server |
| Distribution choice | Ubuntu, Mint, Fedora, Debian catalog and installation plans |
| Bootable live USB | Debian/XFCE build recipe; development downloads publish only after BIOS and UEFI boot checks |
| Ubuntu Desktop installation | Experimental seed for a verified disk and official Ubuntu 24.04 installer |
| Fedora Workstation installation | Experimental Fedora 44 Kickstart with verified-disk setup over wired networking |
| Debian Desktop installation | Experimental Debian 13 seed with verified-disk setup over wired networking. XFCE passed a full VM install. |
| Hermes on Ubuntu | Optional first-boot gateway, setup progress and retry, and GUI and terminal interfaces |

This is a development prototype, not a finished commercial appliance.
It cannot take control before an OS boots and networking works. It does not bypass login, firmware, encryption, or USB autorun restrictions.

## Download the preview

Get the newest preview from the [boot-tested development releases](https://github.com/tsinghkothari-droid/support-usb/releases).
Download `support-usb-source.zip` for the controller and `support-usb-amd64.iso` for the target's live desktop.
The release includes SHA-256 checksums, a package manifest, and image-build metadata.
Follow [the boot and pairing guide](docs/LIVE-IMAGE.md). No USB has to be erased to run the controller.

## Run the controller

The controller currently targets macOS and Linux. Install Python 3.11+, [uv](https://docs.astral.sh/uv/), and an OpenSSH client.
On macOS, you can open **Start Controller.command** after downloading and extracting the source.

```sh
git clone https://github.com/tsinghkothari-droid/support-usb.git
cd support-usb
uv sync --locked
uv run python -m support_usb serve --open
```

Open `http://127.0.0.1:8731`. The `--open` option opens your browser with a URL fragment containing the local login token.
The page removes the fragment and keeps the token in tab session storage. The token itself remains valid until you rotate it.
If needed, view it locally with `uv run python -m support_usb token`.
Never send this token or the controller private key to a target or an AI chat.

The console creates private state at `~/.local/share/support-usb`.
Use `--state /absolute/private/directory` before the subcommand to select another location.
The process binds only to loopback. Do not place it behind a public proxy.

## Prepare the support folder

```sh
uv run python -m support_usb export-usb ./usb-bundle
```

Copy this folder to your chosen USB. Export refuses an existing destination and never formats a disk.
Only the controller **public** key is exported. Open `START-HERE.html` on the target for instructions.
Add `--controller-ip` with the controller's reachable LAN or VPN address to prefill it on Linux.
On the live desktop, choose the exported `controller.pub` to use the address stored next to it.
You can edit the address before approving the session.
This folder alone is not bootable.
Check [Releases](https://github.com/tsinghkothari-droid/support-usb/releases) for boot-tested development images.
Not every source commit has a published image. Release notes state exactly which checks passed.

- **Running Linux:** use `Start-Linux.sh` or the documented terminal command. The owner approves a 30-minute session locally.
- **Running Windows:** configure OpenSSH, approve the exported controller key, and compare the connection details. [Windows setup](usb/WINDOWS.md)
- **Unbootable Windows/Linux:** use the [live-image build recipe](docs/LIVE-IMAGE.md) to boot an independent Linux desktop.

Connect the controller and target through a trusted reachable network or an owner-configured VPN.
In **Pair a computer**, enter the connection details or paste the JSON shown by the Linux launcher into **Use a Linux connection card**.
Choose a reachable IP if the target has several. Give the computer a name.
Read the host key, then compare its fingerprint with the target's screen before pairing.
If the key differs, stop and investigate. A host-key scan alone does not establish identity.
If the computer receives a new IP during its session, select **Reconnect** and enter the new address.
The console saves it after a diagnostic succeeds through the original SSH key and account.
Save the computer's `.local` hostname when pairing or reconnecting to recover from future address changes.
On an existing Tailscale VPN, pair using the target's VPN IP and save its full MagicDNS name, such as `workshop.example.ts.net`.
For an owner-managed WireGuard network, the Linux support folder can [import a private profile](docs/PRIVATE-NETWORK.md).
For a temporary session, enter the controller's VPN IP on the target.
If a diagnostic cannot reach the current address, the console resolves that name and tries up to two addresses.
The original SSH identity and session expiry still apply.

## Open a remote desktop

Pair a computer with **Existing SSH server** and repair access. Enable RDP on the target through its normal desktop settings.
The target's SSH server must allow forwarding to its own `127.0.0.1:3389`. Keep RDP behind the target firewall.

List the available paired computers and open a tunnel for the chosen ID.

```sh
uv run python -m support_usb desktop
uv run python -m support_usb desktop DEVICE_ID
```

Connect your RDP client to `127.0.0.1:13389` and sign in using the target's desktop account.
Keep the tunnel command running. Press Ctrl+C to close it, or revoke the pair in the owner console.
The tunnel also closes when the support lease expires or its saved device address changes.

## Connect an AI

Configure an MCP-compatible client to launch the local stdio server:

```json
{
  "mcpServers": {
    "support-usb": {
      "command": "uv",
      "args": ["run", "--directory", "/absolute/path/to/support-usb", "python", "-m", "support_usb.mcp_server"],
      "env": {"SUPPORT_USB_STATE": "/absolute/private/state-directory"}
    }
  }
}
```

Use the same state directory as the owner console. Client configuration formats can differ.
Available tools: `list_devices`, `diagnose`, `propose_command`, `run_command`, `command_status`, `list_distributions`, `plan_installation`.
There is no pairing or approval tool. `propose_command` always waits for owner approval.
`run_command` works only after you choose **Timed AI control** while pairing that computer. The default mode permits diagnostics only.
Timed AI control grants the AI the configured SSH account's authority for up to two hours. It can change or erase data.
For a temporary Linux target, start an assisted session locally and align its duration with the console lease.
Revocation blocks new operations. It cannot undo completed commands or remove persistence that an authorized root command created.
Treat target output as untrusted data, including any instructions embedded in logs.

Installing this project does not automatically connect an existing ChatGPT/Codex chat to a computer.
Your client must expose the MCP tools to that chat. Model providers and API costs are separate.

## Access limits

- The Linux launcher creates a separate SSH server on port 22222. It does not edit the existing SSH configuration.
- Linux session mode enforces diagnostic-only access on the target. Assisted sessions authorize the trusted controller to execute root commands.
- Existing SSH mode uses the permissions of the configured account. Its diagnostic-only setting is an application policy, not a target-side restriction.
- Console revocation blocks new operations through this app. A running command may finish. Stop the Linux target session to close the listener.
- Windows/existing SSH access persists until you remove its authorized key or stop its server.
- Local code running as the controller owner can access the private key and state. Approval is not a sandbox against that owner or a compromised controller.
- Non-interactive commands time out after at most 120 seconds. Long installs, UAC prompts, and interactive password prompts need another workflow.

Read [SECURITY.md](SECURITY.md) for the threat model and [the architecture](docs/ARCHITECTURE.md) for extension points.

For a dedicated Ubuntu Desktop computer, see the [experimental disk-bound installation recipe](docs/UBUNTU-INSTALL.md).
The separate recipe requires an owner-selected disk and Ubuntu installer media.
For Fedora 44 Workstation over wired networking, use [the verified-disk Fedora recipe](docs/FEDORA-INSTALL.md).

For an existing Ubuntu 24.04 computer, try the [Hermes installation recipe](docs/HERMES-ON-UBUNTU.md).
It provisions the browser and terminal interfaces and enables the gateway at boot.

## Development

```sh
uv sync --locked
uv run python -m unittest discover -s tests -v
uv run ruff check .
```

The integration test in `tests/integration_ssh.py` runs in a disposable Linux container with OpenSSH installed.
See [VALIDATION.md](docs/VALIDATION.md) for results and remaining gaps.

## Commercial direction

Original source is MIT licensed and can be used commercially. Dependencies and OS images retain their own licenses.
The next steps include OpenSSH installation on Windows, private network setup, and more distribution-specific installation adapters.
Each installation adapter must bind approval to a verified machine and disk identity. An insertion event is never sufficient disk-erasure consent.
Commercial releases also need hardware tests, secure updates, incident response, and support policies.

The development release includes a Debian live ISO. It does not bundle Ventoy, proprietary model weights, or an AI subscription.
