$ErrorActionPreference = 'Stop'
. "$PSScriptRoot/../usb/Configure-Windows-Key.ps1"

$encoded = 'AAAAC3NzaC1lZDI1NTE5AAAAIHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4'
$key = "ssh-ed25519 $encoded controller"
$line = Get-ManagedKeyLine -Key $key -Address '192.168.1.40'
if ($line -cne ('restrict,from="192.168.1.40" ssh-ed25519 ' + $encoded + ' support-usb')) {
    throw 'Managed key does not restrict the controller source.'
}
$original = "# Another entry`r`n"
$added = Get-UpdatedAuthorizedKeys -Original $original -ManagedLine $line
if ($added -cne ($original + $line + "`r`n")) { throw 'Add changed an unrelated entry.' }
if ((Get-UpdatedAuthorizedKeys -Original $added -ManagedLine $line) -cne $added) {
    throw 'A second add duplicated the entry.'
}
if ((Get-UpdatedAuthorizedKeys -Original $added -ManagedLine $line -Remove) -cne $original) {
    throw 'Removal changed an unrelated entry.'
}
try {
    Get-UpdatedAuthorizedKeys -Original $key -ManagedLine $line
    throw 'The check failed to reject an existing grant for this key.'
} catch {
    if ($_.Exception.Message -notlike 'This controller key already*') { throw }
}
try {
    Get-ManagedKeyLine -Key $key -Address '192.168.1.0/24'
    throw 'The check failed to reject a subnet.'
} catch {
    if ($_.Exception.Message -notlike 'Enter one IPv4*') { throw }
}
