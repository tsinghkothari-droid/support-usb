@echo off
powershell.exe -NoLogo -NoProfile -File "%~dp0Write-Windows-Recovery-USB.ps1" %*
set "support_exit=%errorlevel%"
pause
exit /b %support_exit%
