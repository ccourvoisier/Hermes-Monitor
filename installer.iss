#ifndef AppVersion
#define AppVersion "0.3.0"
#endif
[Setup]
AppId=HermesMonitorCC
AppName=Hermes Monitor
AppVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\HermesMonitor
DefaultGroupName=Hermes Monitor
PrivilegesRequired=lowest
OutputDir=release
OutputBaseFilename=HermesMonitor-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
UninstallDisplayName=Hermes Monitor
[Files]
Source: "dist\HermesMonitor.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "dist\HermesCollector.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "dist\HermesCollectorService.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "Configure-Collector.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "INSTALL.md"; DestDir: "{app}"; Flags: ignoreversion
[Tasks]
Name: "autostart"; Description: "Start the desktop monitor at Windows logon"; Flags: unchecked
[Icons]
Name: "{group}\Hermes Monitor"; Filename: "{app}\HermesMonitor.exe"
Name: "{group}\Configure Hermes Collector"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\Configure-Collector.ps1"""
Name: "{userstartup}\Hermes Monitor"; Filename: "{app}\HermesMonitor.exe"; Tasks: autostart
[Run]
Filename: "{app}\HermesMonitor.exe"; Description: "Launch Hermes Monitor"; Flags: nowait postinstall skipifsilent unchecked
