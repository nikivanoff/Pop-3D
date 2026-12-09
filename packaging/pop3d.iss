; Pop 3D installer (Inno Setup 6). Built by packaging\build.ps1, which passes /DAppVersion and, for a signed
; release, /DSign plus a sign tool named "popsign". Installs for the current user; no admin rights needed.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
; /DTestBuild makes an installer with its own identity ("Pop 3D test"), so installing and uninstalling it
; never touches the registry entries or shortcuts of a real install on the same PC.
#ifdef TestBuild
  #define AppName "Pop 3D test"
  #define AppGuid "{{5C0E2B7A-6D1F-4E63-9A3B-2F8D41C7E905}"
  #define MenuKey "Pop3DTest"
#else
  #define AppName "Pop 3D"
  #define AppGuid "{{0999AB0D-F047-4F0C-AD27-91E8AECC7597}"
  #define MenuKey "Pop3D"
#endif

[Setup]
AppId={#AppGuid}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Nik Ivanoff
AppPublisherURL=https://github.com/nikivanoff/Pop-3D
VersionInfoVersion={#AppVersion}
VersionInfoDescription=Pop 3D Setup
DefaultDirName={localappdata}\Programs\Pop 3D
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
#ifdef TestBuild
OutputBaseFilename=Pop-3D-Setup-{#AppVersion}-test
#else
OutputBaseFilename=Pop-3D-Setup-{#AppVersion}
#endif
SetupIconFile=..\assets\pop3d.ico
UninstallDisplayIcon={app}\Pop 3D.exe
UninstallDisplayName={#AppName}
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
CloseApplications=yes
; tells Explorer to reload file associations, or the right-click entry doesn't show until the next sign-in
ChangesAssociations=yes
#ifdef Sign
SignTool=popsign
SignedUninstaller=yes
#endif

[Tasks]
Name: "contextmenu"; Description: "Add ""Convert to 3D with Pop 3D"" to the right-click menu of videos"
Name: "desktopicon"; Description: "Put a Pop 3D icon on the desktop"; Flags: unchecked
Name: "ffmpeg"; Description: "Install ffmpeg, which Pop 3D needs to read and write video (download, about 200 MB)"; Check: NeedsFfmpeg

[Files]
Source: "..\dist\Pop 3D\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\Pop 3D.exe"; AppUserModelID: "Pop3D.App"; Comment: "Turn any video into 3D"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\Pop 3D.exe"; AppUserModelID: "Pop3D.App"; Tasks: desktopicon

[Registry]
; One entry per video type. (An entry on the "video" group as a whole is simpler, but Windows doesn't show it
; on every PC, depending on which player owns the file types.)
#dim VideoExts[13] {"mp4", "mkv", "mov", "avi", "webm", "m4v", "wmv", "mpg", "mpeg", "ts", "m2ts", "flv", "3gp"}
#define I
#sub MenuEntry
Root: HKCU; Subkey: "Software\Classes\SystemFileAssociations\.{#VideoExts[I]}\shell\{#MenuKey}"; ValueType: string; ValueData: "Convert to 3D with {#AppName}"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKCU; Subkey: "Software\Classes\SystemFileAssociations\.{#VideoExts[I]}\shell\{#MenuKey}"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\Pop 3D.exe"""; Tasks: contextmenu
Root: HKCU; Subkey: "Software\Classes\SystemFileAssociations\.{#VideoExts[I]}\shell\{#MenuKey}\command"; ValueType: string; ValueData: """{app}\Pop 3D.exe"" ""%1"""; Tasks: contextmenu
#endsub
#for {I = 0; I < 13; I++} MenuEntry

[Run]
Filename: "{localappdata}\Microsoft\WindowsApps\winget.exe"; Parameters: "install -e --id Gyan.FFmpeg --accept-source-agreements --accept-package-agreements"; StatusMsg: "Installing ffmpeg..."; Tasks: ffmpeg; Check: HasWinget
Filename: "{app}\Pop 3D.exe"; Description: "Open Pop 3D"; Flags: nowait postinstall skipifsilent

[UninstallRun]
; ask a running Pop 3D to close (it refuses while a video is converting)
Filename: "{app}\python\python.exe"; Parameters: "-c ""import urllib.request as u;u.urlopen(u.Request('http://127.0.0.1:8765/api/shutdown',data=b'{{}',method='POST'),timeout=3)"""; Flags: runhidden; RunOnceId: "ClosePop3D"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\app"

[Code]
function OnPath(const Name: String): Boolean;
begin
  Result := FileSearch(Name, GetEnv('PATH')) <> '';
end;

function HasWinget(): Boolean;
begin
  Result := FileExists(ExpandConstant('{localappdata}\Microsoft\WindowsApps\winget.exe'));
end;

function NeedsFfmpeg(): Boolean;
begin
  Result := HasWinget() and not OnPath('ffmpeg.exe')
            and not FileExists(ExpandConstant('{localappdata}\Microsoft\WinGet\Links\ffmpeg.exe'));
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  // 1.0.0 put the right-click entry on the "video" group; it now goes on each video type
  if CurStep = ssInstall then
    RegDeleteKeyIncludingSubkeys(HKCU, 'Software\Classes\SystemFileAssociations\video\shell\{#MenuKey}');
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Data: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    Data := ExpandConstant('{localappdata}\pop3d');
    if DirExists(Data) and not UninstallSilent() then
      if MsgBox('Also remove Pop 3D''s downloaded 3D converter, your saved tuning and sample frames?' + #13#10 + #13#10 +
                Data + #13#10 + #13#10 + 'Your converted videos are not touched.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelTree(Data, True, True, True);
  end;
end;
