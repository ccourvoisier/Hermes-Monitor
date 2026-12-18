$ErrorActionPreference = 'Stop'
if (Get-Service -Name 'HermesMonitorCollector' -ErrorAction SilentlyContinue) {
    throw 'Service mode is installed. Remove the VM service before changing the legacy task.'
}
$root = $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
$script = Join-Path $root 'remote_update.py'
$collector = Get-ScheduledTask -TaskName 'HermesMonitorCollector'
if (-not (Test-Path $python) -or -not (Test-Path $script)) { throw 'Install or update the collector first.' }
if ($collector.Actions.WorkingDirectory -ne $root) { throw 'Collector task directory differs from this repository.' }
$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
$user = $identity.Name
$sid = $identity.User.Value
$taskUser = [string]$collector.Principal.UserId
# Task Scheduler can represent an account as DOMAIN\name, name or SID.
# Compare resolved SIDs, never just the unqualified username.
if ($taskUser -ne $user -and $taskUser -ne $sid) {
    try {
        $taskSid = ([System.Security.Principal.NTAccount]::new($taskUser)).Translate([System.Security.Principal.SecurityIdentifier]).Value
    } catch {
        throw "Cannot resolve collector account '$taskUser' to a SID. Current account: '$user'. Verify the task principal and run under the collector account."
    }
    if ($taskSid -ne $sid) {
        throw "Run this script under the collector Windows account. Task account: '$taskUser'. Current account: '$user'."
    }
}
$action = New-ScheduledTaskAction -Execute $python -Argument ('"' + $script + '"') -WorkingDirectory $root
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes 25) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName 'HermesMonitorCollectorUpdate' -Action $action -Principal $principal -Settings $settings -Force | Out-Null
& $python (Join-Path $root 'collector.py') --enable-remote-update
if ($LASTEXITCODE -ne 0) { throw 'Remote update setup failed.' }
Stop-ScheduledTask -TaskName 'HermesMonitorCollector'
Start-ScheduledTask -TaskName 'HermesMonitorCollector'
Write-Host 'Remote administration and update enabled. Keep the administration token private.'
