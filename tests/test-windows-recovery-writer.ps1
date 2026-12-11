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

$report = @(Get-UsbAvailability -Disks $mounted -StartupDisk 0 -ImageSize 4096)
if ($report.Count -ne 4 -or ($report | Where-Object Number -eq 1)) {
    throw 'Preflight reported an internal non-USB disk.'
}
$ready = @($report | Where-Object Available)
if ($ready.Count -ne 1 -or $ready[0].Number -ne 4) { throw 'Preflight offered an ineligible USB disk.' }
if (($report | Where-Object Number -eq 3).Status -notmatch 'read-only') {
    throw 'Preflight did not explain the read-only device.'
}
$tooSmall = @(Get-UsbAvailability -Disks $mounted -StartupDisk 0 -ImageSize 5000000000 | Where-Object Number -eq 4)
if ($tooSmall[0].Available -or $tooSmall[0].Status -notmatch 'does not fit') {
    throw 'Preflight failed to check image size.'
}

$script:readyScanCount = 0
function Get-Disk {
    $script:readyScanCount++
    if ($script:readyScanCount -ge 2) { $mounted[4] }
}
try {
    $delayed = @(Wait-UsbAvailability -StartupDisk 0 -ImageSize 4096 -WaitSeconds 3)
    if ($script:readyScanCount -ne 2 -or $delayed.Count -ne 1 -or -not $delayed[0].Available) {
        throw 'The preflight did not wait for the delayed USB disk.'
    }
} finally {
    Remove-Item Function:Get-Disk
}
Write-Host 'PASS Windows USB preflight reports policy and size checks without opening raw disks.'

$volumePath = '\\?\Volume{a66babec-309d-11e9-971d-806e6f6e6963}\'
$paths = @(Get-UsbVolumePaths ([pscustomobject]@{AccessPaths = @($volumePath, 'X:\'); DriveLetter = 'X'}))
if ($paths.Count -ne 1 -or $paths[0] -cne $volumePath.TrimEnd('\')) {
    throw 'The volume-lock path was not normalized correctly.'
}

Add-Type -LiteralPath "$PSScriptRoot/../usb/Windows-Recovery-Disk.cs"
