$ErrorActionPreference = 'Stop'
. "$PSScriptRoot/../usb/Write-Windows-Recovery-USB.ps1"

$base = @{
    BusType = 'USB'; IsBoot = $false; IsSystem = $false; IsReadOnly = $false; IsOffline = $false;
    Size = 4000000000; LogicalSectorSize = 512; Path = 'fixture'; UniqueId = 'test-volume'
}
$mounted = @(
    [pscustomobject]($base + @{Number = 0}),
    [pscustomobject]($base + @{Number = 1}),
    [pscustomobject]($base + @{Number = 2}),
    [pscustomobject]($base + @{Number = 3}),
    [pscustomobject]($base + @{Number = 4})
)
$mounted[1].BusType = 'NVMe'
$mounted[2].IsBoot = $true
$mounted[3].IsReadOnly = $true
$eligible = @(Get-WritableUsbDisks $mounted 0)
if ($eligible.Count -ne 1 -or $eligible[0].Number -ne 4) { throw 'The USB eligibility filter failed.' }

$volumePath = '\\?\Volume{a66babec-309d-11e9-971d-806e6f6e6963}\'
$paths = @(Get-UsbVolumePaths ([pscustomobject]@{AccessPaths = @($volumePath, 'X:\'); DriveLetter = 'X'}))
if ($paths.Count -ne 1 -or $paths[0] -cne $volumePath.TrimEnd('\')) {
    throw 'The volume-lock path was not normalized correctly.'
}

Add-Type -LiteralPath "$PSScriptRoot/../usb/Windows-Recovery-Disk.cs"
