[CmdletBinding(SupportsShouldProcess = $true, ConfirmImpact = 'High')]
param(
    [string] $SupportAccount,
    [string] $ControllerIp
)

function Get-SupportSshConfiguration {
    param([string] $Account, [string] $Address)
    if ($Account -cnotmatch '^[a-z][a-z0-9_-]{0,19}$') {
        throw 'Enter a standard local Windows username using lowercase letters, digits, underscores, or hyphens.'
    }
    $ip = $null
    if ($Address -notmatch '^[0-9a-fA-F:.]+$' -or
        -not [System.Net.IPAddress]::TryParse($Address, [ref] $ip) -or
        $ip.Equals([System.Net.IPAddress]::Any) -or $ip.Equals([System.Net.IPAddress]::IPv6Any)) {
        throw 'Enter one controller IPv4 or IPv6 address.'
    }
    @"
# Support USB key-only Windows OpenSSH
Port 22
AllowUsers $Account@$ip
AuthenticationMethods publickey
PubkeyAuthentication yes
PasswordAuthentication no
KbdInteractiveAuthentication no
AuthorizedKeysFile .ssh/authorized_keys
DisableForwarding yes
PermitTTY no
"@
}

function Assert-ProtectedSshPath {
    param([string] $Path)
    $file = Get-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    if (-not $file) { return }
    if ($file.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw "Review this linked OpenSSH path manually: $Path"
    }
    $systemAccounts = @('S-1-5-18', 'S-1-5-32-544')
    $acl = Get-Acl -LiteralPath $Path
    $sid = [System.Security.Principal.SecurityIdentifier]
    if ($acl.GetOwner($sid).Value -notin $systemAccounts) {
        throw "OpenSSH must own this path through Windows Administrators or SYSTEM: $Path"
    }
    $write = [System.Security.AccessControl.FileSystemRights]::Write -bor
             [System.Security.AccessControl.FileSystemRights]::Delete -bor
             [System.Security.AccessControl.FileSystemRights]::DeleteSubdirectoriesAndFiles -bor
             [System.Security.AccessControl.FileSystemRights]::ChangePermissions -bor
             [System.Security.AccessControl.FileSystemRights]::TakeOwnership
    foreach ($entry in $acl.GetAccessRules($true, $true, $sid)) {
        if ($entry.AccessControlType -eq 'Allow' -and $entry.IdentityReference.Value -notin $systemAccounts -and
            ($entry.FileSystemRights -band $write) -and
            -not ($entry.PropagationFlags -band [System.Security.AccessControl.PropagationFlags]::InheritOnly)) {
            throw "Review write access to the OpenSSH path before continuing: $Path"
        }
    }
}

if ($MyInvocation.InvocationName -eq '.') { return }

