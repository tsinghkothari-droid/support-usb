$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\..\usb\Show-Windows-Connection.ps1"

$listeners = @(
    [PSCustomObject]@{ LocalAddress = '0.0.0.0'; LocalPort = 22224 },
    [PSCustomObject]@{ LocalAddress = '::'; LocalPort = 22225 },
    [PSCustomObject]@{ LocalAddress = '192.0.2.5'; LocalPort = 22 },
    [PSCustomObject]@{ LocalAddress = '127.0.0.1'; LocalPort = 22226 }
)
$adapters = @(
    [PSCustomObject]@{ IPAddress = '192.0.2.5'; InterfaceAlias = 'Office' },
    [PSCustomObject]@{ IPAddress = '100.64.10.5'; InterfaceAlias = 'Private VPN' },
    [PSCustomObject]@{ IPAddress = 'fd7a:115c:a1e0::5'; InterfaceAlias = 'Private VPN' },
    [PSCustomObject]@{ IPAddress = '127.0.0.1'; InterfaceAlias = 'Loopback' },
    [PSCustomObject]@{ IPAddress = '::1'; InterfaceAlias = 'Loopback' },
    [PSCustomObject]@{ IPAddress = 'fe80::2'; InterfaceAlias = 'Office' }
)
$expected = @(
    '192.0.2.5|22224|Office',
    '100.64.10.5|22224|Private VPN',
    'fd7a:115c:a1e0::5|22225|Private VPN',
    '192.0.2.5|22|Office'
)
$actual = @(Get-ConnectionEndpoints -Listeners $listeners -Adapters $adapters | ForEach-Object {
    "$($_.IPAddress)|$($_.Port)|$($_.Interface)"
})
if ($expected.Count -ne $actual.Count -or (Compare-Object $expected $actual)) {
    throw "Wrong SSH addresses or ports. Got: $($actual -join ', ')"
}
Write-Host 'PASS Windows SSH connection card reports bound IPv4 and IPv6 endpoints and excludes loopback.'
