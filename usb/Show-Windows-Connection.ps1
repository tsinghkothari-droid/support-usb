param(
    [switch] $NoPause,
    [string] $HostPublicKey = (Join-Path $env:ProgramData 'ssh\ssh_host_ed25519_key.pub')
)

function Get-ConnectionEndpoints {
    param($Listeners, $Adapters)
    foreach ($listener in $Listeners) {
        $binding = [System.Net.IPAddress]::Parse($listener.LocalAddress)
        $wildcard = $binding.Equals([System.Net.IPAddress]::Any) -or $binding.Equals([System.Net.IPAddress]::IPv6Any)
        foreach ($adapter in $Adapters) {
            $address = [System.Net.IPAddress]::Parse($adapter.IPAddress)
            if ([System.Net.IPAddress]::IsLoopback($address) -or $address.IsIPv6LinkLocal) { continue }
            if ($binding.Equals($address) -or ($wildcard -and $binding.AddressFamily -eq $address.AddressFamily)) {
                [PSCustomObject]@{
                    IPAddress = $adapter.IPAddress
                    Port = $listener.LocalPort
                    Interface = $adapter.InterfaceAlias
                }
            }
        }
    }
}

function Format-ConnectionCard {
    param($Endpoints, [string] $Username, [string] $Fingerprint)
    if ($Username -notmatch '^[A-Za-z_][A-Za-z0-9_.@\-]{0,63}$' -or
        $Fingerprint -cnotmatch '^SHA256:[A-Za-z0-9+/]{43}$') {
        return
    }
    $preferred = $Endpoints | Sort-Object -Property @{Expression = { $_.Port -ne 22 }}, Port |
        Select-Object -First 1
    $addresses = ($Endpoints | Where-Object { $_.Port -eq $preferred.Port } |
        Select-Object -ExpandProperty IPAddress -Unique) -join ' '
    [ordered]@{
        platform = 'windows'
        transport = 'ssh'
        addresses = $addresses
        port = [int] $preferred.Port
        username = $Username
        fingerprint = $Fingerprint
    } | ConvertTo-Json
}

if ($MyInvocation.InvocationName -eq '.') { return }

$ErrorActionPreference = 'Stop'
$service = Get-CimInstance Win32_Service -Filter "Name='sshd'"
if (-not $service -or $service.State -ne 'Running' -or $service.ProcessId -eq 0) {
    throw 'OpenSSH Server is not running. Follow WINDOWS.md. This script makes no system changes.'
}
$listeners = @(Get-NetTCPConnection -OwningProcess $service.ProcessId -State Listen -ErrorAction SilentlyContinue)
$adapters = @(Get-NetIPAddress -AddressState Preferred)
$endpoints = @(Get-ConnectionEndpoints -Listeners $listeners -Adapters $adapters |
    Sort-Object IPAddress, Port -Unique)
if ($endpoints.Count -eq 0) {
    throw 'The SSH service has no listener on a usable network address. Check its ListenAddress and your network connection.'
}
if (-not (Test-Path -LiteralPath $HostPublicKey -PathType Leaf)) {
    throw 'The public host key file is missing. Use -HostPublicKey to specify the configured Ed25519 .pub file.'
}
Write-Host 'Compare this fingerprint in the owner console:'
$keyDetails = & ssh-keygen.exe -lf $HostPublicKey -E sha256
if ($LASTEXITCODE -ne 0) { throw 'Could not read the public host-key fingerprint.' }
$keyDetails | Write-Host
$endpoints | Format-Table -AutoSize | Out-Host
$fingerprint = [regex]::Match(($keyDetails -join ' '), 'SHA256:[A-Za-z0-9+/]{43}').Value
$card = Format-ConnectionCard -Endpoints $endpoints -Username $env:USERNAME -Fingerprint $fingerprint
if ($card) {
    Write-Host 'Copy this JSON into Use a connection card in the owner console:'
    Write-Host $card
}
Write-Host 'Choose platform: Windows; connection: Existing SSH server; your configured username and SSH port.'
Write-Host 'Only the existing SSH configuration determines who can log in. See WINDOWS.md for key setup and removal.'
if (-not $NoPause) { Read-Host 'Press Enter to close' | Out-Null }
