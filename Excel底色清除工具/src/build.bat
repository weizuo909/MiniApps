@echo off
chcp 65001 >nul
setlocal
set "PY=python"
cd /d "%~dp0"

echo [1/2] PyInstaller package (onefile)...
"%PY%" -m PyInstaller --noconfirm --clean --name "Excel底色清除工具" --windowed --onefile --icon "assets\logo.ico" --add-data "assets;assets" --hidden-import lxml.etree --collect-all lxml clear_excel_fill.py
if errorlevel 1 goto :err

echo [2/2] Copy to MiniApps folder...
set "OUT=%~dp0.."
if exist "%OUT%\Excel底色清除工具.zhstamp.json" (
  copy /Y "dist\Excel底色清除工具.exe" "%OUT%\Excel底色清除工具.zhcore.exe" >nul
) else (
  copy /Y "dist\Excel底色清除工具.exe" "%OUT%\Excel底色清除工具.exe" >nul
)
if exist "assets\logo.png" copy /Y "assets\logo.png" "%OUT%\Excel底色清除工具.png" >nul
if exist "assets\logo.ico" copy /Y "assets\logo.ico" "%OUT%\Excel底色清除工具.ico" >nul
if exist "assets\logo.png" copy /Y "assets\logo.png" "%OUT%\logo.png" >nul
if exist "assets\logo.ico" copy /Y "assets\logo.ico" "%OUT%\logo.ico" >nul

echo.
echo Build OK
exit /b 0

:err
echo BUILD FAILED
exit /b 1
