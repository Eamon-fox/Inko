[Setup]
AppId=VoiceInk.Desktop
AppName=Inko
AppVersion=0.7.0
AppVerName=Inko 0.7.0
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
#ifdef Standalone
OutputBaseFilename=Inko-Windows-x64-0.7.0
#else
OutputBaseFilename=Inko-Setup-0.7.0
#endif
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
VersionInfoVersion=0.7.0.0
VersionInfoProductName=Inko
VersionInfoDescription=Inko · Windows 语音输入
ChangesAssociations=yes
CloseApplications=no

[Tasks]
Name: desktopicon; Description: "创建桌面快捷方式"
Name: autostart; Description: "登录 Windows 时自动在托盘启动"

[Files]
#ifdef Standalone
Source: "release\standalone\Inko\*"; DestDir: "{app}"; Excludes: "__pycache__\*,*.pyo"; Flags: ignoreversion recursesubdirs createallsubdirs
#else
Source: "release\current-pc\*"; DestDir: "{app}"; Excludes: "__pycache__\*,*.pyc,*.pyo,vendor\opencc*\*,vendor\bin\*,vendor\comtypes\test\*"; Flags: ignoreversion recursesubdirs createallsubdirs
#endif

[InstallDelete]
#ifdef Standalone
Type: filesandordirs; Name: "{app}\runtime\faster_whisper"; Check: UpgradingLegacy
Type: filesandordirs; Name: "{app}\runtime\ctranslate2"; Check: UpgradingLegacy
Type: filesandordirs; Name: "{app}\runtime\opencc"; Check: UpgradingLegacy
Type: filesandordirs; Name: "{app}\runtime\av"; Check: UpgradingLegacy
Type: filesandordirs; Name: "{app}\runtime\av.libs"; Check: UpgradingLegacy
Type: filesandordirs; Name: "{app}\runtime\onnxruntime"; Check: UpgradingLegacy
Type: filesandordirs; Name: "{app}\runtime\tokenizers"; Check: UpgradingLegacy
Type: filesandordirs; Name: "{app}\runtime\huggingface_hub"; Check: UpgradingLegacy
#endif
Type: files; Name: "{userdesktop}\声笺.lnk"; Check: UpgradingLegacy
Type: files; Name: "{userprograms}\声笺.lnk"; Check: UpgradingLegacy
Type: files; Name: "{app}\VoiceInk.exe"; Check: UpgradingLegacy

[Icons]
#ifdef Standalone
#define InkoLink 'Filename: "{app}\runtime\pythonw.exe"; Parameters: "-I -B -X utf8 -m frozen"; WorkingDir: "{app}\runtime"; IconFilename: "{app}\Inko.exe"; AppUserModelID: "VoiceInk.Desktop"; Comment: "Inko · 语音输入"'
Name: "{app}\runtime\Inko"; {#InkoLink}
Name: "{app}\runtime\Inko-tray"; Filename: "{app}\runtime\pythonw.exe"; Parameters: "-I -B -X utf8 -m frozen --tray"; WorkingDir: "{app}\runtime"; IconFilename: "{app}\Inko.exe"; AppUserModelID: "VoiceInk.Desktop"; Comment: "Inko · 语音输入"
Name: "{userdesktop}\Inko"; {#InkoLink}; Tasks: desktopicon
#else
Name: "{userdesktop}\Inko"; Filename: "{%USERPROFILE}\miniconda3\pythonw.exe"; Parameters: "-E -B -X utf8 ""{app}\app.py"""; WorkingDir: "{app}"; IconFilename: "{app}\Inko.exe"; AppUserModelID: "VoiceInk.Desktop"; Comment: "Inko · 语音输入"; Tasks: desktopicon
#endif
#ifdef Standalone
Name: "{userprograms}\Inko"; {#InkoLink}
#else
Name: "{userprograms}\Inko"; Filename: "{%USERPROFILE}\miniconda3\pythonw.exe"; Parameters: "-E -B -X utf8 ""{app}\app.py"""; WorkingDir: "{app}"; IconFilename: "{app}\Inko.exe"; AppUserModelID: "VoiceInk.Desktop"; Comment: "Inko · 语音输入"
#endif

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "声笺"; Flags: deletevalue; Check: UpgradingLegacy
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\App Paths\VoiceInk.exe"; Flags: deletekey; Check: UpgradingLegacy
#ifdef Standalone
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Inko"; ValueData: """{app}\runtime\pythonw.exe"" -I -B -X utf8 -m frozen --tray"; Flags: uninsdeletevalue; Tasks: autostart
#else
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Inko"; ValueData: """{%USERPROFILE}\miniconda3\pythonw.exe"" -E -B -X utf8 ""{app}\app.py"" --tray"; Flags: uninsdeletevalue; Tasks: autostart
#endif
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "Inko"; Flags: deletevalue; Tasks: not autostart
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\App Paths\Inko.exe"; ValueType: string; ValueName: ""; ValueData: "{app}\Inko.exe"; Flags: uninsdeletekey

[Run]
#ifdef Standalone
Filename: "{app}\Inko.exe"; WorkingDir: "{app}"; Description: "启动 Inko"; Flags: postinstall nowait skipifsilent
#else
Filename: "{%USERPROFILE}\miniconda3\pythonw.exe"; Parameters: "-E -B -X utf8 ""{app}\app.py"""; WorkingDir: "{app}"; Description: "启动 Inko"; Flags: postinstall nowait skipifsilent
#endif

[Code]
function UpgradingLegacy(): Boolean;
begin
  Result := RegKeyExists(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\VoiceInk.Desktop_is1');
end;
#ifndef Standalone
function InitializeSetup(): Boolean;
begin
  Result := FileExists(ExpandConstant('{%USERPROFILE}\miniconda3\pythonw.exe'));
  if not Result then
    MsgBox('本机版需要用户目录中的 Miniconda 运行环境。', mbError, MB_OK);
end;
#endif
