# Run Hermes on Ubuntu

This recipe installs Hermes GUI and terminal interfaces on an existing Ubuntu 24.04 host.
It uses the upstream commit tested on the MSI and checks the bootstrap script's SHA-256 digest.
The gateway runs as a dedicated account and starts with Ubuntu, before desktop login.

```sh
sudo bash provision/hermes/install.sh
```

Run the same command after an interrupted installation. The recipe records completed package,
agent and web build stages. Check service logs if startup fails.

```sh
sudo journalctl -u support-usb-hermes.service -n 80 --no-pager
```

## Connect your model account

Open **Hermes Setup** in Ubuntu Applications and select **Connect model account**.
Choose a provider and model. Complete its sign-in on the provider's own page.
For a ChatGPT subscription, select the OpenAI Codex option when prompted.
Run a test chat after you finish authorization. Provider requirements are in the
[Hermes provider guide](https://hermesagent.com/docs/integrations/providers).

```sh
sudo support-usb-hermes model
sudo systemctl restart support-usb-hermes.service
sudo support-usb-hermes --tui
```

## Open the graphical interface

Open **Hermes** from Ubuntu Applications. Use **Hermes Setup** to check setup progress or retry. The launcher asks for your Ubuntu administrator password if needed.
For the terminal interface, open **Hermes Terminal** in the same menu.

Run `sudo support-usb-hermes webapp --no-open` and open the printed link in your browser.
Keep its sign-in link private. The listener uses `127.0.0.1:9120`.

To open Hermes from another computer, pair Ubuntu in Support USB using **Existing SSH server** and repair access.
The target's SSH server must allow forwarding to `127.0.0.1:9120`.
Select the paired Ubuntu computer in the owner console and choose **Open Hermes**.
When the connection is ready, choose **Open Hermes tab** and sign in with your Hermes credentials.
Choose **Close Hermes tunnel** when you finish. Revocation, expiry, or controller shutdown also closes it.

From a terminal on the controller, list eligible computers and run the second command with the paired ID.

```sh
uv run python -m support_usb hermes-web
uv run python -m support_usb hermes-web DEVICE_ID
```

Open `http://127.0.0.1:19120` in your browser and use your Hermes sign-in.
Keep the tunnel command running while you work. Press Ctrl+C or revoke the pair to close it.

From the owner console, select the paired Ubuntu computer and choose **Hermes** under **Inspect**.
The report shows the system service state, gateway response, restart count, and AC power when the computer reports it.
The gateway restarts automatically if its process exits. For local service details, run
`systemctl status support-usb-hermes.service`.
Use `sudo systemctl disable --now support-usb-hermes.service` to stop it and turn off automatic startup.
