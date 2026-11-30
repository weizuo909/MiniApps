@echo off
chcp 65001 >nul
setlocal
set "PY=python"
cd /d "%~dp0"

echo [0/3] Generate logo...
"%PY%" make_logo.py
if errorlevel 1 goto :err

echo [1/3] PyInstaller package (onefile, slim)...
"%PY%" -m PyInstaller --noconfirm --clean --name "文字批量替换工具" --windowed --onefile --icon "assets\logo.ico" --add-data "assets;assets" --hidden-import tkinterdnd2 --hidden-import win32com --hidden-import win32com.client --hidden-import pythoncom --hidden-import pywintypes --collect-all customtkinter --collect-all tkinterdnd2 --exclude-module torch --exclude-module torchvision --exclude-module torchaudio --exclude-module tensorflow --exclude-module scipy --exclude-module pandas --exclude-module matplotlib --exclude-module onnxruntime --exclude-module sympy --exclude-module pytest --exclude-module IPython --exclude-module notebook --exclude-module cv2 --exclude-module sklearn --exclude-module transformers --exclude-module numba --exclude-module llvmlite --exclude-module openpyxl --exclude-module docx main.py
if errorlevel 1 goto :err

echo [2/3] Copy to MiniApps folder...
set "OUT=%~dp0.."
copy /Y "dist\文字批量替换工具.exe" "%OUT%\文字批量替换工具.exe" >nul
if exist "assets\logo.png" copy /Y "assets\logo.png" "%OUT%\文字批量替换工具.png" >nul
if exist "assets\logo.ico" copy /Y "assets\logo.ico" "%OUT%\文字批量替换工具.ico" >nul
if exist "assets\logo.png" copy /Y "assets\logo.png" "%OUT%\logo.png" >nul
if exist "assets\logo.ico" copy /Y "assets\logo.ico" "%OUT%\logo.ico" >nul

echo.
echo Build OK: %OUT%\文字批量替换工具.exe
exit /b 0

:err
echo BUILD FAILED
exit /b 1
