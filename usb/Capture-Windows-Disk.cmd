@echo off
powershell.exe -NoProfile -File "%~dp0Capture-Windows-Disk.ps1" -OutputPath "%~dp0windows-disk.json"
set "support_usb_capture_result=%ERRORLEVEL%"
pause
exit /b %support_usb_capture_result%
