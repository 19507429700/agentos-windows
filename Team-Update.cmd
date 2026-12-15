@echo off
setlocal
cd /d "%~dp0" || exit /b 1
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0ops\windows\team_update.ps1"
if errorlevel 1 (
  pause
  exit /b 1
)
exit /b 0
