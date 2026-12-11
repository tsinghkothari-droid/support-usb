@echo off
powershell.exe -NoLogo -NoProfile -File "%~dp0Show-Windows-Connection.ps1" -NoPause
set "support_exit=%errorlevel%"
pause
exit /b %support_exit%
