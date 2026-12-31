# Continuous independent watchdog. Run as SYSTEM via Task Scheduler.
param([switch]$FunctionsOnly, [switch]$Media)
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
function Get-VanguardMediaHealth {
  $request = [System.Net.HttpWebRequest]::Create('http://127.0.0.1:8766/health')
  $request.Proxy = $null
  $request.AllowAutoRedirect = $false
  $request.Timeout = 2000
  $request.ReadWriteTimeout = 2000
  $response = $request.GetResponse()
  try {
    $length = $response.ContentLength
    if ([int]$response.StatusCode -ne 200 -or $length -lt 1 -or $length -gt 512) { throw 'Invalid media health response.' }
    $reader = [System.IO.BinaryReader]::new($response.GetResponseStream())
    try {
      $bytes = $reader.ReadBytes([int]$length)
      if ($bytes.Length -ne $length) { throw 'Incomplete media health response.' }
      return ([Text.Encoding]::UTF8.GetString($bytes) | ConvertFrom-Json)
    } finally { $reader.Dispose() }
  } finally { $response.Close() }
}
if ($FunctionsOnly) { return }
. (Join-Path $PSScriptRoot 'stop_filter_processes.ps1')
$installDir = Split-Path -Parent $PSScriptRoot

$data = Join-Path $env:ProgramData 'LocalContentFilter'
New-Item -ItemType Directory -Force $data | Out-Null
$taskName = if ($Media) { 'VanguardFiltering' } else { 'LocalContentFilter' }
$log = Join-Path $data ("watchdog-" + $taskName + ".log")
function Write-RecoveryLog([string]$Message) {
  try {
    if ((Test-Path $log) -and (Get-Item $log).Length -gt 2MB) {
      Move-Item -LiteralPath $log -Destination ($log + '.old') -Force
    }
    "$(Get-Date -Format o) $Message" | Add-Content -LiteralPath $log
  } catch { } # A log failure must not stop recovery.
}
$mutex = New-Object System.Threading.Mutex($false, ('Global\VanguardWatchdog-' + $taskName))
$owned = $false
try {
  try { $owned = $mutex.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $owned = $true }
  if (-not $owned) { exit 0 }
  $clock = [Diagnostics.Stopwatch]::StartNew()
  $lastRestart = if ($Media) { 90.0 } else { 0.0 } # Give a service starting at boot thirty seconds to become ready.
  $failures = 0
  $attempts = 0
  Write-RecoveryLog 'Fast watchdog started (3-second polling, 2-second request timeout).'
  while ($true) {
    try {
      $task = Get-ScheduledTask -TaskName $taskName -ErrorAction Stop
      $healthy = $false
      try {
        $r = if ($Media) { Get-VanguardMediaHealth } else {
          Invoke-RestMethod -Uri 'http://127.0.0.1:8765/health' -TimeoutSec 2
        }
        $healthy = ($r.ok -eq $true)
      } catch { }
      if ($healthy) { $failures = 0; $attempts = 0 } else { $failures++ }
      $decision = Get-RecoveryDecision -Healthy $healthy -TaskState ([string]$task.State) -Failures $failures -SecondsSinceRestart ($clock.Elapsed.TotalSeconds - $lastRestart) -Attempts $attempts
      if ($decision -eq 'Restart') {
        $lastRestart = $clock.Elapsed.TotalSeconds
        $attempts++
        Write-RecoveryLog "Health failed; restart attempt $attempts (task state $($task.State))."
        if ($task.State -eq 'Running') {
          Stop-ScheduledTask -TaskName $taskName
          Start-Sleep -Seconds 1
        }
        # Task Scheduler can report Ready while orphaned Python children survive.
        Stop-VanguardFilterProcesses -InstallDir $installDir -Media:$Media | ForEach-Object { Write-RecoveryLog $_ }
        Start-ScheduledTask -TaskName $taskName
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
