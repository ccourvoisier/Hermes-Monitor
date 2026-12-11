@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    call install.bat
    if errorlevel 1 exit /b 1
)
powershell -NoProfile -Command "$s=New-Object -ComObject WScript.Shell; $p=Join-Path ([Environment]::GetFolderPath('Startup')) 'Hermes Monitor.lnk'; $l=$s.CreateShortcut($p); $l.TargetPath=(Join-Path (Get-Location) '.venv\Scripts\pythonw.exe'); $l.Arguments=([char]34+(Join-Path (Get-Location) 'monitor.py')+[char]34); $l.WorkingDirectory=(Get-Location).Path; $l.Save()"
if errorlevel 1 exit /b 1
echo Demarrage automatique configure pour ce compte Windows.
