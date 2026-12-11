param([switch]$AutoStart)
$ErrorActionPreference = 'Stop'
$src = $PSScriptRoot
$dest = Join-Path $env:LOCALAPPDATA 'Programs\HermesMonitorSource'
New-Item -ItemType Directory -Force $dest | Out-Null
foreach ($file in @('monitor.py','collector.py','core.py','version.py','requirements.txt','Configure-Collector.ps1','INSTALL.md')) {
    Copy-Item (Join-Path $src $file) $dest -Force
}
$venv = Join-Path $dest '.venv'
if (-not (Test-Path (Join-Path $venv 'Scripts\python.exe'))) {
    if (Get-Command py -ErrorAction SilentlyContinue) { & py -3 -m venv $venv }
    elseif (Get-Command python -ErrorAction SilentlyContinue) { & python -m venv $venv }
    else { throw 'Install Python 3.11–3.13 first.' }
    if ($LASTEXITCODE -ne 0) { throw 'venv failed' }
}
& (Join-Path $venv 'Scripts\python.exe') -m pip install -r (Join-Path $dest 'requirements.txt')
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed' }
$shell = New-Object -ComObject WScript.Shell
$menu = Join-Path ([Environment]::GetFolderPath('Programs')) 'Hermes Monitor'
New-Item -ItemType Directory -Force $menu | Out-Null
function Make-Link($path,$target,$arguments) {
    $s = $shell.CreateShortcut($path); $s.TargetPath=$target; $s.Arguments=$arguments; $s.WorkingDirectory=$dest; $s.Save()
}
$pythonw = Join-Path $venv 'Scripts\pythonw.exe'
$monitor = '"' + (Join-Path $dest 'monitor.py') + '"'
Make-Link (Join-Path $menu 'Hermes Monitor.lnk') $pythonw $monitor
$setup = '-NoProfile -ExecutionPolicy Bypass -File "' + (Join-Path $dest 'Configure-Collector.ps1') + '"'
Make-Link (Join-Path $menu 'Configure Hermes Collector.lnk') 'powershell.exe' $setup
if ($AutoStart) { Make-Link (Join-Path ([Environment]::GetFolderPath('Startup')) 'Hermes Monitor.lnk') $pythonw $monitor }
Write-Host "Installed in $dest. Open Hermes Monitor from Start."
