; Windows per-user installer. Configuration and catalogues are deliberately
; outside the install directory and are not removed by uninstalling.
#define MyAppName "orbit_calc"
#define MyAppVersion "3.0-preview4"
#define MyAppPublisher "Fernando Mazzone"
#ifndef BundleDir
  #define BundleDir "..\dist\orbit_calc_windows"
#endif
#ifndef OutputPath
  #define OutputPath "..\dist"
#endif

[Setup]
AppId={{A16B2C85-0DEE-42C3-ABF8-D425A53C0601}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\orbit_calc
DefaultGroupName=orbit_calc
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir={#OutputPath}
OutputBaseFilename=orbit-calc_{#MyAppVersion}_windows_x64
SetupIconFile=orbit_calc.ico
UninstallDisplayIcon={app}\orbit_calc.exe
Compression=lzma2
SolidCompression=yes
CloseApplications=yes
RestartApplications=no
DisableProgramGroupPage=yes
WizardStyle=modern
VersionInfoVersion=3.0.0.4

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#BundleDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\orbit_calc"; Filename: "{app}\orbit_calc.exe"
Name: "{autodesktop}\orbit_calc"; Filename: "{app}\orbit_calc.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\orbit_calc.exe"; Description: "{cm:LaunchProgram,orbit_calc}"; Flags: nowait postinstall skipifsilent

; No UninstallDelete sections for appdata, data folders, or user-selected paths.
