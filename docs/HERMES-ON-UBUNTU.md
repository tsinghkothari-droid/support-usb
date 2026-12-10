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

Use the Hermes model picker to choose a provider and model. Complete its sign-in on the provider's own page.
For a ChatGPT subscription, select the OpenAI Codex option when prompted.
Run a test chat after you finish authorization. Provider requirements are in the
[Hermes provider guide](https://hermesagent.com/docs/integrations/providers).

```sh
sudo support-usb-hermes model
sudo systemctl restart support-usb-hermes.service
sudo support-usb-hermes --tui
```

## Open the graphical interface

Open **Hermes** from Ubuntu Applications. The launcher asks for your Ubuntu administrator password if needed.
For the terminal interface, open **Hermes Terminal** in the same menu.

Run `sudo support-usb-hermes webapp --no-open` and open the printed link in your browser.
Keep its sign-in link private. The listener uses `127.0.0.1:9120`.

To use the GUI from a second computer, create an SSH tunnel with your verified Ubuntu host and SSH account.
Keep the terminal open while you use the link.

```sh
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:9120:127.0.0.1:9120 USER@HOST
```

Inspect the Ubuntu service with `systemctl status support-usb-hermes.service`.
Use `sudo systemctl disable --now support-usb-hermes.service` to stop it and turn off automatic startup.
