#Requires -RunAsAdministrator
param([Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-f]{32}$')][string]$Ticket,
      [Parameter(Mandatory=$true)][int]$ServicePid)
$ErrorActionPreference='Stop'
if (-not [Security.Principal.WindowsIdentity]::GetCurrent().IsSystem) {throw 'Service context required'}
$install=Join-Path ([Environment]::GetFolderPath('ProgramFiles')) 'LocalContentFilter'
$data=Join-Path ([Environment]::GetFolderPath('CommonApplicationData')) 'LocalContentFilter'
if ($PSScriptRoot -ne (Join-Path $install 'scripts') -or
    (Get-Content -LiteralPath (Join-Path $data 'removal.pending') -Raw) -cne $Ticket) {throw 'No authorized request'}
$action=New-ScheduledTaskAction -Execute "$PSHOME\powershell.exe" -WorkingDirectory "$env:SystemRoot\System32" -Argument ('-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "'+(Join-Path $PSScriptRoot 'finish_removal.ps1')+'" -Ticket '+$Ticket+' -ServicePid '+$ServicePid)
$principal=New-ScheduledTaskPrincipal -UserId SYSTEM -LogonType ServiceAccount -RunLevel Highest
$settings=New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes 2) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName VanguardFinishRemoval -Action $action -Principal $principal -Settings $settings -Force | Out-Null
Start-ScheduledTask -TaskName VanguardFinishRemoval
