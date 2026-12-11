$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted') {
    throw 'Use a disposable GitHub-hosted Windows runner.'
}

$network = Get-NetConnectionProfile | Where-Object NetworkCategory -ne 'DomainAuthenticated' | Select-Object -First 1
if (-not $network) { throw 'The Windows fixture needs a non-domain network profile.' }
if ($network.NetworkCategory -ne 'Private') {
    Set-NetConnectionProfile -InterfaceIndex $network.InterfaceIndex -NetworkCategory Private
}
Set-NetFirewallProfile -Profile Private,Public,Domain -Enabled True
Set-NetFirewallProfile -Profile Private -DefaultInboundAction Block

$account = 'supportusb' + [Guid]::NewGuid().ToString('N').Substring(0, 8)
$password = ConvertTo-SecureString ([Guid]::NewGuid().ToString('N') + 'aA0!') -AsPlainText -Force
New-LocalUser -Name $account -Password $password | Out-Null
$controller = '192.0.2.40'
$ruleName = 'SupportUSB-SSH-Private'
try {
    Get-Service -Name sshd -ErrorAction SilentlyContinue | Stop-Service
    $setup = Join-Path $PSScriptRoot '../usb/Setup-Windows-OpenSSH.ps1'
    & $setup -SupportAccount $account -ControllerIp $controller -Confirm:$false
    & $setup -SupportAccount $account -ControllerIp $controller -Confirm:$false
    $rule = Get-NetFirewallRule -Name $ruleName -PolicyStore ActiveStore
    $addresses = @($rule | Get-NetFirewallAddressFilter | ForEach-Object RemoteAddress)
    $port = $rule | Get-NetFirewallPortFilter
    if ($rule.Enabled -ne 'True' -or $rule.Profile -ne 'Private' -or
        $addresses.Count -ne 1 -or $addresses[0] -notin @($controller, "$controller/32") -or
        $port.LocalPort -ne '22') {
        throw 'The effective Windows Firewall rule does not match the approved controller.'
    }
    $service = Get-CimInstance Win32_Service -Filter "Name='sshd'"
    if ($service.State -ne 'Running' -or $service.StartMode -ne 'Auto') {
        throw 'The setup did not start the native Windows OpenSSH service and enable it at boot.'
    }
    $temporaryRules = 'OpenSSH-Server-In-TCP', 'SupportUSB-SSH-Setup-Block'
    if (Get-NetFirewallRule -Name $temporaryRules -PolicyStore ActiveStore -ErrorAction SilentlyContinue |
        Where-Object Enabled -eq 'True') {
        throw 'An unexpected SSH setup rule remained active.'
    }
    Write-Host 'PASS native OpenSSH setup and repeat run with the approved Private firewall rule'
} finally {
    Get-Service -Name sshd -ErrorAction SilentlyContinue | Stop-Service
    Get-NetFirewallRule -Name $ruleName -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    Remove-LocalUser -Name $account
}
