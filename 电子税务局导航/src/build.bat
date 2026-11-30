@echo off
chcp 65001 >nul
setlocal
set "PY=python"
cd /d "%~dp0"
"%PY%" "%~dp0build.py"
exit /b %ERRORLEVEL%