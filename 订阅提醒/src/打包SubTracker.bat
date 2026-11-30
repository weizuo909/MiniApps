@echo off
chcp 65001 >nul
cd /d "%~dp0"
set CSC_IDENTITY_AUTO_DISCOVERY=false
set ELECTRON_MIRROR=https://npmmirror.com/mirrors/electron/
set ELECTRON_BUILDER_BINARIES_MIRROR=https://npmmirror.com/mirrors/electron-builder-binaries/
set OUT=%LOCALAPPDATA%\SubTracker-dist

if not exist node_modules\electron-builder (
  call npm install
)

echo 正在打包到 %OUT% ...
call npx electron-builder --win --config.directories.output="%OUT%"
if errorlevel 1 (
  echo 打包失败
  pause
  exit /b 1
)

if not exist "%~dp0release" mkdir "%~dp0release"
copy /y "%OUT%\SubTracker-setup.exe" "%~dp0release\SubTracker-setup.exe" >nul
copy /y "%OUT%\SubTracker-portable.exe" "%~dp0release\SubTracker-portable.exe" >nul
echo.
echo 完成:
echo   安装包: %~dp0release\SubTracker-setup.exe
echo   绿色版: %~dp0release\SubTracker-portable.exe
echo   运行目录: %OUT%\win-unpacked\SubTracker.exe
pause
