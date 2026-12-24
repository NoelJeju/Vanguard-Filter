@echo off
setlocal
cd /d "%~dp0"
if not exist "scripts\easy_install.ps1" (
 echo Extract the entire ZIP first. Open the extracted vanguard-filter folder.
 pause
 exit /b 1
)
powershell.exe -NoProfile -Command "if (([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {exit 0} else {exit 1}"
if errorlevel 1 (
 set "VANGUARD_SETUP=%~f0"
 powershell.exe -NoProfile -Command "Start-Process -FilePath $env:VANGUARD_SETUP -Verb RunAs -ErrorAction Stop"
 if errorlevel 1 pause
 exit /b
)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\easy_install.ps1"
if errorlevel 1 (
 echo Setup did not finish. Read the message above before trying again.
) else (
 echo Open START HERE.html and finish steps 2 and 3.
)
pause
