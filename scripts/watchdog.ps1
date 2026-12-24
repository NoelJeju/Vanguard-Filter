# Continuous independent watchdog. Run as SYSTEM via Task Scheduler.
param([switch]$FunctionsOnly)
$ErrorActionPreference = 'Stop'

function Get-RecoveryDecision {
  param([bool]$Healthy, [string]$TaskState, [int]$Failures, [double]$SecondsSinceRestart, [int]$Attempts)
  # Thirty seconds for startup; back off only after repeated unsuccessful restarts.
  $cooldown = [Math]::Min(120, 30 * [Math]::Pow(2, [Math]::Max(0, $Attempts - 1)))
  if ($Healthy) { return 'Healthy' }
  if ($SecondsSinceRestart -lt $cooldown) { return 'Wait' }
  if ($TaskState -eq 'Disabled') { return 'Wait' }
  if ($TaskState -eq 'Ready' -or $Failures -ge 3) { return 'Restart' }
  return 'Wait'
}
if ($FunctionsOnly) { return }
. (Join-Path $PSScriptRoot 'stop_filter_processes.ps1')
$installDir = Split-Path -Parent $PSScriptRoot

$data = Join-Path $env:ProgramData 'LocalContentFilter'
New-Item -ItemType Directory -Force $data | Out-Null
$log = Join-Path $data 'watchdog.log'
function Write-RecoveryLog([string]$Message) {
  try {
    if ((Test-Path $log) -and (Get-Item $log).Length -gt 2MB) {
      Move-Item -LiteralPath $log -Destination ($log + '.old') -Force
    }
    "$(Get-Date -Format o) $Message" | Add-Content -LiteralPath $log
  } catch { } # A log failure must not stop recovery.
}
$mutex = New-Object System.Threading.Mutex($false, 'Global\VanguardWatchdog')
$owned = $false
try {
  try { $owned = $mutex.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $owned = $true }
  if (-not $owned) { exit 0 }
  $clock = [Diagnostics.Stopwatch]::StartNew()
  $lastRestart = 0.0 # Give a service starting at boot thirty seconds to become ready.
  $failures = 0
  $attempts = 0
  Write-RecoveryLog 'Fast watchdog started (3-second polling, 2-second request timeout).'
  while ($true) {
    try {
      $task = Get-ScheduledTask -TaskName 'LocalContentFilter' -ErrorAction Stop
      $healthy = $false
      try {
        $r = Invoke-RestMethod -Uri 'http://127.0.0.1:8765/health' -TimeoutSec 2
        $healthy = ($r.ok -eq $true)
      } catch { }
      if ($healthy) { $failures = 0; $attempts = 0 } else { $failures++ }
      $decision = Get-RecoveryDecision -Healthy $healthy -TaskState ([string]$task.State) -Failures $failures -SecondsSinceRestart ($clock.Elapsed.TotalSeconds - $lastRestart) -Attempts $attempts
      if ($decision -eq 'Restart') {
        $lastRestart = $clock.Elapsed.TotalSeconds
        $attempts++
        Write-RecoveryLog "Health failed; restart attempt $attempts (task state $($task.State))."
        if ($task.State -eq 'Running') {
          Stop-ScheduledTask -TaskName 'LocalContentFilter'
          Start-Sleep -Seconds 1
        }
        # Task Scheduler can report Ready while orphaned Python children survive.
        Stop-VanguardFilterProcesses -InstallDir $installDir | ForEach-Object { Write-RecoveryLog $_ }
        Start-ScheduledTask -TaskName 'LocalContentFilter'
        $failures = 0
      }
    } catch {
      Write-RecoveryLog "Recovery error: $($_.Exception.Message)"
    }
    Start-Sleep -Seconds 3
  }
} finally {
  if ($owned) { $mutex.ReleaseMutex() }
  $mutex.Dispose()
}
