[Setup]
AppId=VoiceInk.Desktop
AppName=声笺
AppVersion=0.5.2
AppVerName=声笺 0.5.2
AppPublisher=Voice Ink
DefaultDirName={localappdata}\Programs\VoiceInk
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
AppMutex=Local\VoiceInkLabDesktopV1
SetupIconFile=brand.ico
UninstallDisplayName=声笺
UninstallDisplayIcon={app}\VoiceInk.exe
OutputDir=release
OutputBaseFilename=VoiceInk-Setup-0.5.2
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
VersionInfoVersion=0.5.2.0
VersionInfoProductName=声笺
VersionInfoDescription=声笺 · Windows 语音输入
ChangesAssociations=yes
CloseApplications=no

[Tasks]
Name: desktopicon; Description: "创建桌面快捷方式"
Name: autostart; Description: "登录 Windows 时自动在托盘启动"

[Files]
Source: "release\current-pc\*"; DestDir: "{app}"; Excludes: "__pycache__\*,*.pyc,*.pyo,vendor\bin\*,vendor\comtypes\test\*"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userdesktop}\声笺"; Filename: "{%USERPROFILE}\miniconda3\pythonw.exe"; Parameters: "-E -B -X utf8 ""{app}\app.py"""; WorkingDir: "{app}"; IconFilename: "{app}\VoiceInk.exe"; AppUserModelID: "VoiceInk.Desktop"; Comment: "声笺 · 语音输入"; Tasks: desktopicon
Name: "{userprograms}\声笺"; Filename: "{%USERPROFILE}\miniconda3\pythonw.exe"; Parameters: "-E -B -X utf8 ""{app}\app.py"""; WorkingDir: "{app}"; IconFilename: "{app}\VoiceInk.exe"; AppUserModelID: "VoiceInk.Desktop"; Comment: "声笺 · 语音输入"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "声笺"; ValueData: """{%USERPROFILE}\miniconda3\pythonw.exe"" -E -B -X utf8 ""{app}\app.py"" --tray"; Flags: uninsdeletevalue; Tasks: autostart
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "声笺"; Flags: deletevalue; Tasks: not autostart
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\App Paths\VoiceInk.exe"; ValueType: string; ValueName: ""; ValueData: "{app}\VoiceInk.exe"; Flags: uninsdeletekey

[Run]
Filename: "{%USERPROFILE}\miniconda3\pythonw.exe"; Parameters: "-E -B -X utf8 ""{app}\app.py"""; WorkingDir: "{app}"; Description: "启动声笺"; Flags: postinstall nowait skipifsilent

[Code]
function InitializeSetup(): Boolean;
begin
  Result := FileExists(ExpandConstant('{%USERPROFILE}\miniconda3\pythonw.exe'));
  if not Result then
    MsgBox('本机版需要用户目录中的 Miniconda 运行环境。', mbError, MB_OK);
end;
