$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted') {
    throw 'Use a disposable GitHub-hosted Windows runner.'
}

$openSsh = Join-Path $env:WINDIR 'System32\OpenSSH'
$server = Join-Path $openSsh 'sshd.exe'
$keyGen = Join-Path $openSsh 'ssh-keygen.exe'
if (-not (Test-Path -LiteralPath $server)) {
    throw 'The Windows Server runner does not have OpenSSH Server installed.'
}
$env:PATH = "$openSsh;$env:PATH"
$task = 'SupportUSB-OpenSSH-Test-' + [Guid]::NewGuid().ToString('N')
$fixture = Join-Path $env:RUNNER_TEMP $task
$port = 22222
$username = $env:USERNAME.ToLowerInvariant()
$config = Join-Path $fixture 'sshd_config'
$hostKey = Join-Path $fixture 'host_ed25519'
$identity = Join-Path $fixture 'controller_ed25519'
$authorized = Join-Path $fixture 'authorized_keys'
$trace = Join-Path $fixture 'sshd.log'

New-Item -ItemType Directory -Path $fixture | Out-Null
try {
    icacls.exe $fixture /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' | Out-Null
    & $keyGen -q -t ed25519 -N '' -f $hostKey
    & $keyGen -q -t ed25519 -N '' -f $identity
    . "$PSScriptRoot/../usb/Configure-Windows-Key.ps1"
    $key = Get-ManagedKeyLine -Key (Get-Content -Raw -LiteralPath "$identity.pub") -Address '127.0.0.1'
    $content = Get-UpdatedAuthorizedKeys -Original '' -ManagedLine $key
    [IO.File]::WriteAllText($authorized, $content, [Text.UTF8Encoding]::new($false))
    foreach ($path in @($hostKey, $authorized)) {
        # ssh-keygen grants the creating account explicit access to a new key.
        icacls.exe $path /reset | Out-Null
        icacls.exe $path /inheritance:r /grant:r '*S-1-5-18:F' '*S-1-5-32-544:F' | Out-Null
        icacls.exe $path /setowner '*S-1-5-32-544' | Out-Null
    }

    $hostPath = $hostKey.Replace('\', '/')
    $authorizedPath = $authorized.Replace('\', '/')
    . "$PSScriptRoot/../usb/Setup-Windows-OpenSSH.ps1"
    # Test the production policy with an isolated listener and disposable runner keys.
    $policy = Get-SupportSshConfiguration -Account $username -Address '127.0.0.1'
    $policy = $policy.Replace('Port 22', "Port $port").Replace(
        'AuthorizedKeysFile .ssh/authorized_keys', "AuthorizedKeysFile `"$authorizedPath`"")
    @"
$policy
ListenAddress 127.0.0.1
HostKey "$hostPath"
LogLevel VERBOSE
"@ | Set-Content -LiteralPath $config -Encoding ascii

    & $server -t -f $config
    $action = New-ScheduledTaskAction -Execute $server -Argument "-D -f `"$config`" -E `"$trace`"" -WorkingDirectory $fixture
    $principal = New-ScheduledTaskPrincipal -UserId SYSTEM -LogonType ServiceAccount
    $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes 3)
    Register-ScheduledTask -TaskName $task -Action $action -Principal $principal -Settings $settings | Out-Null
    Start-ScheduledTask -TaskName $task

    $deadline = [DateTime]::UtcNow.AddSeconds(30)
    do {
        $listener = @(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
        if ($listener.Count -gt 0) { break }
        Start-Sleep -Milliseconds 500
    } while ([DateTime]::UtcNow -lt $deadline)
    if ($listener.Count -ne 1 -or $listener[0].LocalAddress -ne '127.0.0.1') {
        throw 'The test SSH server did not bind only to loopback.'
    }
    python tests/integration_windows_ssh.py $port $username $identity $hostKey
    $wrongSource = Get-ManagedKeyLine -Key (Get-Content -Raw -LiteralPath "$identity.pub") -Address '127.0.0.2'
    [IO.File]::WriteAllText($authorized, $wrongSource + "`n", [Text.UTF8Encoding]::new($false))
    python tests/integration_windows_ssh.py $port $username $identity $hostKey --expect-denied
    $removed = Get-UpdatedAuthorizedKeys -Original $content -ManagedLine $key -Remove
    [IO.File]::WriteAllText($authorized, $removed, [Text.UTF8Encoding]::new($false))
    python tests/integration_windows_ssh.py $port $username $identity $hostKey --expect-denied
} catch {
    if (Test-Path -LiteralPath $trace) {
        Get-Content -LiteralPath $trace -Tail 30
    }
    throw
} finally {
    if (Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue) {
        Stop-ScheduledTask -TaskName $task
        Unregister-ScheduledTask -TaskName $task -Confirm:$false
    }
    Remove-Item -LiteralPath $fixture -Recurse -Force
}
