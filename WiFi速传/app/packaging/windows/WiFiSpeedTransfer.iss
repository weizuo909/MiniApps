; SPDX-FileCopyrightText: 2026 WiFi速传 contributors
; SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL

#ifndef SourceDir
  #define SourceDir "..\..\build\stage"
#endif
#ifndef OutputDir
  #define OutputDir "..\..\release"
#endif
#ifndef AppVersion
  #define AppVersion "2026.08.28.10"
#endif

[Setup]
AppId={{2E87C10F-1F5D-42C8-833D-72DA01027689}
AppName=WiFi速传
AppVersion={#AppVersion}
AppPublisher=WiFi速传 contributors
DefaultDirName={localappdata}\Programs\WiFi速传
DefaultGroupName=WiFi速传
UninstallDisplayIcon={app}\WiFiSpeedTransfer.exe
OutputDir={#OutputDir}
OutputBaseFilename=WiFiSpeedTransfer-{#AppVersion}-win-x64-setup
Compression=lzma2/ultra64
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
CloseApplications=force
RestartApplications=no
DisableProgramGroupPage=yes
WizardStyle=modern
SetupIconFile={#SourceDir}\icon.ico
SetupLogging=yes

[Languages]
Name: "chinesesimp"; MessagesFile: "compiler:Default.isl,ChineseSimplified-overrides.isl"

[Files]
; Keep preflight helpers outside the solid-compressed runtime block so
; PrepareToInstall can extract them immediately instead of scanning 94 MiB.
Source: "backup-config.ps1"; Flags: dontcopy nocompression
Source: "installer-preflight.ps1"; Flags: dontcopy nocompression
Source: "stop-custom.ps1"; Flags: dontcopy nocompression
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "backup-config.ps1"; DestDir: "{app}\tools"; Flags: ignoreversion
Source: "installer-preflight.ps1"; DestDir: "{app}\tools"; Flags: ignoreversion
Source: "stop-custom.ps1"; DestDir: "{app}\tools"; Flags: ignoreversion

[Icons]
Name: "{autodesktop}\WiFi速传"; Filename: "{app}\WiFiSpeedTransfer.exe"; WorkingDir: "{app}"; IconFilename: "{app}\WiFiSpeedTransfer.exe"
Name: "{group}\WiFi速传"; Filename: "{app}\WiFiSpeedTransfer.exe"; WorkingDir: "{app}"; IconFilename: "{app}\WiFiSpeedTransfer.exe"
Name: "{group}\卸载 WiFi速传"; Filename: "{uninstallexe}"

[Run]
Filename: "{app}\WiFiSpeedTransfer.exe"; Description: "启动 WiFi速传"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\tools\stop-custom.ps1"" -InstallRoot ""{app}"" -AllowExternal"; Flags: runhidden waituntilterminated; RunOnceId: "StopCustomProcesses"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "WiFiSpeedTransfer"; ValueData: """{app}\WiFiSpeedTransfer.exe"" --background"; Flags: uninsdeletevalue

[Code]
function InitializeSetup(): Boolean;
begin
  Result := True;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  ExtractTemporaryFile('installer-preflight.ps1');
  ExtractTemporaryFile('backup-config.ps1');
  Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
       '-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File "' +
       ExpandConstant('{tmp}\installer-preflight.ps1') + '" -CustomInstallRoot "' + ExpandConstant('{app}') +
       '" -BackupScript "' + ExpandConstant('{tmp}\backup-config.ps1') + '"',
       '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  if ResultCode <> 0 then
  begin
    Log('安装前自检返回非零代码 ' + IntToStr(ResultCode) + '；继续安装，详细信息见自检日志。');
  end;
  Result := '';
end;
