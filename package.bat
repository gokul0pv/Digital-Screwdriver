@echo off
rem Build dist\SmartScrewDriver-<version>-Setup.exe (Start menu and desktop shortcuts, uninstaller).
rem The exe itself needs nothing installed: copying dist\SmartScrewDriver.exe to a PC is enough.
rem   package.bat          build the exe first, then the setup
rem   package.bat nobuild  reuse dist\SmartScrewDriver.exe
setlocal
cd /d "%~dp0"

if /i not "%~1"=="nobuild" (
  call build.bat || exit /b 1
)
if not exist dist\SmartScrewDriver.exe (
  echo dist\SmartScrewDriver.exe is missing. Run build.bat first.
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

for /f "tokens=2 delims==" %%v in ('findstr /b /c:"version" Cargo.toml') do set "VER=%%~v"
set "VER=%VER: =%"
set "VER=%VER:"=%"

"%ISCC%" /Q /DAppVersion=%VER% installer\SmartScrewDriver.iss || (
  echo Setup build failed.
  exit /b 1
)
echo.
echo Built dist\SmartScrewDriver-%VER%-Setup.exe
exit /b 0
