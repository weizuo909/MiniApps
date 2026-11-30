@echo off
chcp 65001 >nul
cd /d "%~dp0"

taskkill /f /im SubTracker.exe >nul 2>&1
taskkill /f /im SubTracker-portable.exe >nul 2>&1

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$root = (Get-Item -LiteralPath '%~dp0').FullName; Get-CimInstance Win32_Process | Where-Object { $_.Name -match 'electron' -and $_.CommandLine -like ('*' + $root + '*') } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"

for /f "tokens=5" %%a in ('netstat -aon ^| findstr :3456 ^| findstr LISTENING') do taskkill /f /pid %%a >nul 2>&1
echo SubTracker 已停止。
timeout /t 2 >nul
