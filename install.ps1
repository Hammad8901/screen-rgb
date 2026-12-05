<#
  Screen RGB installer - run install.cmd (double-click) or:
      powershell -ExecutionPolicy Bypass -File install.ps1

  What it does (all inside this folder, nothing else is changed):
    1. creates a Python virtual environment in .venv and installs requirements.txt
    2. downloads OpenRGB 1.1 portable into .\OpenRGB (checksum verified)
    3. adds two Task Scheduler tasks: "Screen RGB" (starts at login) and "Screen RGB Off"
    4. adds Start-menu shortcuts "Screen RGB" and "Screen RGB Off"
    5. starts it
  Undo everything with uninstall.cmd.
#>
param([string]$ForUser = "$env:USERDOMAIN\$env:USERNAME", [switch]$NoStart)
$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot

# Admin is needed for RAM lighting (SMBus) and for a task that runs with highest privileges.
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Write-Host 'Asking for administrator rights (needed for RAM lighting and the startup task)...'
    $a = "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -ForUser `"$ForUser`""
    if ($NoStart) { $a += ' -NoStart' }
    Start-Process powershell -Verb RunAs -ArgumentList $a
    exit
}

function Step($m) { Write-Host "`n==> $m" -ForegroundColor Cyan }

# ---------------------------------------------------------------- 1. Python
Step 'Checking Python (3.10 or newer)'
$py = $null
foreach ($cand in 'py -3', 'python') {
    $c = $cand -split ' '
    if (Get-Command $c[0] -ErrorAction SilentlyContinue) {
        $v = & $c[0] $c[1..9] -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
        if ($v -and [version]$v -ge [version]'3.10') { $py = $c; break }
    }
}
if (-not $py) { throw 'Python 3.10+ not found. Install it from https://www.python.org/downloads/ (tick "Add python.exe to PATH") and run this again.' }
Write-Host "   using $($py -join ' ') ($v)"

Step 'Creating .venv and installing packages'
if (-not (Test-Path "$Root\.venv\Scripts\python.exe")) { & $py[0] $py[1..9] -m venv "$Root\.venv" }
& "$Root\.venv\Scripts\python.exe" -m pip install --upgrade pip --quiet
& "$Root\.venv\Scripts\python.exe" -m pip install -r "$Root\requirements.txt" --quiet
if ($LASTEXITCODE) { throw 'pip install failed' }

# ---------------------------------------------------------------- 2. OpenRGB
Step 'Getting OpenRGB 1.1 (portable)'
$exe = Get-ChildItem "$Root\OpenRGB" -Recurse -Filter OpenRGB.exe -ErrorAction SilentlyContinue | Select-Object -First 1
if ($exe) {
    Write-Host "   already there: $($exe.FullName)"
} else {
    $url = 'https://codeberg.org/OpenRGB/OpenRGB/releases/download/release_1.1/OpenRGB_1.1_Windows_64_8e16de2.zip'
    $sha = '63291726C6FC84EB479EF2EE752E97E1187F6CE9C49FD27EEE40DED588A8172A'
    $zip = Join-Path $env:TEMP 'OpenRGB_1.1.zip'
    Write-Host '   downloading (about 22 MB)...'
    $ProgressPreference = 'SilentlyContinue'
    Invoke-WebRequest $url -OutFile $zip -UseBasicParsing
    if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne $sha) { Remove-Item $zip; throw 'OpenRGB download checksum mismatch - not installing it.' }
    Expand-Archive $zip "$Root\OpenRGB" -Force
    Remove-Item $zip
    $exe = Get-ChildItem "$Root\OpenRGB" -Recurse -Filter OpenRGB.exe | Select-Object -First 1
    Write-Host "   installed: $($exe.FullName)"
}

# ---------------------------------------------------------------- 3. tasks
Step 'Adding startup tasks'
$pyw = "$Root\.venv\Scripts\pythonw.exe"
$a = New-ScheduledTaskAction -Execute $pyw -Argument "`"$Root\screen_rgb.py`"" -WorkingDirectory $Root
$t = New-ScheduledTaskTrigger -AtLogOn -User $ForUser; $t.Delay = 'PT30S'
$p = New-ScheduledTaskPrincipal -UserId $ForUser -LogonType Interactive -RunLevel Highest
$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit 0 -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName 'Screen RGB' -Action $a -Trigger $t -Principal $p -Settings $s -Force | Out-Null

$stop = "Get-CimInstance Win32_Process -Filter \`"Name='pythonw.exe'\`" | Where-Object CommandLine -match 'screen_rgb' | ForEach-Object { Stop-Process -Id `$_.ProcessId -Force }"
$a2 = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -WindowStyle Hidden -Command `"$stop`""
Register-ScheduledTask -TaskName 'Screen RGB Off' -Action $a2 -Principal $p -Force | Out-Null
Write-Host '   "Screen RGB" (at login) and "Screen RGB Off"'

# ---------------------------------------------------------------- 4. shortcuts
Step 'Adding Start-menu shortcuts'
$menu = [Environment]::GetFolderPath('Programs')
$ws = New-Object -ComObject WScript.Shell
foreach ($n in 'Screen RGB', 'Screen RGB Off') {
    $l = $ws.CreateShortcut("$menu\$n.lnk")
    $l.TargetPath = "$env:WINDIR\System32\schtasks.exe"; $l.Arguments = "/run /tn `"$n`""
    $l.WindowStyle = 7; $l.IconLocation = "$Root\screen_rgb.ico"; $l.Save()
}
foreach ($p in "$menu\Screen RGB Settings.lnk", "$([Environment]::GetFolderPath('Desktop'))\Screen RGB.lnk") {
$l = $ws.CreateShortcut($p)
$l.TargetPath = "$Root\.venv\Scripts\pythonw.exe"; $l.Arguments = "`"$Root\settings_window.py`""
$l.WorkingDirectory = $Root; $l.IconLocation = "$Root\screen_rgb.ico"; $l.Save()
}
Write-Host '   search the Start menu for "Screen RGB", "Screen RGB Settings" or "Screen RGB Off"'

# ---------------------------------------------------------------- 5. start
if (-not $NoStart) { Step 'Starting Screen RGB'; Start-ScheduledTask 'Screen RGB' }

Write-Host "`nDone. Look for the three-dots icon in the tray. Next: README.md > First-time setup." -ForegroundColor Green
Read-Host 'Press Enter to close'
