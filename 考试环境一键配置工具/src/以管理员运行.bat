@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist "dist\ExamEnvSetup.exe" (
  powershell -Command "Start-Process -FilePath '%~dp0dist\ExamEnvSetup.exe' -Verb RunAs"
) else if exist "ExamEnvSetup.exe" (
  powershell -Command "Start-Process -FilePath '%~dp0ExamEnvSetup.exe' -Verb RunAs"
) else (
  echo 未找到 ExamEnvSetup.exe，请先运行 build.ps1 打包。
  pause
)
