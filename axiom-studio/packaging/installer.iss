; Inno Setup script: ONE installer for Axiom Studio with every engine inside (nothing else to download or install)
; Build: ISCC.exe /DAppVer=0.1.0 installer.iss   (the release workflow passes the version)
; Silent install:   AxiomStudio-Setup-<ver>.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART [/DIR="D:\Axiom Studio"] [/TASKS="desktopicon,wslsetup"]
; Silent uninstall: "C:\Program Files\Axiom Studio\unins000.exe" /VERYSILENT /SUPPRESSMSGBOXES [/PURGE]   (/PURGE also removes settings and the saved API key)

; Version from the command line, or a development default
#ifndef AppVer
; Default version when built by hand
#define AppVer "0.1.0"
; End of the version default
#endif

[Setup]
; Fixed id so new versions upgrade the old one in place (never change it)
AppId={{6F1C2B7E-6A43-4C1D-9C55-3A71D0E5B2C4}
; Product name
AppName=Axiom Studio
; Version shown in Apps and Features
AppVersion={#AppVer}
; Publisher line in Apps and Features
AppPublisher=Axiom Studio (personal build)
; Install folder
DefaultDirName={autopf}\Axiom Studio
; Start menu group
DefaultGroupName=Axiom Studio
; Output file name
OutputBaseFilename=AxiomStudio-Setup-{#AppVer}
; Output folder
OutputDir=..\dist\installer
; 64-bit only
ArchitecturesAllowed=x64compatible
; Install as a 64-bit program
ArchitecturesInstallIn64BitMode=x64compatible
; Program Files needs admin rights
PrivilegesRequired=admin
; Licence shown during install
LicenseFile=..\LICENSE-NOTICE.txt
; Strong, multi-threaded compression
Compression=lzma2/normal
; One solid archive (smaller)
SolidCompression=yes
; Compress in a separate process so the big build does not run out of memory
LZMAUseSeparateProcess=yes
; Use several threads
LZMANumBlockThreads=4
; The install is many GB, and GitHub release files must be under 2 GB: split into Setup.exe plus Setup-1.bin, Setup-2.bin, ...
DiskSpanning=yes
; Largest slice Inno allows (about 1.95 GiB)
DiskSliceSize=2100000000
; Uninstaller shows the app name
UninstallDisplayName=Axiom Studio
; Icon in Apps and Features
UninstallDisplayIcon={app}\Axiom Studio.exe
; Close a running Axiom Studio before upgrading
CloseApplications=yes
; Show the folder page even on upgrade, so the user sees where the many GB go
DisableDirPage=no

[Tasks]
; Desktop shortcut (on by default)
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"
; Unpack the Linux engines into WSL 2 at the end (only works if WSL 2 is already on; otherwise the setup window explains how)
Name: "wslsetup"; Description: "Set up ROS 2, Gazebo and OpenFOAM now (needs WSL 2; about 10 minutes)"; GroupDescription: "Linux engines:"

[Files]
; The PyInstaller output folder (Axiom Studio.exe and Axiom Engine Setup.exe)
Source: "..\dist\Axiom Studio\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion createallsubdirs
; Every engine except the Linux root file system (already compressed, so it is stored as is below)
Source: "..\engines\*"; DestDir: "{app}\engines"; Excludes: "\wsl\rootfs\*"; Flags: recursesubdirs ignoreversion createallsubdirs
; The Linux root file system for WSL 2 (gzip already, so no second compression)
Source: "..\engines\wsl\rootfs\*"; DestDir: "{app}\engines\wsl\rootfs"; Flags: ignoreversion nocompression skipifsourcedoesntexist
; Notices next to the program too
Source: "..\engines\THIRD_PARTY_NOTICES.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
; Start menu: the app
Name: "{group}\Axiom Studio"; Filename: "{app}\Axiom Studio.exe"
; Start menu: engine check and Linux engine setup
Name: "{group}\Axiom Engine Setup and Check"; Filename: "{app}\Axiom Engine Setup.exe"
; Start menu: notices
Name: "{group}\Third-party notices"; Filename: "{app}\THIRD_PARTY_NOTICES.txt"
; Start menu: uninstall
Name: "{group}\Uninstall Axiom Studio"; Filename: "{uninstallexe}"
; Desktop shortcut, if chosen
Name: "{autodesktop}\Axiom Studio"; Filename: "{app}\Axiom Studio.exe"; Tasks: desktopicon

[Run]
; Silent installs: import the Linux engines if WSL 2 is already on (never turns WSL on, never fails the install)
Filename: "{app}\Axiom Engine Setup.exe"; Parameters: "--install-wsl --quiet"; Tasks: wslsetup; Flags: runhidden waituntilterminated; Check: WizardSilent; StatusMsg: "Setting up the Linux engines (ROS 2, Gazebo, OpenFOAM)..."
; Silent installs: write the first engine check report to %LOCALAPPDATA%\Axiom Studio\engine-check.json
Filename: "{app}\Axiom Engine Setup.exe"; Parameters: "--self-check"; Flags: runhidden waituntilterminated; Check: WizardSilent; StatusMsg: "Checking the engines..."
; Normal installs with the Linux engines task: open the engine check window, which starts the WSL set-up with a progress bar
Filename: "{app}\Axiom Engine Setup.exe"; Parameters: "--auto-wsl"; Description: "Check the engines and set up the Linux engines"; Tasks: wslsetup; Flags: postinstall nowait skipifsilent
; Normal installs without that task: open the engine check window only
Filename: "{app}\Axiom Engine Setup.exe"; Description: "Check the engines"; Tasks: not wslsetup; Flags: postinstall nowait skipifsilent
; Offer to start the app at the end
Filename: "{app}\Axiom Studio.exe"; Description: "Start Axiom Studio"; Flags: postinstall nowait skipifsilent unchecked

[UninstallDelete]
; Anything the app or the engines wrote into the install folder (caches, logs, compiled Python)
Type: filesandordirs; Name: "{app}"

[Code]
// True when the user asked for a full clean-up (silent: /PURGE on the uninstaller command line)
var PurgeUserData: Boolean;

// Look for a switch such as /PURGE on the command line
function HasSwitch(const Name: String): Boolean;
var I: Integer;
begin
  // Not found yet
  Result := False;
  // Check every argument
  for I := 1 to ParamCount do
    // Case-insensitive match
    if CompareText(ParamStr(I), Name) = 0 then Result := True;
end;

// Before uninstalling: ask whether to remove the user's settings too (projects elsewhere are never touched)
function InitializeUninstall(): Boolean;
begin
  // Silent: only with /PURGE
  PurgeUserData := HasSwitch('/PURGE');
  // Interactive: ask
  if not UninstallSilent() then
    // Default answer is No, so nothing personal is removed by accident
    PurgeUserData := MsgBox('Also remove your Axiom Studio settings, saved API key and scratch project?' + #13#10 + 'Project folders you saved elsewhere are not touched.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
  // Go on with the uninstall
  Result := True;
end;

// During uninstall, before files are deleted: remove the WSL distro and, if asked, the user data
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var Code: Integer;
begin
  // Just before Inno deletes the files (the setup program still exists here)
  if CurUninstallStep = usUninstall then
  begin
    // Unregister the AxiomStudio WSL distro and delete its disk
    Exec(ExpandConstant('{app}\Axiom Engine Setup.exe'), '--remove-wsl', '', SW_HIDE, ewWaitUntilTerminated, Code);
    // Settings, saved API key, engine check report, if the user said yes
    if PurgeUserData then
      // Run the clean-up
      Exec(ExpandConstant('{app}\Axiom Engine Setup.exe'), '--purge-user-data', '', SW_HIDE, ewWaitUntilTerminated, Code);
  end;
  // After the files are gone: remove the per-user engine data folder (WSL disk folder, check report)
  if CurUninstallStep = usPostUninstall then
    // %LOCALAPPDATA%\Axiom Studio holds only engine data, never projects
    DelTree(ExpandConstant('{localappdata}\Axiom Studio'), True, True, True);
end;
