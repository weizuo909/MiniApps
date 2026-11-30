#Requires -Version 5.1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "==> Check Python..." -ForegroundColor Cyan
python --version

Write-Host "==> Install PyInstaller / Pillow..." -ForegroundColor Cyan
python -m pip install -U pip pyinstaller pillow

Write-Host "==> Generate icon..." -ForegroundColor Cyan
python create_icon.py

$name = "ExamEnvSetup"
Write-Host "==> Build single-file EXE with icon..." -ForegroundColor Cyan
python -m PyInstaller `
  --noconfirm `
  --clean `
  --onefile `
  --windowed `
  --name $name `
  --icon app.ico `
  --add-data "app.ico;." `
  exam_prep.py

$exe = Join-Path $PSScriptRoot "dist\$name.exe"
if (-not (Test-Path $exe)) {
  Write-Host "Output EXE not found." -ForegroundColor Red
  exit 1
}

# Chinese-friendly copy
$cn = Join-Path $PSScriptRoot "dist\考试环境一键配置工具.exe"
Copy-Item -Force $exe $cn

Write-Host ""
Write-Host "Single-file EXE ready (no extra folders needed to run):" -ForegroundColor Green
Write-Host "  $exe"
Write-Host "  $cn"
Write-Host "Tip: right-click -> Run as administrator" -ForegroundColor Green
