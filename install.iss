; ============================================================================
;  install.iss —— Inno Setup 安装包脚本（「源码 + 内置 .venv」版，开发/自用分发用）
;
;  文件作用：把项目源码、butler 包、脚本、内置 .venv 打成一个 Setup.exe，
;            用户双击安装即可用，不要求目标机器装过 Python。
;
;  与 install_standalone.iss 的区别（两个 iss 别搞混）：
;    install.iss             装「源码目录 + .venv」，本就是完整的 Python 环境，
;                            体积大但装完即用，适合给会改代码的人。
;    install_standalone.iss  装「PyInstaller 打出来的 onedir 产物」，即编译后的 exe，
;                            用户看不到源码，适合给最终用户。
;
;  关键行说明：
;    PrivilegesRequired=lowest + DefaultDirName={localappdata}\WeChatButler
;       装到当前用户目录，不需要管理员权限，也不会因 Program Files 只读导致
;       写不了 butler_data / memory（这点很关键：数据目录必须可写）。
;
;    [Files] 里 butler_config.json 的来源是 **butler_config.package.json**：
;       包里的配置永远不含真实 api_key，安装后用户自己填。
;       绝不直接把开发机的 butler_config.json 打进安装包——那会把密钥发出去。
;
;    Excludes: "__pycache__,*.pyc"  —— .venv 和脚本里都排除字节码缓存，减小体积。
;
;  打包流程：
;    1. 先按 WeChatButler.spec 或直接备好 WeChatButler.exe 与 .venv；
;    2. Inno Setup 编译本文件 → installer_out\WeChatButler_Setup.exe
; ============================================================================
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