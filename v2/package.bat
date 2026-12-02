@echo off
rem Build dist\KltcgStudio-<version>-Setup.exe: the app plus the offline WebView2 Runtime,
rem which setup installs only on PCs that do not have it.
rem   package.bat          build the exe first, then the setup
rem   package.bat nobuild  reuse dist\KltcgStudio.exe
setlocal
cd /d "%~dp0"

if /i not "%~1"=="nobuild" (
  call build.bat || exit /b 1
)
if not exist dist\KltcgStudio.exe (
  echo dist\KltcgStudio.exe is missing. Run build.bat first.
  exit /b 1
)

rem Inno Setup 6: KLTCG_ISCC, the private copy, or a normal install
set "ISCC=%KLTCG_ISCC%"
if not defined ISCC if exist "%LOCALAPPDATA%\KltcgInno\ISCC.exe" set "ISCC=%LOCALAPPDATA%\KltcgInno\ISCC.exe"
if not defined ISCC if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not defined ISCC (
  echo Inno Setup 6 not found. Install it, or set KLTCG_ISCC to ISCC.exe.
  exit /b 1
)

rem offline WebView2 Runtime (x64 Evergreen Standalone), cached between builds
set "CACHE=%LOCALAPPDATA%\KltcgDownloads"
set "WV2=%CACHE%\MicrosoftEdgeWebView2RuntimeInstallerX64.exe"
if not exist "%CACHE%" mkdir "%CACHE%"
if not exist "%WV2%" (
  echo Downloading the WebView2 Runtime offline installer, about 290 MB...
  curl -fSL --retry 3 -o "%WV2%.part" "https://go.microsoft.com/fwlink/?linkid=2124701" || goto :dlfail
  move /y "%WV2%.part" "%WV2%" >nul || goto :dlfail
)
powershell -NoProfile -Command "$s = Get-AuthenticodeSignature -LiteralPath $env:WV2; if ($s.Status -ne 'Valid' -or $s.SignerCertificate.Subject -notmatch 'O=Microsoft Corporation') { Write-Host ('WebView2 installer signature: ' + $s.Status + ' ' + $s.SignerCertificate.Subject); exit 1 }" || (
  echo The cached WebView2 installer is not a valid Microsoft-signed file. Deleting it; run again.
  del /f "%WV2%"
  exit /b 1
)

for /f "tokens=2 delims==" %%v in ('findstr /b /c:"version" Cargo.toml') do set "VER=%%~v"
set "VER=%VER: =%"
set "VER=%VER:"=%"

"%ISCC%" /Q /DAppVersion=%VER% "/DWebView2Installer=%WV2%" installer\KltcgStudio.iss || (
  echo Setup build failed.
  exit /b 1
)
echo.
echo Built dist\KltcgStudio-%VER%-Setup.exe
exit /b 0

:dlfail
if exist "%WV2%.part" del /f "%WV2%.part"
echo Download failed.
exit /b 1
