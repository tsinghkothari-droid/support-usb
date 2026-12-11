#!/bin/bash
set -euo pipefail

if [[ ${GITHUB_ACTIONS:-} != true || ${RUNNER_ENVIRONMENT:-} != github-hosted ]]; then
    echo 'Use a disposable GitHub-hosted Ubuntu runner.' >&2
    exit 1
fi

# Stage the same files that the Ubuntu installer writes to the installed disk.
sudo /usr/bin/python3 - <<'PY'
import runpy
import subprocess

stage, enable = runpy.run_path("usb/Ubuntu-Autoinstall.py")["hermes_stage"]()
stage[3] = "/"
subprocess.run(stage, check=True)
subprocess.run(enable[:1] + enable[2:], check=True)
PY

# Set short timer intervals on this runner and simulate a failed first start.
bootstrap=support-usb-hermes-bootstrap
sudo install -d "/run/systemd/system/$bootstrap.service.d" "/run/systemd/system/$bootstrap.timer.d"
sudo tee "/run/systemd/system/$bootstrap.service.d/fixture.conf" >/dev/null <<'UNIT'
[Service]
ExecStartPre=/bin/sh -c 'if [ ! -e /run/hermes-fixture-interrupted ]; then touch /run/hermes-fixture-interrupted; exit 1; fi'
UNIT
sudo tee "/run/systemd/system/$bootstrap.timer.d/fixture.conf" >/dev/null <<'UNIT'
[Timer]
OnBootSec=
OnUnitInactiveSec=
OnActiveSec=1s
OnUnitInactiveSec=8s
AccuracySec=100ms
UNIT

sudo systemctl daemon-reload
sudo systemctl start "$bootstrap.timer"
# The timer must retry on its own. The production installer writes this marker
# only after it verifies that the local web gateway answers.
deadline=$((SECONDS + 1200))
while [[ ! -f /var/lib/support-usb-hermes/first-boot-ready ||
         $(systemctl show "$bootstrap.service" -p ActiveState --value) != inactive ]]; do
    if (( SECONDS >= deadline )); then
        echo 'The first-boot timer did not recover from the interrupted start.' >&2
        exit 1
    fi
    sleep 3
done
test -f /run/hermes-fixture-interrupted
sudo systemctl stop "$bootstrap.timer"
sudo systemctl start "$bootstrap.service"
test "$(systemctl show "$bootstrap.service" -p ConditionResult --value)" = no
