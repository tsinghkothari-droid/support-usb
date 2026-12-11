"""Fixed diagnostic commands. Never accept arbitrary arguments for these tools."""

HERMES_HEALTH = """\
printf '%s\\n' 'Hermes system service'
systemctl show support-usb-hermes.service --no-pager \\
    --property=LoadState,ActiveState,UnitFileState,NRestarts 2>/dev/null || true
code=$(curl -q --silent --max-time 5 --proto '=http' --noproxy '*' \\
    --output /dev/null --write-out '%{http_code}' http://127.0.0.1:9120/api/status)
case "$code" in
    200) printf '%s\\n' 'Hermes web gateway responds on loopback.' ;;
    [1-5][0-9][0-9]) printf 'Hermes web gateway returned HTTP %s.\\n' "$code" ;;
    *) printf '%s\\n' 'Hermes web gateway did not respond on loopback.' ;;
esac
power='unknown'
for supply in /sys/class/power_supply/*; do
    [ -r "$supply/type" ] && [ "$(cat "$supply/type")" = Mains ] && [ -r "$supply/online" ] || continue
    case "$(cat "$supply/online")" in
        1) power='connected'; break ;;
        0) power='disconnected' ;;
    esac
done
printf 'AC power: %s\\n' "$power"
"""


LINUX = {
    "system": "uname -a; cat /etc/os-release",
    "network": "ip -j address; ip route",
    "disks": "lsblk --json --bytes --output PATH,TYPE,SIZE,MODEL,SERIAL,WWN,TRAN,RM,RO,PTUUID,MOUNTPOINTS",
    "services": "systemctl --failed --no-pager",
    "hermes": HERMES_HEALTH,
    "installer": "journalctl -b -u subiquity -u snap.subiquity.subiquity-server -n 120 --no-pager",
}
WINDOWS = {
    "system": "Get-CimInstance Win32_OperatingSystem | Select-Object Caption,Version,OSArchitecture | ConvertTo-Json",
    "network": "Get-NetIPConfiguration | Select-Object InterfaceAlias,IPv4Address,IPv4DefaultGateway | ConvertTo-Json -Depth 4",
    "disks": "Get-Disk | Select-Object Number,FriendlyName,SerialNumber,Size,BusType,PartitionStyle | ConvertTo-Json",
    "services": "Get-Service | Where-Object {$_.Status -eq 'Stopped' -and $_.StartType -eq 'Automatic'} | Select-Object Name,Status | ConvertTo-Json",
}


def diagnostic(platform, name):
    catalog = WINDOWS if platform == "windows" else LINUX
    if name not in catalog:
        raise ValueError("Unknown diagnostic for this operating system")
    return catalog[name]
