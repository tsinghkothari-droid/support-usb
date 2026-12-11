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

$fingerprint = 'SHA256:' + ('a' * 43)
$fixture = @(Get-ConnectionEndpoints -Listeners $listeners -Adapters $adapters)
$card = Format-ConnectionCard -Endpoints $fixture -Username 'supportowner' -Fingerprint $fingerprint |
    ConvertFrom-Json
if ($card.platform -ne 'windows' -or $card.transport -ne 'ssh' -or
    $card.addresses -ne '192.0.2.5' -or $card.port -ne 22 -or
    $card.username -ne 'supportowner' -or $card.fingerprint -cne $fingerprint) {
    throw "Wrong fields in the default-port connection card: $($card | ConvertTo-Json)"
}
$otherPort = Format-ConnectionCard -Endpoints @($fixture | Where-Object Port -eq 22224) `
    -Username 'supportowner' -Fingerprint $fingerprint | ConvertFrom-Json
if ($otherPort.port -ne 22224 -or $otherPort.addresses -ne '192.0.2.5 100.64.10.5') {
    throw 'The card did not include all addresses for an alternate SSH port.'
}
Write-Host 'PASS Windows SSH connection card is ready to paste into the owner console.'
