@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if not "%~2"=="" exit /b 2
set "mode="
if /I "%~1"=="bootstrap" set "mode=-Bootstrap"
if not "%~1"=="" if not defined mode exit /b 2
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0ops\windows\team_update.ps1" %mode%
if errorlevel 1 (
  pause
  exit /b 1
)
exit /b 0
