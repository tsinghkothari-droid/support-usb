[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string] $OutputPath
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Get-CanonicalGuid([string] $Value) {
    $parsed = [Guid]::Empty
    if (-not [Guid]::TryParse($Value, [ref] $parsed) -or
        $parsed -eq [Guid]::Empty -or $parsed.ToString() -eq 'ffffffff-ffff-ffff-ffff-ffffffffffff') {
        throw 'Windows did not report a usable machine, disk, or partition UUID.'
    }
    return $parsed.ToString()
}

if ($env:SystemDrive -notmatch '^[a-zA-Z]:$') {
    throw 'Windows did not report a system drive.'
}
$volume = @(Get-Partition -DriveLetter ($env:SystemDrive[0]))
if ($volume.Count -ne 1 -or -not $volume[0].IsBoot) {
    throw 'Could not identify the partition for the running Windows installation.'
}
$disk = @(Get-Disk -Number $volume[0].DiskNumber)
if ($disk.Count -ne 1) {
    throw 'Could not identify exactly one Windows disk.'
}
$disk = $disk[0]
if ($disk.PartitionStyle -ne 'GPT' -or -not $disk.IsBoot -or -not $disk.IsSystem -or
    $disk.IsReadOnly -or $disk.IsOffline -or $disk.BusType -notin @('NVMe', 'SATA', 'ATA', 'SAS')) {
    throw 'Use the Linux live disk check for this layout. Windows capture requires one internal GPT boot and system disk.'
}
$serial = ([string] $disk.SerialNumber).Trim()
if (-not $serial -or $disk.Size -le 0) {
    throw 'Could not read the Windows disk serial number and capacity.'
}
$partitions = @(Get-Partition -DiskNumber $disk.Number)
if ($partitions.Count -lt 1) {
    throw 'Could not read the GPT partition list.'
}
$machine = Get-CimInstance -ClassName Win32_ComputerSystemProduct
$record = [ordered] @{
    version = 1
    source = 'windows'
    machine = Get-CanonicalGuid $machine.UUID
    disk = [ordered] @{
        serial = $serial
        size = [UInt64] $disk.Size
        partition_table = Get-CanonicalGuid $disk.Guid
        partitions = @($partitions | ForEach-Object { Get-CanonicalGuid $_.Guid } | Sort-Object)
    }
}

$path = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputPath)
$bytes = [Text.Encoding]::UTF8.GetBytes(($record | ConvertTo-Json -Depth 4) + "`n")
$output = [IO.File]::Open($path, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
try {
    $output.Write($bytes, 0, $bytes.Length)
} finally {
    $output.Dispose()
}
Write-Host "Saved $path. Keep the disk record private."
