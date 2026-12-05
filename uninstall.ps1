<#
  Screen RGB uninstaller - run uninstall.cmd (double-click).
  Removes the tasks and shortcuts. Add -RemoveFiles to also delete .venv, OpenRGB and config.json.
#>
param([switch]$RemoveFiles)
$ErrorActionPreference = 'Continue'
$Root = $PSScriptRoot
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    $a = "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""
    if ($RemoveFiles) { $a += ' -RemoveFiles' }
    Start-Process powershell -Verb RunAs -ArgumentList $a
    exit
}
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" | Where-Object CommandLine -match 'screen_rgb' |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
Get-Process OpenRGB -ErrorAction SilentlyContinue | Where-Object Path -like "$Root\*" | Stop-Process -Force
Unregister-ScheduledTask -TaskName 'Screen RGB' -Confirm:$false -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName 'Screen RGB Off' -Confirm:$false -ErrorAction SilentlyContinue
$menu = [Environment]::GetFolderPath('Programs')
Remove-Item "$menu\Screen RGB.lnk", "$menu\Screen RGB Off.lnk", "$menu\Screen RGB Settings.lnk", "$([Environment]::GetFolderPath('Desktop'))\Screen RGB.lnk" -ErrorAction SilentlyContinue
if ($RemoveFiles) { Remove-Item "$Root\.venv", "$Root\OpenRGB", "$Root\config.json", "$Root\screen_rgb.log" -Recurse -Force -ErrorAction SilentlyContinue }
Write-Host 'Screen RGB removed. Your lights keep their last colour until OpenRGB or your board software changes them.'
Read-Host 'Press Enter to close'
