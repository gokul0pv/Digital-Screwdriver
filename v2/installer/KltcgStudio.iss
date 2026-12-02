; KL-TCG Studio 2.0 setup. Built by ..\package.bat (Inno Setup 6).
; Carries the offline Microsoft Edge WebView2 Runtime and installs it only when the PC lacks it,
; so stations without internet still get a working window.

#ifndef AppVersion
  #define AppVersion "2.0.0"
#endif
#ifndef WebView2Installer
  #define WebView2Installer "MicrosoftEdgeWebView2RuntimeInstallerX64.exe"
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
; the WebView2 installer is already compressed; solid mode would only slow setup down
SolidCompression=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
; admin by default (WebView2 then installs for every user); "Only for me" works without admin
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=dialog commandline
CloseApplications=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\KltcgStudio.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#WebView2Installer}"; DestName: "MicrosoftEdgeWebView2RuntimeInstallerX64.exe"; Flags: dontcopy noencryption

[Icons]
Name: "{group}\KL-TCG Studio"; Filename: "{app}\KltcgStudio.exe"
Name: "{group}\Uninstall KL-TCG Studio"; Filename: "{uninstallexe}"
Name: "{autodesktop}\KL-TCG Studio"; Filename: "{app}\KltcgStudio.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\KltcgStudio.exe"; Description: "{cm:LaunchProgram,KL-TCG Studio}"; Flags: nowait postinstall skipifsilent

[Code]
const
  WebView2Key = 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

function GoodVersion(Root: Integer; Key: String): Boolean;
var
  Version: String;
begin
  Result := RegQueryStringValue(Root, Key, 'pv', Version) and (Version <> '') and (Version <> '0.0.0.0');
end;

{ Microsoft's documented check: per-machine (32-bit registry view) or per-user 'pv' value }
function WebView2Installed(): Boolean;
begin
  Result := GoodVersion(HKLM32, WebView2Key) or GoodVersion(HKLM64, WebView2Key)
    or GoodVersion(HKCU, 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}');
end;

procedure InstallWebView2();
var
  Installer: String;
  Code: Integer;
begin
  { /ForceWebView2=1 runs the bundled installer even when the runtime is present (setup testing) }
  if WebView2Installed() and (ExpandConstant('{param:ForceWebView2|0}') <> '1') then begin
    Log('WebView2 Runtime already installed');
    Exit;
  end;
  WizardForm.StatusLabel.Caption := 'Installing the Microsoft Edge WebView2 Runtime (this can take a minute)...';
  WizardForm.ProgressGauge.Style := npbstMarquee;
  try
    ExtractTemporaryFile('MicrosoftEdgeWebView2RuntimeInstallerX64.exe');
    Installer := ExpandConstant('{tmp}\MicrosoftEdgeWebView2RuntimeInstallerX64.exe');
    if not Exec(Installer, '/silent /install', '', SW_HIDE, ewWaitUntilTerminated, Code) then
      Log(Format('WebView2 installer did not start: %s', [SysErrorMessage(Code)]))
    else
      Log(Format('WebView2 installer exit code %d', [Code]));
    DeleteFile(Installer);
  finally
    WizardForm.ProgressGauge.Style := npbstNormal;
  end;
  if not WebView2Installed() then
    SuppressibleMsgBox('KL-TCG Studio is installed, but the Microsoft Edge WebView2 Runtime could not be installed.' + #13#10#13#10 +
      'The window will not open until it is installed. Run this setup again as administrator, ' +
      'or install the WebView2 Runtime from https://developer.microsoft.com/microsoft-edge/webview2/',
      mbError, MB_OK, IDOK);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    InstallWebView2();
end;
