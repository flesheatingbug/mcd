; Inno Setup script for the Mirror Clone Desktop Windows installer.
; Built by windows\build.ps1 (needs Inno Setup 6: https://jrsoftware.org/isinfo.php), e.g.
;   ISCC /DAppVersion=0.3.0 windows\installer.iss
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppName "Mirror Clone Desktop"
#define AppExe "MirrorCloneDesktop.exe"

[Setup]
AppId={{6C2B7E1A-4D0F-4C55-9B9E-3A1D2E7F5C10}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=flesheatingbug
AppPublisherURL=https://github.com/flesheatingbug/mcd
AppSupportURL=https://github.com/flesheatingbug/mcd/issues
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
; per-user install by default (no admin prompt); the user may pick "install for all users"
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\dist
OutputBaseFilename=MirrorCloneDesktop-{#AppVersion}-Setup
SetupIconFile=mcd.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "autostart"; Description: "Start in the system tray when I sign in"; GroupDescription: "Background:"

[Files]
Source: "..\dist\MirrorCloneDesktop\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; AppUserModelID: "Flesheatingbug.MirrorCloneDesktop"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon; AppUserModelID: "Flesheatingbug.MirrorCloneDesktop"

[Registry]
; the same value the app's own Settings > Autostart switch writes, so the two stay in step
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "{#AppName}"; \
  ValueData: """{app}\{#AppExe}"" --background"; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
; an update from inside the app runs this installer silently: start the app again in the tray afterwards
; (pass /nolaunch=1 to a silent install to skip that)
Filename: "{app}\{#AppExe}"; Parameters: "--background"; Flags: nowait runasoriginaluser; Check: RelaunchAfterSilentInstall

; hosting (when it is on) was stopped to replace its files: start it again
Filename: "{app}\{#AppExe}"; Parameters: "hosting resume"; Flags: nowait runasoriginaluser

[UninstallRun]
; stops hosting and removes its task and firewall rule; Windows asks for approval only if hosting was ever on
Filename: "{app}\{#AppExe}"; Parameters: "hosting remove"; Flags: waituntilterminated; RunOnceId: "RemoveHosting"
Filename: "{sys}\taskkill.exe"; Parameters: "/IM {#AppExe} /F"; Flags: runhidden; RunOnceId: "StopApp"

[UninstallDelete]
; the offline snapshot cache (saved hosts and settings in %APPDATA% are kept)
Type: filesandordirs; Name: "{localappdata}\Mirror Clone Desktop\cache"

[Code]
function RelaunchAfterSilentInstall: Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:nolaunch|0}') = '0');
end;

{ the hosting task runs from the same files, so it has to end before they can be replaced }
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  if FileExists(ExpandConstant('{app}\{#AppExe}')) then
    ExecAsOriginalUser(ExpandConstant('{app}\{#AppExe}'), 'hosting pause', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Result := '';
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    RegDeleteValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', '{#AppName}');
end;
