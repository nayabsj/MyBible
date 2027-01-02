; Per-user installer.  The app keeps user data in {app}\data; neither updating nor
; uninstalling removes it.
#ifndef Version
  #define Version "0.0.0"
#endif

[Setup]
AppId={{8D1C6A52-3E0B-4C4E-9C6B-2B7F4A9E51D3}
AppName=MyBible
AppVersion={#Version}
DefaultDirName={localappdata}\Programs\MyBible
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist\installer
OutputBaseFilename=MyBible-Setup-{#Version}
Compression=lzma2
SolidCompression=yes
CloseApplications=yes
UninstallDisplayIcon={app}\MyBible.exe
SetupIconFile=..\MyBible.ico

[Languages]
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; Libraries of an older version must not linger beside the new ones.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
; Running the built app leaves data beside it, which must never be shipped.
Source: "..\dist\MyBible\*"; DestDir: "{app}"; Excludes: "\data,\data.partial,\webview2,\logs,\updates,\google-client.json,\update-source.json"; Flags: recursesubdirs createallsubdirs ignoreversion
#ifdef ClientFile
; Lets a new computer sign in to Google.  Give the installer to family only.
Source: "{#ClientFile}"; DestDir: "{app}"; DestName: "google-client.json"; Flags: onlyifdoesntexist uninsneveruninstall
#endif

#ifdef UpdateSource
; Where new versions are looked for, so that nobody has to type a link.
Source: "{#UpdateSource}"; DestDir: "{app}"; DestName: "update-source.json"; Flags: ignoreversion
#endif

[Icons]
Name: "{autoprograms}\MyBible"; Filename: "{app}\MyBible.exe"
Name: "{autodesktop}\MyBible"; Filename: "{app}\MyBible.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\MyBible.exe"; Description: "{cm:LaunchProgram,MyBible}"; Flags: nowait postinstall skipifsilent

[Code]
// The app writes beside itself, which Windows does not allow under Program Files.
function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if (CurPageID = wpSelectDir) and (Pos('\program files', Lowercase(WizardDirValue)) > 0) then
  begin
    MsgBox('Program Files 아래에는 설치할 수 없습니다.' + #13#10 + 'D:\MyBible 같은 폴더를 골라 주세요.', mbError, MB_OK);
    Result := False;
  end;
end;
