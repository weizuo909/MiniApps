@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist "运行环境预装.exe" (
  powershell -Command "Start-Process -FilePath '%~dp0运行环境预装.exe' -Verb RunAs"
) else if exist "dist\运行环境预装.exe" (
  powershell -Command "Start-Process -FilePath '%~dp0dist\运行环境预装.exe' -Verb RunAs"
) else (
  echo 未找到 运行环境预装.exe，请先运行 build.ps1 打包。
  pause
)
