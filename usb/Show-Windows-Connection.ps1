$ErrorActionPreference = 'Stop'
$service = Get-Service -Name sshd -ErrorAction SilentlyContinue
if (-not $service -or $service.Status -ne 'Running') {
    throw 'OpenSSH Server is not running. Follow WINDOWS.md. This script makes no system changes.'
}
$hostKey = Join-Path $env:ProgramData 'ssh\ssh_host_ed25519_key.pub'
if (-not (Test-Path -LiteralPath $hostKey)) { throw 'The Ed25519 public host key was not found.' }
Write-Host 'Compare this fingerprint in the owner console:'
& ssh-keygen.exe -lf $hostKey -E sha256
if ($LASTEXITCODE -ne 0) { throw 'Could not read the public host-key fingerprint.' }
Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -ne '127.0.0.1' } | Select-Object InterfaceAlias,IPAddress
Write-Host 'Choose platform: Windows; connection: Existing SSH server; your configured username and SSH port.'
Write-Host 'Only the existing SSH configuration determines who can log in. See WINDOWS.md for key setup and removal.'
Read-Host 'Press Enter to close'
