Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$env:SUPPORT_USB_TEST_DISK_BUS = 'NVMe'

function Get-Partition {
    param($DriveLetter, $DiskNumber)
    if ($PSBoundParameters.ContainsKey('DriveLetter')) {
        if ($DriveLetter -ne $env:SystemDrive[0]) { throw 'Wrong drive selected.' }
        return [PSCustomObject] @{ DiskNumber = 7; IsBoot = $true }
    }
    if ($DiskNumber -ne 7) { throw 'Wrong disk selected.' }
    return [PSCustomObject] @{ Guid = '{68D20702-0FA1-4284-BE6E-B53C3690EC88}' }
}

function Get-Disk {
    param($Number)
    if ($Number -ne 7) { throw 'Wrong disk selected.' }
    return [PSCustomObject] @{
        Number = 7; PartitionStyle = 'GPT'; IsBoot = $true; IsSystem = $true
        IsReadOnly = $false; IsOffline = $false; BusType = $env:SUPPORT_USB_TEST_DISK_BUS
        SerialNumber = ' fixture-serial '; Size = 512000000000; Guid = '{7D940828-C5E1-4BD8-8676-B5F52487523D}'
    }
}

function Get-CimInstance {
    param($ClassName)
    if ($ClassName -ne 'Win32_ComputerSystemProduct') { throw 'Wrong computer identity API.' }
    return [PSCustomObject] @{ UUID = '12345678-1234-1234-1234-123456789ABC' }
}

$capture = Join-Path (Split-Path -Parent $PSScriptRoot) 'usb\Capture-Windows-Disk.ps1'
$output = Join-Path $env:RUNNER_TEMP ("windows-disk-" + [Guid]::NewGuid().ToString() + ".json")
& $capture -OutputPath $output
$record = Get-Content -LiteralPath $output -Raw | ConvertFrom-Json
if ($record.source -cne 'windows' -or $record.machine -cne '12345678-1234-1234-1234-123456789abc' -or
    $record.disk.serial -cne 'fixture-serial' -or $record.disk.size -ne 512000000000 -or
    $record.disk.partition_table -cne '7d940828-c5e1-4bd8-8676-b5f52487523d' -or
    $record.disk.partitions[0] -cne '68d20702-0fa1-4284-be6e-b53c3690ec88') {
    throw 'Windows capture produced a different record.'
}

$env:SUPPORT_USB_TEST_DISK_BUS = 'USB'
$blocked = "$output.blocked"
try {
    & $capture -OutputPath $blocked
    throw 'Unexpected success capturing a USB disk.'
} catch {
    if ($_.Exception.Message -notlike 'Use the Linux live disk check*') { throw }
}
if (Test-Path -LiteralPath $blocked) { throw 'Rejected disk still produced a record.' }
Write-Host 'PASS: Windows GPT identity capture and USB rejection'
