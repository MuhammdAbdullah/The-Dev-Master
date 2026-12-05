; Inno Setup script: one installer for Axiom Studio (engines folder is added here as they are bundled)
[Setup]
; Product name
AppName=Axiom Studio
; Version shown in Apps and Features
AppVersion=0.1.0
; Install folder
DefaultDirName={autopf}\Axiom Studio
; Start menu group
DefaultGroupName=Axiom Studio
; Output file name
OutputBaseFilename=AxiomStudio-Setup-0.1.0
; Output folder
OutputDir=..\dist\installer
; 64-bit only
ArchitecturesInstallIn64BitMode=x64compatible
; Licence shown during install
LicenseFile=..\LICENSE-NOTICE.txt
; Strong compression
Compression=lzma2
; One solid archive
SolidCompression=yes

[Files]
; The PyInstaller output folder
Source: "..\dist\Axiom Studio\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
; Bundled engines (KiCad, OpenOCD, Arm GCC, QEMU, FreeCAD, ...) go in {app}\engines when packaged
Source: "..\engines\*"; DestDir: "{app}\engines"; Flags: recursesubdirs ignoreversion skipifsourcedoesntexist

[Icons]
; Start menu shortcut
Name: "{group}\Axiom Studio"; Filename: "{app}\Axiom Studio.exe"
; Desktop shortcut
Name: "{autodesktop}\Axiom Studio"; Filename: "{app}\Axiom Studio.exe"

[Run]
; Offer to start the app at the end
Filename: "{app}\Axiom Studio.exe"; Description: "Start Axiom Studio"; Flags: nowait postinstall skipifsilent
