# Only terminate Python processes whose command line launches this installation.
function Stop-VanguardFilterProcesses {
  param([Parameter(Mandatory=$true)][string]$InstallDir, [switch]$Media)
  $venv = if ($Media) { '.media-venv' } else { '.venv' }
  $module = if ($Media) { 'lcf\.filter_app' } else { 'lcf' }
  $python = Join-Path $InstallDir "$venv\Scripts\python.exe"
  $pattern = '^\s*"?' + [regex]::Escape($python) + '"?\s+-m\s+' + $module + '(?:\s|$)'
  $owned = @(Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction Stop |
    Where-Object { $_.CommandLine -match $pattern })
  # The venv launcher and its real Python child can both survive a cmd.exe task.
  $ids = @($owned | ForEach-Object { $_.ProcessId })
  $ordered = $owned | Sort-Object @{Expression={ if ($_.ParentProcessId -in $ids) {0} else {1} }}
  foreach ($p in $ordered) {
    $current = Get-CimInstance Win32_Process -Filter "ProcessId=$($p.ProcessId)" -ErrorAction Stop
    if ($current -and $current.CreationDate -eq $p.CreationDate -and $current.CommandLine -match $pattern) {
      Stop-Process -Id $p.ProcessId -Force -ErrorAction Stop
      Write-Output "Stopped Vanguard Python PID $($p.ProcessId)"
    }
  }
}
