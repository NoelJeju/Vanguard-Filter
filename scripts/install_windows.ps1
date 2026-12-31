#Requires -RunAsAdministrator
<#
.SYNOPSIS
  Installs the filter service so it starts at boot, runs as SYSTEM, and can't be stopped or edited by a standard user.
#>
param(
  [string]$InstallDir = "$env:ProgramFiles\LocalContentFilter",
  [string]$DataDir    = "$env:ProgramData\LocalContentFilter"
)
$ErrorActionPreference = "Stop"
$src = Split-Path -Parent $PSScriptRoot

New-Item -ItemType Directory -Force -Path $InstallDir, $DataDir | Out-Null
# Stop the separate guard while its files are being upgraded.
$operaGuardPresent = [bool](Get-ScheduledTask -TaskName 'VanguardOperaSettingsGuard' -ErrorAction SilentlyContinue)
try {
if ($operaGuardPresent) { Stop-ScheduledTask -TaskName 'VanguardOperaSettingsGuard' -ErrorAction SilentlyContinue }
# Stop old service before upgrading its Python code; preserve user settings in ProgramData.
Disable-ScheduledTask -TaskName 'VanguardHealthWatchdog' -ErrorAction SilentlyContinue | Out-Null
Stop-ScheduledTask -TaskName 'VanguardHealthWatchdog' -ErrorAction SilentlyContinue
Disable-ScheduledTask -TaskName 'VanguardMediaWatchdog' -ErrorAction SilentlyContinue | Out-Null
Stop-ScheduledTask -TaskName 'VanguardMediaWatchdog' -ErrorAction SilentlyContinue
Disable-ScheduledTask -TaskName 'VanguardFiltering' -ErrorAction SilentlyContinue | Out-Null
Stop-ScheduledTask -TaskName 'VanguardFiltering' -ErrorAction SilentlyContinue
Stop-ScheduledTask -TaskName 'LocalContentFilter' -ErrorAction SilentlyContinue
. (Join-Path $PSScriptRoot 'stop_filter_processes.ps1')
Stop-VanguardFilterProcesses -InstallDir $InstallDir
Stop-VanguardFilterProcesses -InstallDir $InstallDir -Media
Start-Sleep -Seconds 2
robocopy $src $InstallDir /E /XD .venv .media-venv data tests node_modules __pycache__ .git /NFL /NDL /NJH /NJS | Out-Null
if ($LASTEXITCODE -ge 8) { throw "Copy failed (robocopy exit code $LASTEXITCODE)" }

$py = Join-Path $InstallDir ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { py -3 -m venv (Join-Path $InstallDir ".venv") }
if (-not (Test-Path $py)) { throw 'Python virtual environment creation failed.' }
& $py -m pip install --only-binary=:all: -r (Join-Path $InstallDir "requirements-control.txt")
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed. Fix the error above and rerun this installer.' }

# Standard users may run the code but not change it; only SYSTEM/Administrators can touch settings and the PIN.
icacls $InstallDir /inheritance:r /grant:r "SYSTEM:(OI)(CI)F" "Administrators:(OI)(CI)F" "Users:(OI)(CI)RX" | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Failed to protect the installation.' }
icacls $DataDir    /inheritance:r /grant:r "SYSTEM:(OI)(CI)F" "Administrators:(OI)(CI)F" | Out-Null

if ($LASTEXITCODE -ne 0) { throw 'Failed to protect the data directory.' }
$mediaPy = Join-Path $InstallDir '.media-venv\Scripts\python.exe'
if (-not (Test-Path $mediaPy)) { & $py -m venv (Join-Path $InstallDir '.media-venv') }
& $mediaPy -m pip install --only-binary=:all: -r (Join-Path $InstallDir 'requirements-media.txt')
if ($LASTEXITCODE -ne 0) { throw 'Media runtime installation failed.' }

# Only reuse an account whose SID was recorded by this installation.
$name = 'VanguardMediaWorker'
$sidFile = Join-Path $DataDir 'worker.sid'
$user = Get-LocalUser -Name $name -ErrorAction SilentlyContinue
if ($user) {
    if (-not (Test-Path $sidFile) -or (Get-Content $sidFile -Raw).Trim() -ne $user.SID.Value) {
        throw 'The existing worker account does not belong to this installation.'
    }
} else {
    $password = ConvertTo-SecureString (([guid]::NewGuid().ToString('N')) + 'aA1!') -AsPlainText -Force
    $user = New-LocalUser -Name $name -Password $password -PasswordNeverExpires -UserMayNotChangePassword -Description 'Vanguard restricted media worker'
    Set-Content -LiteralPath $sidFile -Value $user.SID.Value -Encoding ascii
}
$admins = Get-LocalGroupMember -SID 'S-1-5-32-544'
if ($admins.SID.Value -contains $user.SID.Value) { throw 'Worker account must be a standard user.' }
$policyDir = Join-Path $DataDir 'media-policy'
New-Item -ItemType Directory -Force -Path $policyDir | Out-Null
icacls $policyDir /grant:r ("*" + $user.SID.Value + ':(OI)(CI)RX') | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Media policy ACL failed.' }
$env:LCF_DATA_DIR = $DataDir
Push-Location $InstallDir
try {
    & $py -m lcf.security
    if ($LASTEXITCODE -ne 0) { throw 'Owner PIN setup failed.' }
} finally { Pop-Location }

# Redirect output to a log file -- without this, a crash or startup failure is invisible
# (Task Scheduler shows "Running" even if the process silently failed inside).
$logFile = Join-Path $DataDir "service.log"
$cmdArgs = "/c set `"LCF_DATA_DIR=$DataDir`" && `"$py`" -m lcf --installed >> `"$logFile`" 2>&1"
$action    = New-ScheduledTaskAction -Execute "cmd.exe" -Argument $cmdArgs -WorkingDirectory $InstallDir
$atBoot    = New-ScheduledTaskTrigger -AtStartup
$watchdog  = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5)
$principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
$settings  = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) `
             -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable `
             -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
