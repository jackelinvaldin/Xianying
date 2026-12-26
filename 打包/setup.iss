#define AppName "显影"
#define AppVersion "1.0.0"
[Setup]
AppId={{3E0B7E0C-6C55-4B1E-9C0A-7D1F5B2A9E41}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=显影
AppComments=把 HTML 动画逐帧渲染成视频
AppMutex=XianyingRunning
DefaultDirName={localappdata}\Programs\Xianying
DefaultGroupName={#AppName}
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\安装包
OutputBaseFilename=显影_安装程序_{#AppVersion}_x64
SetupIconFile=app.ico
UninstallDisplayIcon={app}\Xianying.exe
UninstallDisplayName={#AppName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
DisableProgramGroupPage=yes
DisableDirPage=no
VersionInfoDescription=显影安装程序
VersionInfoVersion={#AppVersion}.0

[Languages]
Name: "chinesesimp"; MessagesFile: "{#Lang}"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#Dist}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "使用说明_安装版.txt"; DestDir: "{app}"; DestName: "使用说明.txt"; Flags: ignoreversion
Source: "第三方组件说明.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\Xianying.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\Xianying.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\Xianying.exe"; Description: "打开显影"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; 只删工具自己的设置和缓存，成片保存在“视频”文件夹，不会动
Type: filesandordirs; Name: "{localappdata}\Xianying"
