#ifndef MyAppVersion
  #error MyAppVersion must be supplied by the build script.
#endif

#ifndef BundleDir
  #error BundleDir must point to the standalone application folder.
#endif

[Setup]
AppId={{E483719B-B91D-4148-B825-22BEFE831253}
AppName=Pickup Download Manager
AppVersion={#MyAppVersion}
AppPublisher=Mostafa Yasser (M0stqfa)
AppCopyright=Copyright (c) 2026 Mostafa Yasser (M0stqfa)
VersionInfoCopyright=Copyright (c) 2026 Mostafa Yasser (M0stqfa)
DefaultDirName={localappdata}\Programs\Pickup
DefaultGroupName=Pickup
UsePreviousGroup=no
DisableProgramGroupPage=yes
OutputBaseFilename=PDM-Setup
UninstallDisplayIcon={app}\Pickup.exe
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

[InstallDelete]
Type: files; Name: "{app}\Grabivy.exe"
Type: files; Name: "{app}\_internal\bin\ffmpeg.exe"
Type: files; Name: "{app}\_internal\bin\ffprobe.exe"
Type: files; Name: "{app}\_internal\bin\yt-dlp.exe"
Type: files; Name: "{app}\_internal\bin\gallery-dl.exe"
Type: files; Name: "{app}\_internal\bin\deno.exe"
Type: files; Name: "{app}\_internal\ffmpeg.exe"
Type: files; Name: "{app}\_internal\ffprobe.exe"
Type: files; Name: "{app}\_internal\avcodec-*.dll"
Type: files; Name: "{app}\_internal\avdevice-*.dll"
Type: files; Name: "{app}\_internal\avfilter-*.dll"
Type: files; Name: "{app}\_internal\avformat-*.dll"
Type: files; Name: "{app}\_internal\avutil-*.dll"
Type: files; Name: "{app}\_internal\swresample-*.dll"
Type: files; Name: "{app}\_internal\swscale-*.dll"
Type: filesandordirs; Name: "{app}\_internal\yt_dlp"
Type: filesandordirs; Name: "{app}\_internal\yt_dlp_ejs"
Type: filesandordirs; Name: "{app}\_internal\gallery_dl"
Type: filesandordirs; Name: "{app}\_internal\numpy"
Type: filesandordirs; Name: "{app}\_internal\numpy.libs"

[Icons]
Name: "{group}\Pickup"; Filename: "{app}\Pickup.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\Pickup"; Filename: "{app}\Pickup.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\Pickup.exe"; Description: "Launch Pickup"; Flags: nowait postinstall skipifsilent
