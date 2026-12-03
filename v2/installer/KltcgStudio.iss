; KL-TCG Studio 2.0 setup. Built by ..\package.bat (Inno Setup 6).
; The app is one self-contained exe (native Slint window, software rendering): nothing else is
; installed and no runtime is needed.

#ifndef AppVersion
  #define AppVersion "2.0.0"
#endif

[Setup]
AppId={{DABEA727-5834-41BA-8909-12FA570FAAF1}
AppName=KL-TCG Studio
AppVersion={#AppVersion}
AppVerName=KL-TCG Studio {#AppVersion}
AppPublisher=KL-TCG Studio
DefaultDirName={autopf}\KL-TCG Studio
DefaultGroupName=KL-TCG Studio
DisableProgramGroupPage=yes
UninstallDisplayIcon={app}\KltcgStudio.exe
SetupIconFile=..\assets\studio.ico
OutputDir=..\dist
OutputBaseFilename=KltcgStudio-{#AppVersion}-Setup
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

[Files]
Source: "..\dist\KltcgStudio.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\KL-TCG Studio"; Filename: "{app}\KltcgStudio.exe"
Name: "{group}\Uninstall KL-TCG Studio"; Filename: "{uninstallexe}"
Name: "{autodesktop}\KL-TCG Studio"; Filename: "{app}\KltcgStudio.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\KltcgStudio.exe"; Description: "{cm:LaunchProgram,KL-TCG Studio}"; Flags: nowait postinstall skipifsilent
