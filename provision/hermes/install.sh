#!/bin/bash
set -euo pipefail
umask 077
export PATH=/usr/sbin:/usr/bin:/sbin:/bin

account=support-usb-hermes
state=/var/lib/support-usb-hermes
agent_home=$state/agent
agent_cli=$agent_home/.local/bin/hermes
checkout=$agent_home/.hermes/hermes-agent
revision=2e0157dd930767521e3f9ed1a7f61a7b59a0576d
installer_sha=834210f073bf44b46d7831cb909287a5582de9dcad322c76e8fd7a70339faa39

fail() { echo "$*" >&2; exit 1; }

if [[ ${1:-} == --help ]]; then
    echo 'Run sudo bash provision/hermes/install.sh on an installed Ubuntu 24.04 desktop or server.'
    exit 0
fi
[[ $# == 0 ]] || fail 'Use --help for usage.'
[[ $EUID == 0 ]] || fail 'Run this installer as the Ubuntu administrator.'
[[ -d /run/systemd/system ]] || fail 'This installer requires a booted systemd host.'
# shellcheck disable=SC1091
. /etc/os-release
[[ $ID == ubuntu && $VERSION_ID == 24.04 ]] || fail 'This installer targets Ubuntu 24.04.'
[[ $(findmnt -n -o FSTYPE /) != overlay ]] || fail 'Boot into installed Ubuntu before installing Hermes.'
source_dir=$(cd -- "$(dirname -- "$0")" && pwd)

exec 9>/run/lock/support-usb-hermes-install.lock
flock -n 9 || fail 'Another Hermes installation is running.'

[[ ! -L $state ]] || fail 'Unexpected provisioning directory.'
install -d -m 0755 "$state"
if [[ ! -f $state/account-reserved ]]; then
    if getent passwd "$account" >/dev/null || getent group "$account" >/dev/null ||
        [[ -e $agent_home || -L $agent_home ]]; then
        fail 'The Hermes service account name or home is already in use.'
    fi
    touch "$state/account-reserved"
fi
if ! getent passwd "$account" >/dev/null; then
    useradd --system --user-group --create-home --home-dir "$agent_home" --shell /usr/sbin/nologin "$account"
fi
[[ $(id -u "$account") != 0 && $(id -Gn "$account") == "$account" &&
   $(getent passwd "$account" | cut -d: -f6) == "$agent_home" &&
   ! -L $agent_home ]] || fail 'Unexpected Hermes service account configuration.'
chmod 0700 "$agent_home"

as_agent() {
    runuser -u "$account" -- env -i -C "$agent_home" HOME="$agent_home" HERMES_HOME="$agent_home/.hermes" \
        USER="$account" LOGNAME="$account" SHELL=/bin/bash LANG=C.UTF-8 \
        PATH="$agent_home/.local/bin:/usr/bin:/bin" "$@"
}

if [[ ! -f $state/dependencies-ready ]]; then
    export DEBIAN_FRONTEND=noninteractive
    apt-get -o Acquire::Retries=3 -o DPkg::Lock::Timeout=180 update
    apt-get -o Acquire::Retries=3 -o DPkg::Lock::Timeout=180 install -y --no-install-recommends \
        build-essential ca-certificates curl git libatomic1 python3-yaml unzip
    touch "$state/dependencies-ready"
fi

if [[ ! -f $state/agent-ready ]]; then
    download=$(mktemp /run/support-usb-hermes.XXXXXXXX)
    trap 'unlink "$download"' EXIT
    curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
        --connect-timeout 15 --max-time 120 --retry 2 \
        "https://raw.githubusercontent.com/NousResearch/hermes-agent/$revision/scripts/install.sh" -o "$download"
    printf '%s  %s\n' "$installer_sha" "$download" | sha256sum --check --status ||
        fail 'Hermes installer checksum did not match.'
    # Bash reads the checked installer from stdin after dropping administrator privileges.
    as_agent /bin/bash -s -- --commit "$revision" --non-interactive --skip-browser \
        --skip-computer-use --no-gateway-service <"$download"
    touch "$state/agent-ready"
fi
[[ $(as_agent git -C "$checkout" rev-parse HEAD) == "$revision" ]] ||
    fail 'The installed Hermes source does not match the supported revision.'
as_agent test -x "$agent_cli"

if [[ ! -f $state/web-ready ]]; then
    as_agent python3 - <<'PY'
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
import yaml

path = Path(os.environ["HERMES_HOME"]) / "config.yaml"
config = yaml.safe_load(path.read_text()) if path.exists() else {}
if config is None:
    config = {}
webapp = config.setdefault("webapp", {})
webapp.update(enabled=True, host="127.0.0.1", port=9120)
webapp.pop("public_url", None)
with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as temporary:
    yaml.safe_dump(config, temporary, sort_keys=False)
Path(temporary.name).replace(path)
PY
    as_agent "$agent_cli" webapp --build-only
    touch "$state/web-ready"
fi

install -m 0755 "$source_dir/support-usb-hermes" /usr/local/bin/support-usb-hermes
install -m 0755 "$source_dir/support-usb-hermes-desktop" /usr/local/bin/support-usb-hermes-desktop
install -d -m 0755 /usr/local/share/applications
install -m 0644 "$source_dir/support-usb-hermes-web.desktop" "$source_dir/support-usb-hermes-terminal.desktop" \
    "$source_dir/support-usb-hermes-setup.desktop" /usr/local/share/applications/
install -m 0644 "$source_dir/support-usb-hermes.service" /etc/systemd/system/support-usb-hermes.service
systemctl daemon-reload
systemctl enable --now support-usb-hermes.service
curl --fail --silent --show-error --noproxy '*' --retry-connrefused \
    --retry 8 --retry-max-time 45 --max-time 5 http://127.0.0.1:9120/api/status >/dev/null
systemctl is-active --quiet support-usb-hermes.service
as_agent "$agent_cli" webapp --status
touch "$state/first-boot-ready"
echo 'Hermes gateway is enabled. See docs/HERMES-ON-UBUNTU.md for model sign-in and opening Hermes.'
