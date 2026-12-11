param(
    [string] $Iso,
    [string] $Checksums,
    [switch] $List,
    [ValidateRange(0, 2147483647)] [int] $WaitSeconds = 0
)

function Get-UsbDiskIssue {
    param($Disk, [int] $StartupDisk)
    if ($Disk.BusType -ne 'USB') { return 'The disk does not use USB.' }
    if ($Disk.Number -eq $StartupDisk -or $Disk.IsBoot -ne $false -or $Disk.IsSystem -ne $false) {
        return 'Windows could not exclude this disk from startup storage.'
    }
    if ($Disk.IsReadOnly -ne $false) { return 'Windows reports the disk as read-only or cannot confirm write access.' }
    if ($Disk.IsOffline -ne $false) { return 'Windows reports the disk as offline or cannot confirm that it is online.' }
    if ($Disk.Size -le 0 -or $Disk.LogicalSectorSize -le 0 -or -not $Disk.Path -or -not $Disk.UniqueId) {
        return 'Windows did not report a usable disk identity and capacity.'
    }
}

function Get-WritableUsbDisks {
    param($Disks, [int] $StartupDisk)
    $Disks | Where-Object { -not (Get-UsbDiskIssue $_ $StartupDisk) }
}

function Test-RecoveryImageFits {
    param([long] $ImageSize, [long] $DiskSize, [int] $SectorSize)
    $SectorSize -ge 512 -and $ImageSize -gt 0 -and $ImageSize -le $DiskSize -and
        $ImageSize % $SectorSize -eq 0 -and $DiskSize % $SectorSize -eq 0
}

function Get-UsbAvailability {
    param($Disks, [int] $StartupDisk, [nullable[long]] $ImageSize)
    foreach ($disk in $Disks) {
        if ($disk.BusType -ne 'USB') { continue }
        $issue = Get-UsbDiskIssue $disk $StartupDisk
        if (-not $issue -and $null -ne $ImageSize -and
            -not (Test-RecoveryImageFits $ImageSize $disk.Size $disk.LogicalSectorSize)) {
            $issue = 'The image does not fit the disk or its sector size.'
        }
        [pscustomobject]@{
            Number = $disk.Number
            Name = $disk.FriendlyName
            SizeGB = [Math]::Round($disk.Size / 1e9, 2)
            Available = -not $issue
            Status = if ($issue) { $issue } else { 'Available' }
        }
    }
}

function Wait-UsbAvailability {
    param([int] $StartupDisk, [nullable[long]] $ImageSize, [int] $WaitSeconds)
    $timer = [Diagnostics.Stopwatch]::StartNew()
    $waiting = $false
    while ($true) {
        $results = @(Get-UsbAvailability -Disks (Get-Disk) -StartupDisk $StartupDisk -ImageSize $ImageSize)
        $remaining = $WaitSeconds - $timer.Elapsed.TotalSeconds
        if (($results | Where-Object Available) -or $remaining -le 0) { return $results }
        if (-not $waiting) {
            Write-Host "Waiting up to $WaitSeconds seconds for a USB disk to become ready."
            $waiting = $true
        }
        Start-Sleep -Milliseconds ([int][Math]::Min(1000, $remaining * 1000))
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
if ($WaitSeconds -and -not $List) { throw 'Use -WaitSeconds with -List.' }
if ($List) {
    $startup = Get-Partition -DriveLetter $env:SystemDrive.Substring(0, 1)
    if (-not $startup) { throw 'Could not identify the Windows startup disk.' }
    $imageSize = $null
    if ($Iso) {
        $file = Get-Item -LiteralPath $Iso
        if ($file.PSIsContainer) { throw 'Select an ISO file for the size check.' }
        $imageSize = $file.Length
    }
    $results = @(Wait-UsbAvailability -StartupDisk $startup.DiskNumber -ImageSize $imageSize -WaitSeconds $WaitSeconds)
    if (-not $results) {
        Write-Host 'No external USB disk was detected. Check the connection or try another USB port.'
        exit 1
    }
    $results | Format-Table Number, Name, SizeGB, Status -AutoSize -Wrap
    if (-not ($results | Where-Object Available)) { exit 1 }
    exit 0
}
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
    if (-not (Test-RecoveryImageFits $image.Length $disk.Size $sectors)) {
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
