@echo off
chcp 65001 >nul
setlocal
set "PY=python"
cd /d "%~dp0"

echo [1/3] Generate logo...
"%PY%" make_logo.py
if errorlevel 1 goto :err

echo [2/3] PyInstaller package...
"%PY%" -m PyInstaller --noconfirm --clean --name "SumCombo" --windowed --icon "assets\logo.ico" --add-data "assets;assets" --hidden-import customtkinter --hidden-import PIL --hidden-import openpyxl --collect-all customtkinter main.py
if errorlevel 1 goto :err

echo [3/3] Copy to MiniApps folder...
set "OUT=%~dp0.."
if not exist "%OUT%" mkdir "%OUT%"
copy /Y "dist\SumCombo\SumCombo.exe" "%OUT%\凑数大师.exe" >nul
if exist "assets\logo.png" copy /Y "assets\logo.png" "%OUT%\凑数大师.png" >nul
if exist "assets\logo.ico" copy /Y "assets\logo.ico" "%OUT%\凑数大师.ico" >nul
xcopy /E /I /Y "dist\SumCombo\_internal" "%OUT%\_internal" >nul

echo.
echo Build OK: %OUT%\凑数大师.exe
exit /b 0

:err
echo BUILD FAILED
exit /b 1
