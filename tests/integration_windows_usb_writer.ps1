$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted') {
    throw 'Use a disposable GitHub-hosted Windows runner.'
}

. "$PSScriptRoot/../usb/Write-Windows-Recovery-USB.ps1"
Add-Type -LiteralPath "$PSScriptRoot/../usb/Windows-Recovery-Disk.cs"
$fixture = Join-Path $env:RUNNER_TEMP ('support-usb-write-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $fixture | Out-Null
$vhd = Join-Path $fixture 'fixture.vhd'
$diskpart = Join-Path $fixture 'diskpart.txt'
('create vdisk file="{0}" maximum=32 type=fixed' -f $vhd),
('select vdisk file="{0}"' -f $vhd), 'attach vdisk' | Set-Content -LiteralPath $diskpart -Encoding ASCII
try {
    & diskpart.exe /s $diskpart
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the test VHD.' }
    $image = Get-DiskImage -ImagePath $vhd
    $disk = $image | Get-Disk
    if (-not $image.Attached -or $disk.IsBoot -or $disk.IsSystem -or
        $disk.BusType -notin @('File Backed Virtual', 'Virtual')) {
        throw 'Windows did not attach a disposable test disk.'
    }
    if (@(Get-WritableUsbDisks @($disk) -1).Count) { throw 'A virtual disk is eligible for production writing.' }
    Initialize-Disk -Number $disk.Number -PartitionStyle GPT
    $partition = New-Partition -DiskNumber $disk.Number -UseMaximumSize -AssignDriveLetter
    $partition | Format-Volume -FileSystem NTFS -NewFileSystemLabel SupportUsbTest -Confirm:$false | Out-Null
    $partition = Get-Partition -DiskNumber $disk.Number -PartitionNumber $partition.PartitionNumber
    $volume = @(Get-UsbVolumePaths @($partition))
    if ($volume.Count -ne 1) { throw 'Could not identify the disposable volume.' }

    $path = Join-Path $fixture 'fixture.iso'
    $payload = [byte[]]::new(128KB)
    $payload[0] = 42
    [IO.File]::WriteAllBytes($path, $payload)
    $source = [IO.File]::OpenRead($path)
    $lock = [SupportUsbWindowsDisk]::Open($volume[0])
    try {
        [SupportUsbWindowsDisk]::Lock($lock)
        [SupportUsbWindowsDisk]::Dismount($lock)
        $handle = [SupportUsbWindowsDisk]::Open($image.DevicePath)
        try {
            if ([SupportUsbWindowsDisk]::DeviceNumber($handle) -ne $disk.Number) {
                throw 'The raw fixture handle points to another disk.'
            }
            $stream = [IO.FileStream]::new($handle, [IO.FileAccess]::ReadWrite, 4096, $false)
            try {
                Write-RecoveryImage $source $stream $disk.Size $disk.LogicalSectorSize (Get-LimitedSha256 $source $source.Length)
                $stream.Position = $disk.Size - $disk.LogicalSectorSize
                $last = [byte[]]::new($disk.LogicalSectorSize)
                Read-DiskBytes $stream $last $last.Length
                if ($last | Where-Object { $_ -ne 0 }) { throw 'The backup GPT header was not removed.' }
            } finally {
                $stream.Dispose()
            }
        } finally {
            $handle.Dispose()
        }
    } finally {
        $lock.Dispose()
        $source.Dispose()
    }
    Write-Host 'PASS Windows raw write, volume lock, disk identity and read-back on the disposable VHD.'
} finally {
    if (Test-Path -LiteralPath $vhd) {
        Dismount-DiskImage -ImagePath $vhd -ErrorAction SilentlyContinue
    }
}
