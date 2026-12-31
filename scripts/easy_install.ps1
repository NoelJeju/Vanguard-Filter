#Requires -RunAsAdministrator
$ErrorActionPreference = 'Stop'
$source = Split-Path -Parent $PSScriptRoot
Write-Host 'Vanguard Filter 0.4.0 | Windows setup' -ForegroundColor Cyan
Write-Host 'Setup may install Python and the Microsoft Visual C++ x64 runtime using winget.'
Write-Host 'Save work and close browsers. Setup downloads dependencies, starts recovery'
Write-Host 'and schedules browser list checks. It restricts private and guest browsing'
Write-Host 'and adding Edge profiles for all users. Only proceed with owner permission.'
if ((Read-Host 'Type YES to install or upgrade') -ne 'YES') { exit 2 }
function Test-VanguardPython {
    if (-not (Get-Command py.exe -ErrorAction SilentlyContinue)) { return $false }
    & py.exe -3 -c "import sys;sys.exit(0 if sys.version_info >= (3,10) and sys.maxsize > 2**32 else 1)" 2>$null
    return ($LASTEXITCODE -eq 0)
}
$existingPython = Join-Path $env:ProgramFiles 'LocalContentFilter\.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $existingPython) -and -not (Test-VanguardPython)) {
  Write-Host 'Python 3 is required. Attempting installation with Windows Package Manager (winget)...' -ForegroundColor Yellow
  if (-not (Get-Command winget -ErrorAction SilentlyContinue)) { throw 'Python is missing and winget is unavailable. Install Python 3.12 from python.org, then run this installer again.' }
  winget install --id Python.Python.3.12 --exact --scope machine --source winget --accept-source-agreements --accept-package-agreements
  if ($LASTEXITCODE -ne 0) { throw 'Python setup failed. Install Python 3.12 from python.org, then retry.' }
  # Refresh path since the installer is running in the same shell.
  $env:PATH = [Environment]::GetEnvironmentVariable('PATH','Machine') + ';' + [Environment]::GetEnvironmentVariable('PATH','User')
}
if (-not (Test-Path -LiteralPath $existingPython) -and -not (Test-VanguardPython)) {
  throw 'A working 64-bit Python 3.10+ launcher was not found. Restart Windows and run INSTALL_VANGUARD.cmd again.'
}
function Test-VanguardRuntime {
    $check = @"
import ctypes, sys
try:
    ctypes.WinDLL('msvcp140.dll')
    ctypes.WinDLL('vcruntime140_1.dll')
except OSError:
    sys.exit(1)
"@
    if (Test-Path -LiteralPath $existingPython) {
        & $existingPython -I -c $check
    } else {
        & py.exe -3 -I -c $check
    }
    return ($LASTEXITCODE -eq 0)
}
if (-not (Test-VanguardRuntime)) {
    Write-Host 'Microsoft Visual C++ x64 runtime required. Checking Windows Package Manager...'
    if (Get-Command winget.exe -ErrorAction SilentlyContinue) {
        winget.exe install --id Microsoft.VCRedist.2015+.x64 --exact --source winget --accept-package-agreements --accept-source-agreements
    }
    if (-not (Test-VanguardRuntime)) {
        throw 'Install the Microsoft Visual C++ x64 runtime from https://aka.ms/vc14/vc_redist.x64.exe and restart Windows before retrying.'
    }
}
& (Join-Path $PSScriptRoot 'install_windows.ps1')
if ($LASTEXITCODE -and $LASTEXITCODE -ne 0) { throw 'Vanguard installation failed.' }
& (Join-Path $PSScriptRoot 'private_window_policies.ps1')
Write-Host ''

Write-Host 'Windows companion verified. Complete the browser step in START HERE.html.' -ForegroundColor Green
Write-Host 'Open http://127.0.0.1:8765/ in your regular browser to sign in with your owner PIN.'
Write-Host 'Keep your existing PIN when upgrading.'
