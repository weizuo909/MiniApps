@echo off
chcp 65001 >nul
setlocal
set "PY=python"
cd /d "%~dp0"

echo [1/5] Logo...
"%PY%" make_logo.py
if errorlevel 1 goto :err

echo [2/5] Build GUI onefile (ZhStamp)...
"%PY%" -m PyInstaller --noconfirm --clean --name "ZhStamp" --onefile --windowed --icon "assets\logo.ico" --add-data "assets;assets" --hidden-import customtkinter --hidden-import PIL --hidden-import page_watermark --hidden-import stamp_engine --hidden-import launcher --hidden-import watermark_overlay --hidden-import manifest_util --collect-all customtkinter main.py
if errorlevel 1 goto :err

echo [3/5] Build lightweight runtime launcher (ZhStampRT)...
"%PY%" -m PyInstaller --noconfirm --clean --name "ZhStampRT" --onefile --windowed --icon "assets\logo.ico" --hidden-import PIL --hidden-import stamp_engine --hidden-import launcher --hidden-import watermark_overlay launcher_main.py
if errorlevel 1 goto :err

echo [4/5] Build tiny entry stub (ZhStampStub)...
set "CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%CSC%" set "CSC=%WINDIR%\Microsoft.NET\Framework\v4.0.30319\csc.exe"
"%CSC%" /nologo /target:winexe /optimize+ /platform:anycpu /reference:System.Windows.Forms.dll /out:"tools\ZhStampStub.exe" "tools\ZhStampStub.cs"
if errorlevel 1 goto :err

echo [5/5] Copy outputs...
set "OUT=%~dp0.."
if not exist "%OUT%" mkdir "%OUT%"
copy /Y "dist\ZhStamp.exe" "%OUT%\版权钢印.exe" >nul
copy /Y "dist\ZhStampRT.exe" "%OUT%\zhstamp_rt.exe" >nul
copy /Y "tools\ZhStampStub.exe" "%OUT%\ZhStampStub.exe" >nul
if exist "assets\logo.png" copy /Y "assets\logo.png" "%OUT%\版权钢印.png" >nul
if exist "assets\logo.ico" copy /Y "assets\logo.ico" "%OUT%\版权钢印.ico" >nul

echo.
echo BUILD OK
echo   %OUT%\版权钢印.exe
echo   %OUT%\zhstamp_rt.exe
echo   %OUT%\ZhStampStub.exe
exit /b 0

:err
echo BUILD FAILED
exit /b 1
