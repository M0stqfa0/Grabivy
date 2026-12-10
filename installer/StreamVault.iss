#ifndef MyAppVersion
  #error MyAppVersion must be supplied by the build script.
#endif

#ifndef BundleDir
  #error BundleDir must point to the standalone application folder.
#endif

[Setup]
AppId={{27273B0A-0256-4140-A2BD-E913502F0BF7}
AppName=StreamVault
AppVersion={#MyAppVersion}
AppPublisher=StreamVault
DefaultDirName={localappdata}\Programs\StreamVault
DefaultGroupName=StreamVault
DisableProgramGroupPage=yes
OutputBaseFilename=StreamVault-Setup
UninstallDisplayIcon={app}\StreamVault.exe
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
#ifdef IconFile
SetupIconFile={#IconFile}
#endif

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts"; Flags: unchecked

[Files]
Source: "{#BundleDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\StreamVault"; Filename: "{app}\StreamVault.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\StreamVault"; Filename: "{app}\StreamVault.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\StreamVault.exe"; Description: "Launch StreamVault"; Flags: nowait postinstall skipifsilent
