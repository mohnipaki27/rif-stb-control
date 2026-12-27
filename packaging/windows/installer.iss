; ==============================================================================
;  RR STB Control — Modern Windows Setup Installer (Inno Setup 6)
;  Developed by Ruang Rifai (MIT License)
; ==============================================================================

#define MyAppName "RR STB Control"
#define MyAppVersion "6.1.0"
#define MyAppPublisher "Ruang Rifai"
#define MyAppURL "https://github.com/mohnipaki27/rr-stb-control"
#define MyAppExeName "RR-STB-Control.exe"

[Setup]
AppId={{8F5E3B4A-7C91-4E2D-B6A2-4D9C1F8E2A60}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} v{#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}/issues
AppUpdatesURL={#MyAppURL}/releases
DefaultDirName={autopf}\RR STB Control
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
LicenseFile=..\..\LICENSE
OutputDir=..\..\release_out
OutputBaseFilename=RR-STB-Control-v{#MyAppVersion}-Windows-Setup
SetupIconFile=..\..\assets\rr-stb-control.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
WizardResizable=no
WizardImageFile=wizard_side.bmp
WizardSmallImageFile=wizard_small.bmp
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
DisableProgramGroupPage=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Buat shortcut di Desktop"; GroupDescription: "Shortcut Tambahan:"

[Files]
Source: "..\..\dist\RR-STB-Control\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\assets\rr-stb-control.ico"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\assets\rr-stb-control.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Jalankan {#MyAppName} sekarang"; Flags: nowait postinstall skipifsilent
