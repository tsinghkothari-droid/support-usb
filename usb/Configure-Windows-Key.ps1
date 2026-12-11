[CmdletBinding(SupportsShouldProcess = $true, ConfirmImpact = 'High')]
param(
    [string] $ControllerIp,
    [string] $PublicKey = (Join-Path $PSScriptRoot 'controller.pub'),
    [switch] $Remove
)

function Get-ManagedKeyLine {
    param([string] $Key, [string] $Address)

    $parsed = $null
    if ($Address -notmatch '^[0-9a-fA-F:.]+$' -or
        -not [System.Net.IPAddress]::TryParse($Address, [ref] $parsed)) {
        throw 'Enter one IPv4 or IPv6 address for the support controller.'
    }
    if ($parsed.Equals([System.Net.IPAddress]::Any) -or
        $parsed.Equals([System.Net.IPAddress]::IPv6Any)) {
        throw 'Enter the controller address.'
    }
    $match = [regex]::Match($Key.Trim(), '\Assh-ed25519 ([A-Za-z0-9+/]{68})(?:[ \t]+[^\r\n]*)?\z')
    if (-not $match.Success) {
        throw 'Select the Ed25519 controller.pub file from the exported support folder.'
    }
    $encoded = $match.Groups[1].Value
    $raw = [Convert]::FromBase64String($encoded)
    $header = [Convert]::ToBase64String($raw, 0, 18)
    if ($header -cne 'AAAAC3NzaC1lZDI1NTE5AAAA' -or $raw[18] -ne 32) {
        throw 'The controller public key has an invalid Ed25519 header.'
    }

    'restrict,from="{0}" ssh-ed25519 {1} support-usb' -f $parsed.ToString(), $encoded
}

function Get-UpdatedAuthorizedKeys {
    param([string] $Original, [string] $ManagedLine, [switch] $Remove)

    $linePattern = '(?m)^' + [regex]::Escape($ManagedLine) + '(?:\r?\n|\z)'
    if ($Remove) {
        return [regex]::Replace($Original, $linePattern, '')
    }
    if ([regex]::IsMatch($Original, $linePattern)) {
        return $Original
    }
    $key = $ManagedLine.Split(' ')[2]
    if ([regex]::IsMatch($Original, '(?:^|[ \t])' + [regex]::Escape($key) + '(?=\s|\z)')) {
        throw 'This controller key already has a different entry. Review that entry before adding access.'
    }
    $newline = if ($Original.Contains("`r`n")) { "`r`n" } else { "`n" }
    $separator = if ($Original.Length -gt 0 -and -not $Original.EndsWith("`n")) { $newline } else { '' }
    $Original + $separator + $ManagedLine + $newline
}

if ($MyInvocation.InvocationName -eq '.') { return }

$ErrorActionPreference = 'Stop'
$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
$administrator = 'S-1-5-32-544'
if ($identity.Groups.Value -contains $administrator -or
    -not (Get-LocalUser -SID $identity.User -ErrorAction SilentlyContinue)) {
    throw 'Sign in to a standard local Windows account before you run this setup.'
}
$profilePath = [Environment]::GetFolderPath('UserProfile')
if (-not $profilePath) {
    throw 'Windows could not find the current account profile.'
}
$sshDir = Join-Path $profilePath '.ssh'
$authorized = Join-Path $sshDir 'authorized_keys'
foreach ($path in @($profilePath, $sshDir, $authorized)) {
    $item = Get-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue
    if ($item -and ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "Review the linked path manually: $path"
    }
}

if (-not $ControllerIp) {
    $savedAddress = Join-Path $PSScriptRoot 'controller.ip'
    if (Test-Path -LiteralPath $savedAddress -PathType Leaf) {
        $ControllerIp = [IO.File]::ReadAllText($savedAddress).Trim()
    } else {
        $ControllerIp = Read-Host 'Enter the support controller IP address'
    }
}
$line = Get-ManagedKeyLine -Key ([IO.File]::ReadAllText($PublicKey)) -Address $ControllerIp
$present = Test-Path -LiteralPath $authorized
$encoding = [Text.UTF8Encoding]::new($false, $true)
$original = if ($present) { $encoding.GetString([IO.File]::ReadAllBytes($authorized)) } else { '' }
if ($original.StartsWith([string][char]0xFEFF)) {
    throw 'Review the existing authorized_keys encoding before editing it.'
}
$updated = Get-UpdatedAuthorizedKeys -Original $original -ManagedLine $line -Remove:$Remove
if ($updated -ceq $original) {
    Write-Host 'No change needed.'
    return
}
$operation = if ($Remove) { 'Remove the Support USB controller key' } else { 'Authorize the controller from this IP' }
if (-not $PSCmdlet.ShouldProcess("$($identity.Name) via $ControllerIp", $operation)) { return }

New-Item -ItemType Directory -Force -Path $sshDir | Out-Null
$temporary = Join-Path $sshDir ('.support-usb-' + [Guid]::NewGuid().ToString('N'))
try {
    [IO.File]::WriteAllText($temporary, $updated, $encoding)
    if ($present) {
        if ($encoding.GetString([IO.File]::ReadAllBytes($authorized)) -cne $original) {
            throw 'The key file changed during setup. Run this command again.'
        }
        [IO.File]::Replace($temporary, $authorized, [NullString]::Value)
    } else {
        [IO.File]::Move($temporary, $authorized)
    }
} finally {
    if ([IO.File]::Exists($temporary)) { [IO.File]::Delete($temporary) }
}
if ($Remove) {
    Write-Host 'The Support USB controller key was removed.'
} else {
    Write-Host 'The Support USB controller key was authorized. Run Show-Windows-Connection.cmd to compare the host fingerprint.'
}
