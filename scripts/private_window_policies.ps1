#Requires -RunAsAdministrator
param([string]$DataDir = "$env:ProgramData\LocalContentFilter", [switch]$Restore)
$ErrorActionPreference = 'Stop'
$backup = Join-Path $DataDir 'private-policy-backup.json'
$items = @(
  @{Path='HKLM:\SOFTWARE\Policies\Microsoft\Edge'; Name='BrowserAddProfileEnabled'; Value=0},
  @{Path='HKLM:\SOFTWARE\Policies\Google\Chrome'; Name='IncognitoModeAvailability'; Value=1},
  @{Path='HKLM:\SOFTWARE\Policies\Google\Chrome'; Name='BrowserGuestModeEnabled'; Value=0},
  @{Path='HKLM:\SOFTWARE\Policies\Microsoft\Edge'; Name='InPrivateModeAvailability'; Value=1},
  @{Path='HKLM:\SOFTWARE\Policies\Microsoft\Edge'; Name='BrowserGuestModeEnabled'; Value=0},
  @{Path='HKLM:\SOFTWARE\Policies\BraveSoftware\Brave'; Name='IncognitoModeAvailability'; Value=1},
  @{Path='HKLM:\SOFTWARE\Policies\BraveSoftware\Brave'; Name='BrowserGuestModeEnabled'; Value=0},
  @{Path='HKLM:\SOFTWARE\Policies\Mozilla\Firefox'; Name='DisablePrivateBrowsing'; Value=1}
)
if ($Restore) {
  if (-not (Test-Path -LiteralPath $backup)) { Write-Host 'No policy backup from this installer exists.'; return }
  $saved = Get-Content -LiteralPath $backup -Raw | ConvertFrom-Json
  foreach ($i in $saved) {
    # Restrict restoration to the exact values this script manages.
    $known = @($items | Where-Object { $_.Path -eq $i.Path -and $_.Name -eq $i.Name })
    if ($known.Count -ne 1) { throw 'Unexpected entry in policy backup.' }
    if ($i.Existed) {
      if (-not (Test-Path $i.Path)) { New-Item -Path $i.Path -Force | Out-Null }
      New-ItemProperty -Path $i.Path -Name $i.Name -Value $i.Previous -PropertyType $i.Kind -Force | Out-Null
    } else { Remove-ItemProperty -Path $i.Path -Name $i.Name -ErrorAction SilentlyContinue }
  }
  Remove-Item -LiteralPath $backup -Force
  Write-Host 'Previous private-window policy values restored. Restart browsers.'
  return
}
New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
# Preserve the original backup on upgrades, adding only newly managed policies.
$saved = @()
if (Test-Path -LiteralPath $backup) {
  $saved = @(Get-Content -LiteralPath $backup -Raw | ConvertFrom-Json | ForEach-Object { $_ })
}
foreach ($i in $items) {
  $already = @($saved | Where-Object { $_.Path -eq $i.Path -and $_.Name -eq $i.Name })
  if ($already.Count -gt 0) { continue }
  $key = Get-Item -LiteralPath $i.Path -ErrorAction SilentlyContinue
  $exists = $key -and ($key.GetValueNames() -contains $i.Name)
  $previous = $null; $kind = 'DWord'
  if ($exists) { $previous = $key.GetValue($i.Name); $kind = $key.GetValueKind($i.Name).ToString() }
  $saved += @{ Path=$i.Path; Name=$i.Name; Existed=[bool]$exists; Previous=$previous; Kind=$kind }
}
$tempBackup = $backup + '.tmp'
$saved | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $tempBackup -Encoding UTF8
Move-Item -LiteralPath $tempBackup -Destination $backup -Force

foreach ($i in $items) {
  if (-not (Test-Path $i.Path)) { New-Item -Path $i.Path -Force | Out-Null }
  New-ItemProperty -Path $i.Path -Name $i.Name -Value $i.Value -PropertyType DWord -Force | Out-Null
}
Write-Host 'Private browsing policies applied for Chrome, Edge, Brave and Firefox.'
Write-Host 'Opera: install the included extension and manually allow it in private windows.'
Write-Host 'Restart browsers. Check browser policy pages for conflicts on managed PCs.'

Write-Host 'Edge Add profile is disabled. Existing profiles still require their own enabled extension.'
