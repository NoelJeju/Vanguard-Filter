#Requires -RunAsAdministrator
param([Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-f]{32}$')][string]$Ticket,
      [Parameter(Mandatory=$true)][int]$ServicePid)
$ErrorActionPreference = 'Stop'
if (-not [Security.Principal.WindowsIdentity]::GetCurrent().IsSystem) {throw 'Service context required'}
$install=Join-Path ([Environment]::GetFolderPath('ProgramFiles')) 'LocalContentFilter'
$data=Join-Path ([Environment]::GetFolderPath('CommonApplicationData')) 'LocalContentFilter'
$marker=Join-Path $data 'removal.pending'
if ($PSScriptRoot -ne (Join-Path $install 'scripts') -or
    (Get-Content -LiteralPath $marker -Raw) -cne $Ticket) { throw 'No pending authorized removal' }
$taskName='VanguardFinishRemoval'
Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
for ($attempt=0; $attempt -lt 25; $attempt++) {
    if (-not (Get-Process -Id $ServicePid -ErrorAction SilentlyContinue)) { break }
    Start-Sleep -Seconds 1
}
if (Get-Process -Id $ServicePid -ErrorAction SilentlyContinue) {throw 'Service has not exited'}
if (Get-ScheduledTask -TaskName LocalContentFilter -ErrorAction SilentlyContinue) {throw 'Installation active'}
Start-Sleep -Seconds 2
$sidFile = Join-Path $data 'worker.sid'
if (Test-Path -LiteralPath $sidFile) {
    $worker = Get-LocalUser -Name 'VanguardMediaWorker' -ErrorAction SilentlyContinue
    if ($worker -and $worker.SID.Value -ceq (Get-Content -LiteralPath $sidFile -Raw).Trim()) {
        Remove-LocalUser -SID $worker.SID
    }
}
foreach ($target in @($install,$data)) {
    $item=Get-Item -LiteralPath $target -Force
    if ($item.FullName -ne $target -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {throw 'Unexpected location'}
    if ((Get-Content -LiteralPath $marker -Raw) -cne $Ticket) {throw 'Removal cancelled'}
    if (Get-ChildItem -LiteralPath $target -Recurse -Force -Attributes ReparsePoint | Select-Object -First 1) {throw 'Unexpected link'}
    for ($i=0; $i -lt 8; $i++) {
        try {
            Remove-Item -LiteralPath $target -Recurse -Force -ErrorAction Stop
            break
        } catch {
            if ($i -eq 7) {throw}
            Start-Sleep -Seconds 2
        }
    }
}
