@echo off
rem Build KL-TCG Studio 2.0: one exe with the controller service and the native Slint window.
setlocal
cd /d "%~dp0"
set "PATH=%USERPROFILE%\.cargo\bin;%LOCALAPPDATA%\mingw-binutils\bin;%PATH%"

cargo build --release || goto :fail
if not exist dist mkdir dist
copy /y target\release\KltcgStudio.exe dist\KltcgStudio.exe >nul || goto :fail
echo.
echo Built dist\KltcgStudio.exe
exit /b 0

:fail
echo Build failed.
exit /b 1
