@echo off
setlocal
goto :update
rem v3.2.6 resumes at byte 137 (LF) or 141 (CRLF) after replacing this script. Return without any retry.
exit /b %errorlevel%

:update
cd /d "%~dp0" || exit /b 1
if not "%~2"=="" exit /b 2
set "mode="
if /I "%~1"=="bootstrap" set "mode=-Bootstrap"
if not "%~1"=="" if not defined mode exit /b 2
(
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0ops\windows\team_update.ps1" %mode%
  if errorlevel 0 if not errorlevel 1 exit /b 0
  if errorlevel 4 if not errorlevel 5 exit /b 4
  exit /b 1
)
