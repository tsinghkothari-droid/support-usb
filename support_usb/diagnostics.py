"""Fixed diagnostic commands. Never accept arbitrary arguments for these tools."""

LINUX = {
    "system": "uname -a; cat /etc/os-release",
    "network": "ip -j address; ip route",
    "disks": "lsblk --json --bytes --output PATH,TYPE,SIZE,MODEL,SERIAL,WWN,TRAN,RM,RO,PTUUID,MOUNTPOINTS",
    "services": "systemctl --failed --no-pager",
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
