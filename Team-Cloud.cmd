@echo off
setlocal
cd /d "%~dp0"
set "mode="
if not "%~2"=="" exit /b 2
if "%~1"=="" set "mode=Setup"
if /I "%~1"=="setup" set "mode=Setup"
if /I "%~1"=="backup" set "mode=Backup"
if /I "%~1"=="documents" set "mode=Documents"
if /I "%~1"=="bot" set "mode=Bot"
if /I "%~1"=="check" set "mode=Check"
if /I "%~1"=="local" set "mode=Local"
if /I "%~1"=="status" set "mode=Status"
if /I "%~1"=="pause" set "mode=Pause"
if not defined mode (
  echo Usage: Team-Cloud.cmd [setup, check, documents, backup, bot, local, status, pause]
  exit /b 2
)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0ops\windows\install.ps1" -TeamCloud -TeamAction %mode%
set "rc=%ERRORLEVEL%"
if "%rc%"=="1" if /I not "%mode%"=="Check" pause
exit /b %rc%
