[Setup]
AppName=clickyar
AppVersion=1.0
DefaultDirName={autopf}\clickyar
DefaultGroupName=clickyar
OutputDir=output
OutputBaseFilename=clickyarSetup
SetupIconFile=clickyar.ico
UninstallDisplayIcon={app}\clickyar.exe
Compression=lzma2
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Files]
Source: "dist\clickyar\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\clickyar"; Filename: "{app}\clickyar.exe"
Name: "{autodesktop}\clickyar"; Filename: "{app}\clickyar.exe"

[Run]
Filename: "{app}\clickyar.exe"; Description: "Run clickyar"; Flags: nowait postinstall skipifsilent
