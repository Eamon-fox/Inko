[Setup]
AppId=VoiceInk.Desktop
AppName=Inko
AppVersion=0.5.2
AppVerName=Inko 0.5.2
AppPublisher=Inko
DefaultDirName={localappdata}\Programs\Inko
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
AppMutex=Local\VoiceInkLabDesktopV1
SetupIconFile=brand.ico
UninstallDisplayName=Inko
UninstallDisplayIcon={app}\Inko.exe
OutputDir=release
OutputBaseFilename=Inko-Setup-0.5.2
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
VersionInfoVersion=0.5.2.0
VersionInfoProductName=Inko
VersionInfoDescription=Inko · Windows 语音输入
ChangesAssociations=yes
CloseApplications=no

[Tasks]
Name: desktopicon; Description: "创建桌面快捷方式"
Name: autostart; Description: "登录 Windows 时自动在托盘启动"

[Files]
Source: "release\current-pc\*"; DestDir: "{app}"; Excludes: "__pycache__\*,*.pyc,*.pyo,vendor\bin\*,vendor\comtypes\test\*"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
Type: files; Name: "{userdesktop}\声笺.lnk"; Check: UpgradingLegacy
Type: files; Name: "{userprograms}\声笺.lnk"; Check: UpgradingLegacy
Type: files; Name: "{app}\VoiceInk.exe"; Check: UpgradingLegacy

[Icons]
Name: "{userdesktop}\Inko"; Filename: "{%USERPROFILE}\miniconda3\pythonw.exe"; Parameters: "-E -B -X utf8 ""{app}\app.py"""; WorkingDir: "{app}"; IconFilename: "{app}\Inko.exe"; AppUserModelID: "VoiceInk.Desktop"; Comment: "Inko · 语音输入"; Tasks: desktopicon
Name: "{userprograms}\Inko"; Filename: "{%USERPROFILE}\miniconda3\pythonw.exe"; Parameters: "-E -B -X utf8 ""{app}\app.py"""; WorkingDir: "{app}"; IconFilename: "{app}\Inko.exe"; AppUserModelID: "VoiceInk.Desktop"; Comment: "Inko · 语音输入"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "声笺"; Flags: deletevalue; Check: UpgradingLegacy
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\App Paths\VoiceInk.exe"; Flags: deletekey; Check: UpgradingLegacy
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Inko"; ValueData: """{%USERPROFILE}\miniconda3\pythonw.exe"" -E -B -X utf8 ""{app}\app.py"" --tray"; Flags: uninsdeletevalue; Tasks: autostart
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "Inko"; Flags: deletevalue; Tasks: not autostart
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\App Paths\Inko.exe"; ValueType: string; ValueName: ""; ValueData: "{app}\Inko.exe"; Flags: uninsdeletekey

[Run]
Filename: "{%USERPROFILE}\miniconda3\pythonw.exe"; Parameters: "-E -B -X utf8 ""{app}\app.py"""; WorkingDir: "{app}"; Description: "启动 Inko"; Flags: postinstall nowait skipifsilent

[Code]
function UpgradingLegacy(): Boolean;
begin
  Result := RegKeyExists(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\VoiceInk.Desktop_is1');
end;
function InitializeSetup(): Boolean;
begin
  Result := FileExists(ExpandConstant('{%USERPROFILE}\miniconda3\pythonw.exe'));
  if not Result then
    MsgBox('本机版需要用户目录中的 Miniconda 运行环境。', mbError, MB_OK);
end;
