[Setup]
AppId={{E7C1A9B2-3D4F-4A6B-9C8D-5E6F7A8B9C0D}
AppName=喵管家
AppVersion=1.0
AppPublisher=WeChat Butler
DefaultDirName={localappdata}\WeChatButler
DefaultGroupName=喵管家
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=installer_out
OutputBaseFilename=WeChatButler_Setup
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
UninstallDisplayIcon={app}\WeChatButler.exe

[Files]
Source: "WeChatButler.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "butler\*"; DestDir: "{app}\butler"; Flags: recursesubdirs createallsubdirs ignoreversion; Excludes: "__pycache__,*.pyc"
Source: "scripts\*"; DestDir: "{app}\scripts"; Flags: recursesubdirs createallsubdirs ignoreversion; Excludes: "__pycache__,*.pyc"
Source: ".venv\*"; DestDir: "{app}\.venv"; Flags: recursesubdirs createallsubdirs ignoreversion; Excludes: "__pycache__,*.pyc"
; 发布包只带"干净配置"：不含 api_key / owners / 名单，首次启动在网页里自行填写。
; 切勿把本地含真实密钥的 butler_config.json 打进安装包。
Source: "butler_config.package.json"; DestDir: "{app}"; DestName: "butler_config.json"; Flags: ignoreversion
Source: "butler_config.example.json"; DestDir: "{app}"; Flags: ignoreversion
Source: "requirements.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "LICENSE"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{userdesktop}\喵管家"; Filename: "{app}\WeChatButler.exe"; WorkingDir: "{app}"
Name: "{userprograms}\喵管家"; Filename: "{app}\WeChatButler.exe"; WorkingDir: "{app}"
Name: "{userprograms}\卸载喵管家"; Filename: "{uninstallexe}"

[Run]
Filename: "{app}\WeChatButler.exe"; Description: "立即启动喵管家"; Flags: nowait postinstall skipifsilent