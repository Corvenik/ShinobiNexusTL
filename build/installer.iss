; Inno Setup script for Shinobi NEXUS Translator. Compiled by build\build.ps1 with:
;   /DAppVersion=x.y.z /DSourceDir=<PyInstaller folder> /DIconFile=<.ico> /DOutDir=<release dir>
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppName "Shinobi NEXUS Translator"
#define AppExe "Shinobi NEXUS Translator.exe"
; ShinobiNexusTranslator.exe (next to it) only makes the Fast launch request: the name VPN split
; tunnels match. Opened directly, it opens the app.

[Setup]
AppId={{8F2C5E1A-4B7D-4E39-9A61-3C0D2B7E5F14}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Newangel105
AppPublisherURL=https://github.com/Newangel105/ShinobiNexusTL
AppSupportURL=https://github.com/Newangel105/ShinobiNexusTL/issues
AppUpdatesURL=https://github.com/Newangel105/ShinobiNexusTL/releases
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
DisableDirPage=no
; "Install for me only" (no admin) or "for all users" (Program Files, needs admin)
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutDir}
OutputBaseFilename=ShinobiNexusTranslator-Setup-{#AppVersion}
SetupIconFile={#IconFile}
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
WizardStyle=modern
Compression=lzma2/ultra64
SolidCompression=yes
CloseApplications=yes
RestartApplications=no
VersionInfoVersion={#AppVersion}
VersionInfoProductName={#AppName}
VersionInfoDescription={#AppName} Setup

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Dirs]
; translation files people share: dropping a file here is all it takes, also in an all-users install
; (Program Files), where folders are otherwise read-only without admin rights. It only ever holds text.
Name: "{app}\translations"; Permissions: users-modify
; English pictures (downloaded, or the player's own: dropping a PNG here is all it takes), the same way.
; Only pictures and their small .json notes: nothing in it is ever run.
Name: "{app}\pictures"; Permissions: users-modify

[InstallDelete]
; program files from an earlier version (never user data, which lives in %LOCALAPPDATA%)
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[Code]
function InitializeUninstall(): Boolean;
begin
  Result := True;
  while (not UninstallSilent) and CheckForMutexes('Local\ShinobiNexusTL.Launcher') do
  begin
    if MsgBox('{#AppName} is running. Close it first (right-click its tray icon, then Quit), then click OK.',
              mbError, MB_OKCANCEL) = IDCANCEL then
    begin
      Result := False;
      Exit;
    end;
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    DataDir := ExpandConstant('{localappdata}\ShinobiNexusTL');
    if (DirExists(DataDir) or DirExists(ExpandConstant('{app}\translations')) or DirExists(ExpandConstant('{app}\pictures')))
       and (not UninstallSilent) then
      if MsgBox('Also delete your settings, dictionary, downloaded models, translation files and pictures?' + #13#10#13#10 + DataDir,
                mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      begin
        DelTree(DataDir, True, True, True);
        DelTree(ExpandConstant('{app}\translations'), True, True, True);
        DelTree(ExpandConstant('{app}\pictures'), True, True, True);
        RemoveDir(ExpandConstant('{app}'));
      end;
  end;
end;
