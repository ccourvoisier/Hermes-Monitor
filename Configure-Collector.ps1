$ErrorActionPreference = 'Stop'
if (Get-Service -Name 'HermesMonitorCollector' -ErrorAction SilentlyContinue) {
    throw 'Service mode is installed. Remove the VM service before changing the legacy task.'
}
$root = $PSScriptRoot
$exe = Join-Path $root 'HermesCollector.exe'
$daemon = Join-Path $root 'HermesCollectorService.exe'
if (Test-Path $exe) {
    & $exe --setup
    if ($LASTEXITCODE -ne 0) { throw 'Collector setup failed' }
    $target = $daemon
    $arguments = '--serve'
} else {
    $python = Join-Path $root '.venv\Scripts\python.exe'
    $target = Join-Path $root '.venv\Scripts\pythonw.exe'
    $script = Join-Path $root 'collector.py'
    & $python $script --setup
    if ($LASTEXITCODE -ne 0) { throw 'Collector setup failed' }
    $arguments = '"' + $script + '" --serve'
}
if (-not (Test-Path $target)) { throw "Missing $target" }
$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$name = 'HermesMonitorCollector'
if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) { Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue }
$action = New-ScheduledTaskAction -Execute $target -Argument $arguments -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
Start-ScheduledTask -TaskName $name
Write-Host 'Collector scheduled. Restrict firewall access to your monitor PC.'
Read-Host 'Press Enter to close'
