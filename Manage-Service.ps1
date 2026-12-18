#Requires -Version 5.1
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateSet('PC','VM')][string]$Role,
    [ValidateSet('Install','Status','Remove','Renew')][string]$Action = 'Status',
    [string]$VMName
)
$ErrorActionPreference = 'Stop'
if ($VMName -and $Role -ne 'VM') { throw 'VMName is for the VM role only.' }
if ($PSVersionTable.PSEdition -ne 'Desktop' -or -not [Environment]::Is64BitProcess) {
    throw 'Use 64-bit Windows PowerShell 5.1.'
}

function Invoke-HermesServiceSetup {
    param($Role, $Action, $Root, $Source, [pscredential]$Credential)
    $ErrorActionPreference = 'Stop'
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $owner = $identity.Name
    $admin = [Security.Principal.WindowsPrincipal]::new($identity)
    if ($Action -ne 'Status' -and -not $admin.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw 'Administrator rights required on the target. Use the existing Hermes Windows account.'
    }
    $name = if ($Role -eq 'PC') { 'HermesMonitor' } else { 'HermesMonitorCollector' }
    $taskName = $name + 'Worker'
    $label = 'Hermes Monitor - ' + $Role
    $data = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'HermesMonitor'
    $dir = Join-Path ([Environment]::GetFolderPath('ProgramFiles')) ($name + 'Host')
    $exe = Join-Path $dir 'ServiceHost.exe'
    $manifest = Join-Path $dir 'install.json'
    $marker = Join-Path $data ($Role.ToLowerInvariant() + '-service.enabled')
    $status = Join-Path $data ($Role.ToLowerInvariant() + '-status.json')
    $errFile = Join-Path $data ($Role.ToLowerInvariant() + '-worker.json')
    $legacy = Get-ScheduledTask -TaskName 'HermesMonitorCollector' -TaskPath '\' -ErrorAction SilentlyContinue
    $service = Get-Service -Name $name -ErrorAction SilentlyContinue
    $worker = Get-ScheduledTask -TaskName $taskName -TaskPath '\' -ErrorAction SilentlyContinue
    if ($Action -eq 'Status') {
        $info = if (Test-Path -LiteralPath $status) { Get-Item -LiteralPath $status }
        $serviceState = if ($service) { [string]$service.Status } else { 'Not installed' }
        $workerState = if ($worker) { [string]$worker.State } else { 'Not installed' }
        $taskResult = if ($worker) { (Get-ScheduledTaskInfo -InputObject $worker).LastTaskResult }
        $reg = Get-ItemProperty -LiteralPath ("HKLM:\SOFTWARE\HermesMonitor\" + $name) -Name Session -ErrorAction SilentlyContinue
        $sessionState = 'unknown'
        if ($serviceState -eq 'Running' -and $reg.Session -match '^(\d+)\|([a-z_]+)$') {
            $age = [DateTime]::UtcNow - [DateTime]::FromFileTimeUtc([long]$Matches[1])
            if ($age.TotalSeconds -le 15 -and $age.TotalSeconds -ge -2) { $sessionState = $Matches[2] }
        }
        [pscustomobject]@{
            HostName = $env:COMPUTERNAME
            ServiceName = $name
            Service = $serviceState
            Worker = $workerState
            Result = $taskResult
            ModeEnabled = (Test-Path -LiteralPath $marker)
            LastSignal = $info.LastWriteTime
            Session = $sessionState
        }
        return
    }
    if ($Role -eq 'VM' -and $legacy) {
        $taskOwner = $legacy.Principal.UserId
        if ($taskOwner -ne $identity.User.Value -and $taskOwner -ne $owner) {
            $taskSid = [Security.Principal.NTAccount]::new($taskOwner).Translate([Security.Principal.SecurityIdentifier])
            if ($taskSid.Value -ne $identity.User.Value) { throw 'Use the Windows account of the existing collector.' }
        }
        if (-not $Root) { $Root = $legacy.Actions[0].WorkingDirectory }
    }
    if ($Action -ne 'Install') {
        if (-not (Test-Path -LiteralPath $manifest)) { throw 'No Hermes service installation record found.' }
        $saved = Get-Content -LiteralPath $manifest -Raw | ConvertFrom-Json
        if ($saved.OwnerSid -ne $identity.User.Value) { throw 'Use the Windows account that installed this service.' }
        $Root = $saved.Root
    }
    function Restore-HermesTask($Enabled, $Running) {
        if ($Role -eq 'VM' -and $legacy -and $Enabled) {
            Enable-ScheduledTask -InputObject $legacy | Out-Null
            if ($Running) { Start-ScheduledTask -InputObject $legacy }
        }
    }
    function Remove-HermesHost($WithService, $WithWorker) {
        if ($WithService) {
            Stop-Service -Name $name -ErrorAction Stop
            & "$env:SystemRoot\System32\sc.exe" delete $name | Out-Null
            if ($LASTEXITCODE -ne 0) { throw 'Cannot remove Windows service.' }
        }
        if ($WithWorker) {
            $entry = Get-ScheduledTask -TaskName $taskName -TaskPath '\'
            if ($entry.State -in @('Running','Queued')) { Stop-ScheduledTask -InputObject $entry }
            Unregister-ScheduledTask -InputObject $entry -Confirm:$false
        }
        foreach ($file in @($marker,$status,$errFile,$exe,($exe+'.config'),($dir+'\ServiceHost.cs'),$manifest)) {
            if (Test-Path -LiteralPath $file -PathType Leaf) { Remove-Item -LiteralPath $file -Force }
        }
        if ((Test-Path -LiteralPath $dir) -and -not (Get-ChildItem -LiteralPath $dir -Force)) {
            [IO.Directory]::Delete($dir)
        }
    }
    if ($Action -eq 'Remove') {
        Remove-HermesHost ([bool]$service) ([bool]$worker)
        Restore-HermesTask $saved.LegacyEnabled $saved.LegacyRunning
        Write-Output "$name removed. Original user settings retained."
        return
    }

    if (-not $Root -or $Root -notmatch '^[A-Za-z]:\\') { throw 'No local installation directory. Run on the target from its Hermes Monitor clone.' }
    $python = Join-Path $Root '.venv\Scripts\python.exe'
    $script = Join-Path $Root 'worker.py'
    $config = if ($Role -eq 'VM') { 'collector.json' } else { 'settings.json' }
    foreach ($path in @($python,$script,(Join-Path $data $config))) {
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Missing $path. Update and configure Hermes Monitor first." }
    }
    if (-not $Credential) {
        $Credential = Get-Credential -UserName $owner -Message "Windows password for $owner (not the PIN)"
    }
    if (-not $Credential) { throw 'Cancelled.' }
    if ($Credential.UserName -ne $owner) {
        $credSid = [Security.Principal.NTAccount]::new($Credential.UserName).Translate([Security.Principal.SecurityIdentifier])
        if ($credSid.Value -ne $identity.User.Value) { throw "Use the same account as $owner." }
    }
    if ($Action -eq 'Renew') {
        if (-not $worker -or -not $service) { throw 'Install the service first.' }
        Set-ScheduledTask -TaskName $taskName -TaskPath '\' -User $owner -Password ($Credential.GetNetworkCredential().Password) | Out-Null
        Restart-Service -Name $name
        Write-Output 'Windows task credentials renewed. Check Status.'
        return
    }
    if ($service -or $worker -or (Test-Path -LiteralPath $dir) -or (Test-Path -LiteralPath $marker)) {
        throw 'Existing service or installation detected. Use Status, Renew or Remove.'
    }
    if ($Role -eq 'VM' -and $legacy -and $legacy.Actions[0].WorkingDirectory -ne $Root) {
        throw 'Collector installation directory mismatch.'
    }
    $wasEnabled = [bool]($Role -eq 'VM' -and $legacy -and $legacy.State -ne 'Disabled')
    $wasRunning = [bool]($wasEnabled -and $legacy.State -eq 'Running')
    $createdTask = $false
    $createdService = $false
    $disabledOld = $false
    New-Item -ItemType Directory -Path $dir -ErrorAction Stop | Out-Null
    try {
        # The privileged supervisor and its manifest must not be writable by the worker.
        & "$env:SystemRoot\System32\icacls.exe" $dir /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'Failed to protect the service directory.' }
        & "$env:SystemRoot\System32\icacls.exe" $dir /setowner '*S-1-5-32-544' | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'Failed to secure service ownership.' }
        $cs = Join-Path $dir 'ServiceHost.cs'
        [IO.File]::WriteAllText($cs,$Source)
        $compiler = Join-Path $env:SystemRoot 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
        & $compiler /nologo /target:exe /platform:x64 /reference:System.ServiceProcess.dll /reference:Microsoft.CSharp.dll "/out:$exe" $cs
        if ($LASTEXITCODE -ne 0) { throw 'Unable to compile the Windows service.' }
        $registration = @{Root=$Root; OwnerSid=$identity.User.Value; LegacyEnabled=$wasEnabled; LegacyRunning=$wasRunning}
        $registration | ConvertTo-Json | Set-Content -LiteralPath $manifest -Encoding UTF8
        & "$env:SystemRoot\System32\icacls.exe" $dir /setowner '*S-1-5-32-544' /T | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'Failed to secure service files.' }
        $exec = New-ScheduledTaskAction -Execute $python -Argument ('-E -s "' + $script + '" ' + $Role) -WorkingDirectory $Root
        $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
        # The scheduler retains the credential. Never put the password on a command line or in the profile.
        $registered = Register-ScheduledTask -TaskName $taskName -TaskPath '\' -Action $exec -Settings $settings -User $owner -Password ($Credential.GetNetworkCredential().Password) -RunLevel Limited -Description $label
        $createdTask = $true
        if ($registered.Principal.LogonType -ne 'Password' -or $registered.Principal.RunLevel -ne 'Limited') {
            throw 'Unexpected task permissions.'
        }
        $encoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($owner))
        $binary = '"' + $exe + '" ' + $Role + ' ' + $encoded
        New-Service -Name $name -DisplayName $label -BinaryPathName $binary -StartupType Automatic -DependsOn 'Schedule' | Out-Null
        $createdService = $true
        & "$env:SystemRoot\System32\sc.exe" failure $name reset= 86400 actions= restart/10000/restart/30000/restart/60000 | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'Service recovery settings failed.' }
        if ($wasEnabled) {
            Disable-ScheduledTask -InputObject $legacy | Out-Null
            $disabledOld = $true
            if ($wasRunning) { Stop-ScheduledTask -InputObject $legacy }
        }
        foreach ($file in @($status,$errFile)) {
            if (Test-Path -LiteralPath $file) { Remove-Item -LiteralPath $file -Force }
        }
        New-Item -ItemType File -Path $marker -ErrorAction Stop | Out-Null
        Start-Sleep -Seconds 2
        Start-Service -Name $name
        for ($i=0; $i -lt 60; $i++) {
            Start-Sleep -Seconds 1
            if (Test-Path -LiteralPath $status) {
                Write-Output "$name active. Initial worker check passed."
                return
            }
            if (Test-Path -LiteralPath $errFile) {
                $failure = Get-Content -LiteralPath $errFile -Raw | ConvertFrom-Json
                throw "Worker error ($($failure.phase), $($failure.error))."
            }
        }
        $code = (Get-ScheduledTaskInfo -TaskName $taskName -TaskPath '\').LastTaskResult
        throw "Worker did not report readiness. Task result $code. Check batch logon rights and Windows policies."
    } catch {
        $problem = $_
        try { Remove-HermesHost $createdService $createdTask }
        finally { if ($disabledOld) { Restore-HermesTask $wasEnabled $wasRunning } }
        throw $problem
    }
}

$sourceCode = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'ServiceHost.cs') -Raw
if ($VMName) {
    $login = Get-Credential -Message "Windows administrator account running the collector in $VMName (use DOMAIN\user)"
    if (-not $login) { throw 'Cancelled.' }
    # PowerShell Direct runs through Hyper-V. No new listener or firewall rule.
    Invoke-Command -VMName $VMName -Credential $login -ScriptBlock ${function:Invoke-HermesServiceSetup} -ArgumentList $Role,$Action,'',$sourceCode,$login
} else {
    Invoke-HermesServiceSetup $Role $Action $PSScriptRoot $sourceCode $null
}
