@echo off
chcp 65001 >nul
cd /d "%~dp0"
title SubTracker

if exist "%LOCALAPPDATA%\SubTracker-dist\win-unpacked\SubTracker.exe" (
  start "" "%LOCALAPPDATA%\SubTracker-dist\win-unpacked\SubTracker.exe"
  goto :eof
)
if exist "%~dp0release\win-unpacked\SubTracker.exe" (
  start "" "%~dp0release\win-unpacked\SubTracker.exe"
  goto :eof
)
if exist "%~dp0release\SubTracker-portable.exe" (
  start "" "%~dp0release\SubTracker-portable.exe"
  goto :eof
)
if exist "%~dp0release\SubTracker-setup.exe" (
  echo 请运行 release\SubTracker-setup.exe 安装桌面程序
  pause
  goto :eof
)
if exist "%~dp0node_modules\electron\dist\electron.exe" (
  start "" "%~dp0node_modules\electron\dist\electron.exe" "%~dp0"
  goto :eof
)

echo 正在安装桌面程序依赖，请稍候...
call npm install
if exist "%~dp0node_modules\electron\dist\electron.exe" (
  start "" "%~dp0node_modules\electron\dist\electron.exe" "%~dp0"
) else (
  echo 启动失败，请先在本目录运行 npm install
  pause
)
