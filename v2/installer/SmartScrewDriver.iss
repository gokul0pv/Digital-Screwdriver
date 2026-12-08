; Smart Screw Driver 2.0 setup (formerly KL-TCG Studio; same AppId, so it updates an old install in place). Built by ..\package.bat (Inno Setup 6).
; The app is one self-contained exe (native Slint window, software rendering): nothing else is
; installed and no runtime is needed.

#ifndef AppVersion
  #define AppVersion "2.0.0"
#endif

[Setup]
AppId={{DABEA727-5834-41BA-8909-12FA570FAAF1}
AppName=Smart Screw Driver
AppVersion={#AppVersion}
AppVerName=Smart Screw Driver {#AppVersion}
AppPublisher=Gokul PV (Flex)
DefaultDirName={autopf}\Smart Screw Driver
DefaultGroupName=Smart Screw Driver
DisableProgramGroupPage=yes
UninstallDisplayIcon={app}\SmartScrewDriver.exe
SetupIconFile=..\assets\app.ico
OutputDir=..\dist
OutputBaseFilename=SmartScrewDriver-{#AppVersion}-Setup
Compression=lzma2/max
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
; admin by default (installs for every user); "Only for me" works without admin
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=dialog commandline
CloseApplications=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Dirs]
; the controller logs and CSV files are written next to the exe: every user may write here,
; and an uninstall keeps them
Name: "{app}\logs"; Permissions: users-modify; Flags: uninsneveruninstall
Name: "{app}\XMLFiles"; Permissions: users-modify; Flags: uninsneveruninstall

[InstallDelete]
; what the KL-TCG Studio setup left behind (an update keeps the old folder, logs and XML files)
Type: files; Name: "{app}\KltcgStudio.exe"
Type: files; Name: "{group}\KL-TCG Studio.lnk"
Type: files; Name: "{group}\Uninstall KL-TCG Studio.lnk"
Type: files; Name: "{autodesktop}\KL-TCG Studio.lnk"

[Files]
Source: "..\dist\SmartScrewDriver.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Smart Screw Driver"; Filename: "{app}\SmartScrewDriver.exe"
Name: "{group}\Uninstall Smart Screw Driver"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Smart Screw Driver"; Filename: "{app}\SmartScrewDriver.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\SmartScrewDriver.exe"; Description: "{cm:LaunchProgram,Smart Screw Driver}"; Flags: nowait postinstall skipifsilent
