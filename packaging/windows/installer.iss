; ==============================================================================
;  RIF STB Control — Modern Windows Setup Installer (Inno Setup 6)
;  Developed by Ruang Rifai (MIT License)
; ==============================================================================

#define MyAppName "RIF STB Control"
#define MyAppVersion "8.2.0"
#define MyAppPublisher "Ruang Rifai"
#define MyAppURL "https://github.com/mohnipaki27/rif-stb-control"
#define MyAppExeName "RIF-STB-Control.exe"

[Setup]
AppId={{8F5E3B4A-7C91-4E2D-B6A2-4D9C1F8E2A60}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} v{#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}/issues
AppUpdatesURL={#MyAppURL}/releases
DefaultDirName={autopf}\RIF STB Control
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
LicenseFile=..\..\LICENSE
OutputDir=..\..\release_out
OutputBaseFilename=RIF-STB-Control-v{#MyAppVersion}-Windows-Setup
SetupIconFile=..\..\assets\rif-stb-control.ico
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
Source: "..\..\dist\RIF-STB-Control\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\assets\rif-stb-control.ico"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\assets\rif-stb-control.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\tools\tailscale-setup-latest.exe"; Description: "Pasang Tailscale + Tailscale CLI Windows (untuk remote STB beda Wi-Fi / beda kota)"; Flags: nowait postinstall shellexec skipifsilent; Check: not IsTailscaleInstalled
Filename: "{app}\{#MyAppExeName}"; Description: "Jalankan {#MyAppName} sekarang"; Flags: nowait postinstall skipifsilent

[Code]
function IsTailscaleInstalled: Boolean;
begin
  Result := FileExists(ExpandConstant('{commonpf64}\Tailscale\tailscale.exe'))
         or FileExists(ExpandConstant('{commonpf}\Tailscale\tailscale.exe'))
         or FileExists('C:\Program Files\Tailscale\tailscale.exe');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  { Silently stop running RIF-STB-Control & background adb.exe so in-place upgrades never hit "File in use" }
  Exec('taskkill.exe', '/F /IM RIF-STB-Control.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec('taskkill.exe', '/F /IM adb.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Sleep(400);
  Result := '';
end;
