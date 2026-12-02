@echo off
rem Build KL-TCG Studio 2.0: the web interface, then the single exe that embeds it.
setlocal
cd /d "%~dp0"
set "PATH=%LOCALAPPDATA%\KltcgNode\node-v22.12.0-win-x64;%USERPROFILE%\.cargo\bin;%LOCALAPPDATA%\mingw-binutils\bin;%PATH%"

pushd ui
if not exist node_modules (
  call npm ci --no-audit --no-fund || goto :fail
)
call npm run build || goto :fail
popd

cargo build --release || goto :fail
if not exist dist mkdir dist
copy /y target\release\KltcgStudio.exe dist\KltcgStudio.exe >nul || goto :fail
echo.
echo Built dist\KltcgStudio.exe
exit /b 0

:fail
echo Build failed.
exit /b 1
