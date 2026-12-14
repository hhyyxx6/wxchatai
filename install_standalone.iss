; ============================================================================
;  install_standalone.iss —— Inno Setup 安装包脚本（「PyInstaller 独立版」）
;
;  文件作用：把 WeChatButler.spec 打出来的 onedir 产物（WeChatButler.exe + _internal）
;            做成安装包。最终用户拿到的是编译后的程序，看不到源码，也不需要装 Python。
;
;  与 install.iss 的区别：那个装「源码 + .venv」，适合会改代码的人；
;                         这个装编译产物，适合普通用户。
;
;  几个刻意的设置：
;    DisableDirPage=no + UsePreviousAppDir=no
;       强制显示"选择安装位置"页，且不沿用上次目录——用户能自己挑装哪儿，
;       重装时不会被旧路径悄悄绑住。
;    PrivilegesRequired=lowest + {localappdata} 默认目录
;       免管理员权限，且保证安装目录可写（butler_data / memory 要往里写）。
;    AppId 与 install.iss 不同：两个版本可以并存，不会互相覆盖卸载信息。
;
;  打包流程：
;    1. pyinstaller WeChatButler.spec      → dist\WeChatButler\
;    2. 把 dist 产物放到本 iss 同级（按 [Files] 里的路径）
;    3. Inno Setup 编译本文件 → installer_out\WeChatButler_Standalone_Setup.exe
; ============================================================================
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