# Traverse the protected tree and inspect/close enrolled cross-user processes.
$controlPrincipal = New-ScheduledTaskPrincipal -UserId SYSTEM -LogonType ServiceAccount -RunLevel Highest -RequiredPrivilege SeChangeNotifyPrivilege,SeDebugPrivilege
Register-ScheduledTask -TaskName "LocalContentFilter" -Action $action -Trigger @($atBoot, $watchdog) `
  -Principal $controlPrincipal -Settings $settings -Force | Out-Null
$scheduler = New-Object -ComObject 'Schedule.Service'
$scheduler.Connect()
$taskRoot = $scheduler.GetFolder('\')
function Protect-VanguardTask([string]$TaskName) {
    # Keep task management available to the owner through elevated administrators.
    $taskRoot.GetTask($TaskName).SetSecurityDescriptor('O:BAD:P(A;;FA;;;SY)(A;;FA;;;BA)', 0x10)
}
Protect-VanguardTask 'LocalContentFilter'
Start-ScheduledTask -TaskName "LocalContentFilter"

$mediaPrincipal = New-ScheduledTaskPrincipal -UserId "$env:COMPUTERNAME\$name" -LogonType S4U -RunLevel Limited -RequiredPrivilege SeChangeNotifyPrivilege
$policyPath = Join-Path $policyDir 'settings.json'
$mediaAction = New-ScheduledTaskAction -Execute $mediaPy -Argument ('-m lcf.filter_app --worker-sid ' + $user.SID.Value + ' --verify-model --policy "' + $policyPath + '"') -WorkingDirectory $InstallDir
Register-ScheduledTask -TaskName 'VanguardFiltering' -Action $mediaAction -Trigger @($atBoot, $watchdog) -Principal $mediaPrincipal -Settings $settings -Force | Out-Null
Protect-VanguardTask 'VanguardFiltering'
Start-ScheduledTask -TaskName 'VanguardFiltering'

# Continuous health watchdog, with boot and periodic fallback triggers.
$checkScript = Join-Path $InstallDir 'scripts\watchdog.ps1'
$checkAction = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument ('-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + $checkScript + '"')
$checkTrigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 1)
$checkSettings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName 'VanguardHealthWatchdog' -Action $checkAction -Trigger @($atBoot, $checkTrigger) -Principal $principal -Settings $checkSettings -Force | Out-Null
Protect-VanguardTask 'VanguardHealthWatchdog'
Start-ScheduledTask -TaskName 'VanguardHealthWatchdog'


$mediaCheck = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument ($checkAction.Arguments + ' -Media')
Register-ScheduledTask -TaskName 'VanguardMediaWatchdog' -Action $mediaCheck -Trigger @($atBoot,$checkTrigger) -Principal $principal -Settings $checkSettings -Force | Out-Null
Protect-VanguardTask 'VanguardMediaWatchdog'
Start-ScheduledTask -TaskName 'VanguardMediaWatchdog'

# Confirm the service actually came up running THIS install's code, not a stale process
# left over from before (see the Stop-ScheduledTask step above for why that could happen).
$expectedVersion = (Select-String -Path (Join-Path $InstallDir "lcf\config.py") -Pattern 'APP_VERSION = "([^"]+)"').Matches[0].Groups[1].Value
. $checkScript -FunctionsOnly
Start-Sleep -Seconds 3
$ok = $false
for ($i = 0; $i -lt 60; $i++) {
  try {
    $health = Invoke-RestMethod -Uri "http://127.0.0.1:8765/health" -TimeoutSec 3
    $mediaHealth = Get-VanguardMediaHealth
    if ($mediaHealth.ok -eq $true -and $mediaHealth.classifier -eq 'nudenet' -and $health.ok -eq $true -and $health.version -eq $expectedVersion) { $ok = $true; break }
    Write-Warning "Service responded with version $($health.version), expected $expectedVersion -- still starting up, retrying..."
  } catch { }
  Start-Sleep -Seconds 2
}

Write-Host ""
if ($ok) {
  # Worker startup verifies the packaged icon with NudeNet before reporting healthy.
  Push-Location $InstallDir
  try {
      & $py -m scripts.verify_service_boundary
      if ($LASTEXITCODE -ne 0) { throw 'Live process or scheduled task boundary verification failed.' }
  } finally { Pop-Location }
  Write-Host 'Local image check passed.'
  Write-Host "Installed and confirmed running version $expectedVersion." -ForegroundColor Green
} else {
  Write-Warning "Could not confirm the service is running the new version ($expectedVersion). It may still be starting, or an old process may not have fully stopped."
  throw "Service health verification failed. Read $logFile and rerun the installer after fixing the error."
}
Write-Host "Open http://127.0.0.1:8765/ and sign in with your owner PIN."
Write-Host "After setup, follow START HERE.html to connect your browser."
Write-Host "Automatic recovery installed: VanguardHealthWatchdog checks health every 3 seconds (plus request time)."
Write-Host "If the dashboard won't load, check $logFile for the actual error."

 $action=New-ScheduledTaskAction -Execute $py -Argument ('"'+(Join-Path $InstallDir 'lcf\browser_catalog_updater.py')+'"')
 $principal=New-ScheduledTaskPrincipal -UserId SYSTEM -LogonType ServiceAccount -RunLevel Highest
 $taskSettings=New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 15) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 30) -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
 $triggers=@((New-ScheduledTaskTrigger -Daily -At '03:00'),(New-ScheduledTaskTrigger -Daily -At '15:00'),(New-ScheduledTaskTrigger -AtStartup))
 Register-ScheduledTask -TaskName 'VanguardBrowserCatalogUpdate' -Action $action -Principal $principal -Settings $taskSettings -Trigger $triggers -Force | Out-Null
 Start-ScheduledTask 'VanguardBrowserCatalogUpdate'

} finally {
 if ($operaGuardPresent) { Start-ScheduledTask -TaskName 'VanguardOperaSettingsGuard' }
}
