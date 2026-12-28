@echo off
setlocal
cd /d "%~dp0"
set "mode=Setup"
if /I "%~1"=="check" set "mode=Check"
if /I "%~1"=="local" set "mode=Local"
if /I "%~1"=="status" set "mode=Status"
if /I "%~1"=="pause" set "mode=Pause"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0ops\windows\install.ps1" -TeamCloud -TeamAction %mode%
set "rc=%ERRORLEVEL%"
if "%rc%"=="1" if /I not "%mode%"=="Check" pause
exit /b %rc%
