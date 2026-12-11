# Architecture

```mermaid
flowchart LR
  Owner[Owner browser] -->|Local token| Console[Loopback console]
  AI[AI client] -->|stdio tools| MCP[MCP server]
  Console --> State[Private local state]
  MCP --> State
  Console --> Service[Shared service]
  MCP --> Service
  Service -->|Pinned SSH host key| Target[Chosen target]
  Target --> Guard[Linux forced-command guard]
```

## Trust and state

`Store` records paired targets, leases, requests, and a local audit trail in SQLite.
Approval claims use a write transaction. Concurrent approval attempts cannot execute the same request twice.
Each request digest binds the target ID and exact command. Approvals expire after ten minutes or when the lease ends.
The optional delegated mode authorizes AI commands for that target's lease. Each execution rechecks the mode and expiry inside the claim transaction.
Delegated executions receive a distinct audit event. They do not impersonate an owner clicking approval.

The HTTP server accepts loopback Host values and same-origin browser requests only.
All API routes require the owner token. Static assets contain no token or keys.
The GUI renders log text through `textContent`, not HTML. A restrictive content security policy blocks inline scripts.
The local audit trail is useful for review; it is not tamper-proof against the owner.

## Transport

OpenSSH uses a dedicated identity, no agent forwarding, no inherited user SSH config, and strict host-key verification.
SSH connects to a literal IP address. An owner-saved local hostname can supply a new address after a diagnostic connection fails.
The original host key and account must work at that address before the console saves it. Repair commands are never retried through discovery.
SSH commands are non-interactive.
Output is bounded in memory to 64 KiB per stream while excess output is drained.
Timeouts end the local SSH process. Existing SSH sessions may leave a remote process running; the isolated Linux guard additionally kills its command process group.

The local desktop CLI can forward the controller's loopback port to port 3389 on the selected target's loopback interface.
It reuses the pinned OpenSSH host key and requires an existing SSH pair with repair access.
The CLI closes the forward when the pair ends or changes. The target's RDP server handles desktop authentication.

The Linux launcher copies the endpoint into a root-owned directory under `/run`.
A separate `sshd` accepts only the exported public key from the specified controller IP.
It disables forwarding and PTYs. A forced-command parser accepts a small JSON protocol.
Diagnostic names map to fixed commands on the target, regardless of packet-provided command text.
Systemd terminates the session after its deadline. The command guard also checks expiry and bounds command duration.

Assisted root commands can change system policy or start detached work. They are trusted administrative actions, not sandboxed tasks.
The local console's approval controls are not enforced cryptographically on the target.
Do not grant assisted access to an untrusted controller.

## OS installation boundary

`installation_plan` returns official distribution links and next steps. It never invokes a transport or disk utility.
The live environment also includes a local disk check. Run
`python3 /opt/support-usb/Install-Target.py list` to see the current inventory.
Use `capture /dev/DISK` with an explicitly chosen whole disk and save the output in a private file.
Use `verify RECORD.json` from a later live boot to confirm the recorded computer and disk still match.
Run capture and verification with `sudo` to read the machine UUID.
The disk check reads identity and current use only. Keep its record private because it contains hardware identifiers.
It can re-identify the disk when Linux assigns a different device path.
It rejects mounted, removable, read-only and ambiguous targets. A valid record does not grant permission to install or erase.
Future installation adapters need their own target/disk checks, backup handling, signed artifacts, dry runs, and explicit destructive consent.
They must not reuse a consent record for another computer or another disk.

## Future extension points

- A separate unprivileged Windows service with target-side leases and a narrow privilege helper.
- A mutually authenticated relay or VPN setup for networks without direct reachability.
- Signed installation adapters, resumable jobs, hardware probes, and recovery state.
- A client-specific MCP installer. No AI model API is embedded in this version.
