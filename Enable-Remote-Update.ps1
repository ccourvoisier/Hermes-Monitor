$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
$script = Join-Path $root 'remote_update.py'
$collector = Get-ScheduledTask -TaskName 'HermesMonitorCollector'
if (-not (Test-Path $python) -or -not (Test-Path $script)) { throw 'Install or update the collector first.' }
if ($collector.Actions.WorkingDirectory -ne $root) { throw 'Collector task directory differs from this repository.' }
$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
if ($collector.Principal.UserId -ne $user) {
    $sid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    if ($collector.Principal.UserId -ne $sid) { throw 'Run this script under the collector Windows account.' }
}
$action = New-ScheduledTaskAction -Execute $python -Argument ('"' + $script + '"') -WorkingDirectory $root
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes 25) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName 'HermesMonitorCollectorUpdate' -Action $action -Principal $principal -Settings $settings -Force | Out-Null
& $python (Join-Path $root 'collector.py') --enable-remote-update
if ($LASTEXITCODE -ne 0) { throw 'Remote update setup failed.' }
Stop-ScheduledTask -TaskName 'HermesMonitorCollector'
Start-ScheduledTask -TaskName 'HermesMonitorCollector'
Write-Host 'Remote update enabled. Keep the separate update token private.'
