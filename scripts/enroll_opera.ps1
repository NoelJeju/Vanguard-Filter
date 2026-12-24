#Requires -RunAsAdministrator
param([switch]$Enforce)
$ErrorActionPreference='Stop'
$install=Join-Path $env:ProgramFiles 'LocalContentFilter'
$data=Join-Path $env:ProgramData 'LocalContentFilter'
$python=Join-Path $install '.venv\Scripts\python.exe'
$dir=Join-Path $install 'scripts\opera_settings_guard'
if(-not(Test-Path $python)){throw 'Install the Windows companion first.'}
# Do not change a running enrollment if validation fails.
& $python (Join-Path $dir 'enroll.py') --data-dir $data
if($LASTEXITCODE -ne 0){throw 'Enrollment failed. No task changes were made.'}
Stop-ScheduledTask -TaskName 'VanguardOperaSettingsGuard' -ErrorAction SilentlyContinue
$args='"'+(Join-Path $dir 'opera_settings_runner.py')+'" --config "'+(Join-Path $data 'opera-settings-guard.json')+'"'
if($Enforce){$args+=' --enforce'}
$action=New-ScheduledTaskAction -Execute $python -Argument $args
$principal=New-ScheduledTaskPrincipal -UserId SYSTEM -LogonType ServiceAccount -RunLevel Highest
$settings=New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$boot=New-ScheduledTaskTrigger -AtStartup
$fallback=New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName 'VanguardOperaSettingsGuard' -Action $action -Principal $principal -Settings $settings -Trigger @($boot,$fallback) -Force | Out-Null
Start-ScheduledTask -TaskName 'VanguardOperaSettingsGuard'
if($Enforce){Write-Output 'Enforcement enabled. Confirmed switch changes can close ALL Opera windows.'}else{Write-Output 'Read-only audit enabled. It will NOT close Opera. Verify status before enabling enforcement.'}
