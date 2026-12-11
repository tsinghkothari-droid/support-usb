param(
    [string] $Iso,
    [string] $Checksums
)

function Get-WritableUsbDisks {
    param($Disks, [int] $StartupDisk)
    $Disks | Where-Object {
        $_.Number -ne $StartupDisk -and $_.BusType -eq 'USB' -and
        $_.IsBoot -eq $false -and $_.IsSystem -eq $false -and $_.IsReadOnly -eq $false -and
        $_.IsOffline -eq $false -and $_.Size -gt 0 -and $_.LogicalSectorSize -gt 0 -and
        $_.Path -and $_.UniqueId
    }
}

function Get-RecoveryDiskIdentity {
    param($Disk)
    @($Disk.Number, $Disk.Path, $Disk.UniqueId, $Disk.SerialNumber, $Disk.Size,
      $Disk.LogicalSectorSize, $Disk.BusType) | ConvertTo-Json -Compress
}

function Get-UsbVolumePaths {
    param($Partitions)
    foreach ($partition in $Partitions) {
        if ($partition.IsSystem -or $partition.IsBoot) {
            throw 'The selected disk contains a Windows startup partition.'
        }
        $guid = @($partition.AccessPaths | Where-Object { $_ -match '^\\\\\?\\Volume\{[0-9a-fA-F-]+\}\\$' })
        if ($guid.Count -gt 1) { throw 'The partition has an ambiguous volume path.' }
        if ($guid.Count -eq 1) {
            $guid[0].TrimEnd('\')
        } elseif ($partition.DriveLetter -match '^[A-Za-z]$') {
            '\\.\{0}:' -f $partition.DriveLetter
        } elseif ($partition.AccessPaths) {
            throw 'A mounted partition has no lockable Windows volume path.'
        }
    }
}

function Get-IsoChecksum {
    param([string] $Manifest, [string] $Name)
    $entries = @(foreach ($line in Get-Content -LiteralPath $Manifest) {
        if ($line -match '^([0-9a-fA-F]{64}) [ *](.+)$' -and $Matches[2] -ceq $Name) {
            $Matches[1].ToLowerInvariant()
        }
    })
    if ($entries.Count -ne 1) { throw "The checksum file must contain one entry for $Name." }
    $entries[0]
}

function Read-DiskBytes {
    param([IO.Stream] $Stream, [byte[]] $Buffer, [int] $Count)
    $read = 0
    while ($read -lt $Count) {
        $length = $Stream.Read($Buffer, $read, $Count - $read)
        if ($length -eq 0) { throw 'The disk or source file ended early.' }
        $read += $length
    }
}

function Get-LimitedSha256 {
    param([IO.Stream] $Stream, [long] $Bytes)
    $digest = [Security.Cryptography.IncrementalHash]::CreateHash([Security.Cryptography.HashAlgorithmName]::SHA256)
    $buffer = [byte[]]::new(4MB)
    try {
        $Stream.Position = 0
        while ($Bytes -gt 0) {
            $count = [int][Math]::Min($Bytes, $buffer.Length)
            Read-DiskBytes $Stream $buffer $count
            $digest.AppendData($buffer, 0, $count)
            $Bytes -= $count
        }
        [BitConverter]::ToString($digest.GetHashAndReset()).Replace('-', '').ToLowerInvariant()
    } finally {
        $digest.Dispose()
    }
}

function Write-RecoveryImage {
    param([IO.FileStream] $Image, [IO.FileStream] $Device, [long] $Size, [int] $SectorSize, [string] $Expected)

    $tail = $Size - $SectorSize
    $clearBackup = $false
    if ($Image.Length -le $tail) {
        $Device.Position = $tail
        $last = [byte[]]::new($SectorSize)
        Read-DiskBytes $Device $last $last.Length
        $clearBackup = [Text.Encoding]::ASCII.GetString($last, 0, 8) -ceq 'EFI PART'
    }

    $Image.Position = 0
    $Device.Position = 0
    $left = $Image.Length
    $buffer = [byte[]]::new(4MB)
    while ($left -gt 0) {
        $count = [int][Math]::Min($left, $buffer.Length)
        Read-DiskBytes $Image $buffer $count
        $Device.Write($buffer, 0, $count)
        $left -= $count
    }
    if ($clearBackup) {
        $Device.Position = $tail
        $Device.Write([byte[]]::new($SectorSize), 0, $SectorSize)
    }
    $Device.Flush($true)
    if ((Get-LimitedSha256 $Device $Image.Length) -cne $Expected) {
        throw 'Read-back verification failed. Rewrite the USB before use.'
    }
    if ($clearBackup) {
        $Device.Position = $tail
        Read-DiskBytes $Device $last $last.Length
        if ($last | Where-Object { $_ -ne 0 }) { throw 'The old backup partition table is still present.' }
    }
}

if ($MyInvocation.InvocationName -eq '.') { return }

$ErrorActionPreference = 'Stop'
$user = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $user.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run the Windows USB writer as administrator from the verified Support USB source folder.'
}
if (-not $Iso) { $Iso = (Read-Host 'Path to the verified recovery ISO').Trim('"') }
$source = (Resolve-Path -LiteralPath $Iso).ProviderPath
if (-not $Checksums) { $Checksums = Join-Path (Split-Path -Parent $source) 'SHA256SUMS' }
$expected = Get-IsoChecksum $Checksums (Split-Path -Leaf $source)
$startup = Get-Partition -DriveLetter $env:SystemDrive.Substring(0, 1)
if (-not $startup) { throw 'Could not identify the Windows startup disk.' }
$image = [IO.File]::Open($source, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::Read)
$locks = [Collections.Generic.List[Microsoft.Win32.SafeHandles.SafeFileHandle]]::new()
try {
    $image.Position = 16 * 2048
    $magic = [byte[]]::new(7)
    Read-DiskBytes $image $magic $magic.Length
    if ([BitConverter]::ToString($magic) -ne '01-43-44-30-30-31-01') { throw 'Select a recovery ISO file.' }
    Write-Host 'Checking the recovery image against SHA256SUMS.'
    if ((Get-LimitedSha256 $image $image.Length) -cne $expected) {
        throw 'The recovery ISO does not match its checksum.'
    }

    $eligible = @(Get-WritableUsbDisks (Get-Disk) $startup.DiskNumber)
    if (-not $eligible) { throw 'Windows found no eligible writable USB disk.' }
    foreach ($disk in $eligible) {
        Write-Host ('{0}  {1}  {2:N2} GB' -f $disk.Number, $disk.FriendlyName, ($disk.Size / 1e9))
    }
    $answer = Read-Host 'USB disk number to replace'
    if ($answer -notmatch '^\d{1,6}$') { throw 'Select a disk number from the USB list.' }
    $number = [int]$answer
    $selected = @($eligible | Where-Object Number -eq $number)
    if ($selected.Count -ne 1) { throw 'Select one disk from the USB list.' }
    $disk = $selected[0]
    $identity = Get-RecoveryDiskIdentity $disk
    $sectors = [int]$disk.LogicalSectorSize
    if ($sectors -lt 512 -or $image.Length -gt $disk.Size -or $image.Length % $sectors -or $disk.Size % $sectors) {
        throw 'The image does not fit the selected disk or its sector size.'
    }
    if ((Read-Host "Type ERASE $number to replace all data on $($disk.FriendlyName)") -cne "ERASE $number") {
        throw 'USB replacement was cancelled.'
    }

    $current = @(Get-WritableUsbDisks (Get-Disk -Number $number) $startup.DiskNumber)
    if ($current.Count -ne 1 -or (Get-RecoveryDiskIdentity $current[0]) -cne $identity) {
        throw 'The selected USB changed. Start again and confirm the current disk.'
    }
    Add-Type -LiteralPath (Join-Path $PSScriptRoot 'Windows-Recovery-Disk.cs')
    $handle = [SupportUsbWindowsDisk]::Open("\\.\PhysicalDrive$number")
    try {
        if ([SupportUsbWindowsDisk]::DeviceNumber($handle) -ne $number) {
            throw 'Windows opened a different disk.'
        }
        $partitions = @(Get-Partition | Where-Object DiskNumber -eq $number)
        foreach ($volume in Get-UsbVolumePaths $partitions) {
            $lock = [SupportUsbWindowsDisk]::Open($volume)
            $locks.Add($lock)
            [SupportUsbWindowsDisk]::Lock($lock)
        }
        $current = @(Get-WritableUsbDisks (Get-Disk -Number $number) $startup.DiskNumber)
        if ($current.Count -ne 1 -or (Get-RecoveryDiskIdentity $current[0]) -cne $identity) {
            throw 'The selected USB changed before writing.'
        }
        foreach ($lock in $locks) { [SupportUsbWindowsDisk]::Dismount($lock) }
        # Keep FileStream from reading beyond the disk when it reads the final sector.
        $device = [IO.FileStream]::new($handle, [IO.FileAccess]::ReadWrite, 1, $false)
        try {
            Write-Host 'Writing and verifying the USB. Keep it connected.'
            Write-RecoveryImage $image $device $disk.Size $sectors $expected
        } finally {
            $device.Dispose()
        }
    } finally {
        $handle.Dispose()
    }
} finally {
    foreach ($lock in $locks) { $lock.Dispose() }
    $image.Dispose()
}
Write-Host 'The recovery USB passed read-back verification. Use Safely Remove Hardware before unplugging it.'
