[Setup]
AppId={{9B2D7E41-6A3C-4F8B-B1D2-0C3E4F5A6B7C}
AppName=喵管家（独立版）
AppVersion=1.0
AppPublisher=WeChat Butler
DefaultDirName={localappdata}\WeChatButlerStandalone
DefaultGroupName=喵管家（独立版）
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
; 强制显示"选择安装位置"页面，允许用户自主选择安装目录
DisableDirPage=no
UsePreviousAppDir=no
OutputDir=installer_out
OutputBaseFilename=WeChatButler_Standalone_Setup
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
SetupIconFile=app.ico
ArchitecturesAllowed=x64compatible
UninstallDisplayIcon={app}\WeChatButler.exe

[Files]
; 独立运行环境（PyInstaller 产物：exe + _internal 内含 Python 与全部依赖）
Source: "dist\WeChatButler\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
; 无 Key 的干净配置（安装为 butler_config.json）
Source: "butler_config.package.json"; DestDir: "{app}"; DestName: "butler_config.json"; Flags: ignoreversion
Source: "butler_config.example.json"; DestDir: "{app}"; Flags: ignoreversion
Source: "README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "app.ico"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{userdesktop}\喵管家（独立版）"; Filename: "{app}\WeChatButler.exe"; WorkingDir: "{app}"; IconFilename: "{app}\app.ico"
Name: "{userprograms}\喵管家（独立版）"; Filename: "{app}\WeChatButler.exe"; WorkingDir: "{app}"; IconFilename: "{app}\app.ico"
Name: "{userprograms}\卸载喵管家（独立版）"; Filename: "{uninstallexe}"; IconFilename: "{app}\app.ico"

[Run]
Filename: "{app}\WeChatButler.exe"; Description: "立即启动喵管家"; Flags: nowait postinstall skipifsilent