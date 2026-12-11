# Connect over an owner-managed private network

Use a WireGuard hub or peer that you control when the target and controller use separate networks.
The target needs Internet access and a WireGuard profile issued by that network's owner.
The profile contains a private key. Keep it on media that you control.

1. Connect the Linux target to its ordinary network.
2. On the target, open a terminal in the exported support folder and run:

   ```sh
   sudo python3 Private-Network.py join /path/to/target.conf
   ```

   From the recovery desktop, the script is at `/opt/support-usb/Private-Network.py`.
3. Set up the controller as another peer on the same WireGuard network. Use its private IP for the support session.
   Check the route on the target with `python3 Network-Check.py --controller CONTROLLER_IP`.
4. Start a support session as usual. Compare the SSH host fingerprint on the target and approve the pair.
   If the target already runs SSH, use its VPN address and authorize the controller's key on the target.

The profile uses one interface and one peer. Set `Address` and each `AllowedIPs` entry to a host address with
`/32` for IPv4 or `/128` for IPv6. Include a UDP `Endpoint` with a host and port. A preshared key
and keepalive interval are optional. NetworkManager shows the connection as **support-wg** and can reconnect it
after boot on an installed host. If NetworkManager reports a policy block, ask the system administrator
to allow the **support-wg** interface. A route can exist before the peer answers. Verify the SSH connection before relying on it.

When you finish, end the support session and remove the profile on the target.

```sh
sudo python3 Private-Network.py leave
```