$ErrorActionPreference = 'Stop'
$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [System.Security.Principal.WindowsPrincipal]::new($identity)
if (-not $principal.IsInRole([System.Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Open Windows PowerShell as administrator and run this setup again.'
}
if (-not $SupportAccount) {
    $SupportAccount = Read-Host 'Enter the standard local Windows account for support'
}
if (-not $ControllerIp) {
    $saved = Join-Path $PSScriptRoot 'controller.ip'
    if (Test-Path -LiteralPath $saved -PathType Leaf) {
        $ControllerIp = (Get-Content -Raw -LiteralPath $saved).Trim()
    } else {
        $ControllerIp = Read-Host 'Enter the support controller IP address'
    }
}
$SupportAccount = $SupportAccount.ToLowerInvariant()
$configuration = Get-SupportSshConfiguration -Account $SupportAccount -Address $ControllerIp
$address = [System.Net.IPAddress]::Parse($ControllerIp).ToString()
$account = Get-LocalUser -Name $SupportAccount
if (-not $account.Enabled -or
    (Get-LocalGroupMember -SID 'S-1-5-32-544').SID.Value -contains $account.SID.Value) {
    throw 'Choose an enabled standard local Windows account.'
}
$profiles = Get-NetFirewallProfile -PolicyStore ActiveStore
if (($profiles | Where-Object Enabled -ne 'True') -or
    ($profiles | Where-Object { $_.Name -eq 'Private' -and $_.DefaultInboundAction -eq 'Allow' }) -or
    -not (Get-NetConnectionProfile | Where-Object NetworkCategory -eq 'Private')) {
    throw 'Connect to a trusted Private Windows network with its firewall enabled and inbound blocking.'
}

$binary = Join-Path $env:WINDIR 'System32\OpenSSH\sshd.exe'
$configPath = Join-Path $env:PROGRAMDATA 'ssh\sshd_config'
$defaultConfig = Join-Path $env:WINDIR 'System32\OpenSSH\sshd_config_default'
$guard = 'SupportUSB-SSH-Setup-Block'
$scoped = 'SupportUSB-SSH-Private'
$vendor = 'OpenSSH-Server-In-TCP'
$capability = 'OpenSSH.Server~~~~0.0.1.0'
$existing = Get-Service -Name sshd -ErrorAction SilentlyContinue
if ($existing) {
    $registration = Get-CimInstance Win32_Service -Filter "Name='sshd'"
    if ($registration.PathName.Trim('"') -ine $binary) {
        throw 'Windows already has a separate SSH service. Review it using WINDOWS.md.'
    }
}
Assert-ProtectedSshPath (Split-Path -Parent $configPath)
Assert-ProtectedSshPath $configPath

$isManaged = $false
if (Test-Path -LiteralPath $configPath -PathType Leaf) {
    $current = [IO.File]::ReadAllText($configPath).Trim()
    $isManaged = $current -ceq $configuration.Trim()
    if (-not $isManaged -and (-not (Test-Path -LiteralPath $defaultConfig -PathType Leaf) -or
        $current -cne [IO.File]::ReadAllText($defaultConfig).Trim())) {
        throw 'Windows already has a custom SSH configuration. Review the existing server using WINDOWS.md.'
    }
}
if ($existing -and $existing.Status -ne 'Stopped' -and -not $isManaged) {
    throw 'Windows already runs an SSH server. Review the existing server using WINDOWS.md.'
}
if (-not $isManaged -and (Get-NetTCPConnection -LocalPort 22 -State Listen -ErrorAction SilentlyContinue)) {
    throw 'A process is already listening on port 22.'
}
if (-not $PSCmdlet.ShouldProcess("SSH for $SupportAccount from $address",
                                 'Configure key-only OpenSSH with a Private firewall rule and start it at boot')) { return }

New-NetFirewallRule -Name $guard -DisplayName 'Support USB OpenSSH setup block' -Action Block `
    -Direction Inbound -Profile Any -Protocol TCP -LocalPort 22 | Out-Null
$guardActive = $false
$finished = $false
try {
    if ((Get-NetFirewallRule -PolicyStore ActiveStore -Name $guard).Enabled -ne 'True') {
        throw 'Windows did not apply the setup block.'
    }
    $guardActive = $true
    if ((Get-WindowsCapability -Online -Name $capability).State -ne 'Installed') {
        $install = Add-WindowsCapability -Online -Name $capability
        if ($install.RestartNeeded) {
            throw 'Windows requires a restart. Restart it, then run this setup again.'
        }
    }
    $service = Get-CimInstance Win32_Service -Filter "Name='sshd'"
    if (-not $service -or $service.PathName.Trim('"') -ine $binary) {
        throw 'Windows did not register its standard OpenSSH service.'
    }
    Set-Service -Name sshd -StartupType Manual
    Stop-Service -Name sshd
    if (-not (Test-Path -LiteralPath $configPath -PathType Leaf)) {
        # Let the Windows service create its normal directory, ACLs, and host keys behind the block.
        Start-Service -Name sshd
        Stop-Service -Name sshd
    }
    Assert-ProtectedSshPath (Split-Path -Parent $configPath)
    Assert-ProtectedSshPath $configPath
    $temporary = Join-Path (Split-Path -Parent $configPath) ('support-usb-' + [Guid]::NewGuid().ToString('N'))
    try {
        [IO.File]::WriteAllText($temporary, $configuration + "`r`n", [Text.Encoding]::ASCII)
        & $binary -t -f $temporary
        if ($LASTEXITCODE -ne 0) { throw 'OpenSSH did not accept the Support USB configuration.' }
        [IO.File]::Replace($temporary, $configPath, [NullString]::Value)
    } finally {
        if ([IO.File]::Exists($temporary)) { [IO.File]::Delete($temporary) }
    }

    Get-NetFirewallRule -Name $vendor -ErrorAction SilentlyContinue | Disable-NetFirewallRule
    if (Get-NetFirewallRule -PolicyStore ActiveStore -Name $vendor -ErrorAction SilentlyContinue |
        Where-Object Enabled -eq 'True') {
        throw 'Windows still applies the broad OpenSSH firewall rule.'
    }
    Get-NetFirewallRule -Name $scoped -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    New-NetFirewallRule -Name $scoped -DisplayName 'Support USB OpenSSH from controller' -Action Allow `
        -Direction Inbound -Profile Private -Program $binary -Service sshd -Protocol TCP `
        -LocalPort 22 -RemoteAddress $address | Out-Null
    if ((Get-NetFirewallRule -PolicyStore ActiveStore -Name $scoped).Enabled -ne 'True') {
        throw 'Windows did not apply the controller firewall rule.'
    }
    Start-Service -Name sshd
    Set-Service -Name sshd -StartupType Automatic
    $finished = $true
} finally {
    if ($guardActive -and -not $finished) {
        $failedService = Get-Service -Name sshd -ErrorAction SilentlyContinue
        if ($failedService) {
            Set-Service -Name sshd -StartupType Manual
            Stop-Service -Name sshd
        }
        Get-NetFirewallRule -Name $vendor -ErrorAction SilentlyContinue | Disable-NetFirewallRule
        Get-NetFirewallRule -Name $scoped -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    }
    Remove-NetFirewallRule -Name $guard
}
Write-Host 'OpenSSH is ready. Sign in to the support account and open Configure-Windows-Key.cmd.'
