#Requires -Version 5.1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$Python = "python"

Write-Host "==> Check Python..." -ForegroundColor Cyan
& $Python --version

Write-Host "==> Install PyInstaller / Pillow..." -ForegroundColor Cyan
# 不要升级本机 Pillow：批量归正已打包的 _imaging.pyd 必须和主程序版本一致。
& $Python -m pip install "pyinstaller>=6.0" "pillow>=10.0"

$VcRedist = Join-Path $PSScriptRoot "vendor\vc_redist.x64.exe"
if (-not (Test-Path -LiteralPath $VcRedist) -or ((Get-Item -LiteralPath $VcRedist).Length -lt 1MB)) {
    Write-Host "==> Download VC++ redistributable..." -ForegroundColor Cyan
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $VcRedist) | Out-Null
    curl.exe -L --retry 3 --retry-delay 2 -o $VcRedist "https://aka.ms/vs/17/release/vc_redist.x64.exe"
}

Write-Host "==> Generate icon..." -ForegroundColor Cyan
& $Python .\create_icon.py

$Name = "运行环境预装"
Write-Host "==> Build single-file EXE..." -ForegroundColor Cyan
& $Python -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --name $Name `
    --icon app.ico `
    --add-data "vendor\vc_redist.x64.exe;vendor" `
    --add-data "app.ico;." `
    main.py

if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller 构建失败，退出码：$LASTEXITCODE"
}

$Exe = Join-Path $PSScriptRoot "dist\$Name.exe"
if (-not (Test-Path -LiteralPath $Exe)) {
    throw "未找到输出：$Exe"
}

$ProductRoot = [System.IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot))
$RoamingRoot = Join-Path $env:APPDATA "ZhonghanTiandao\PracticeWorkbench\MiniApps\运行环境预装"
$DeskewRoot = Join-Path $env:APPDATA "ZhonghanTiandao\PracticeWorkbench\MiniApps\批量归正"

New-Item -ItemType Directory -Force -Path $ProductRoot | Out-Null
New-Item -ItemType Directory -Force -Path $RoamingRoot | Out-Null

Copy-Item -LiteralPath $Exe -Destination (Join-Path $ProductRoot "$Name.exe") -Force
Copy-Item -LiteralPath $Exe -Destination (Join-Path $RoamingRoot "$Name.exe") -Force
$Duplicate = Join-Path $RoamingRoot "批量归正环境配置.exe"
if (Test-Path -LiteralPath $Duplicate) {
    Remove-Item -LiteralPath $Duplicate -Force
}
if (Test-Path -LiteralPath $DeskewRoot) {
    Copy-Item -LiteralPath $Exe -Destination (Join-Path $DeskewRoot "请先运行-环境配置.exe") -Force
}

foreach ($png in @("app.png")) {
    $src = Join-Path $PSScriptRoot $png
    if (Test-Path -LiteralPath $src) {
        Copy-Item -LiteralPath $src -Destination (Join-Path $ProductRoot "运行环境预装.png") -Force
        Copy-Item -LiteralPath $src -Destination (Join-Path $RoamingRoot "运行环境预装.png") -Force
    }
}
foreach ($ico in @("app.ico")) {
    $src = Join-Path $PSScriptRoot $ico
    if (Test-Path -LiteralPath $src) {
        Copy-Item -LiteralPath $src -Destination (Join-Path $ProductRoot "运行环境预装.ico") -Force
        Copy-Item -LiteralPath $src -Destination (Join-Path $RoamingRoot "运行环境预装.ico") -Force
    }
}

$Readme = Join-Path $PSScriptRoot "使用说明.md"
if (Test-Path -LiteralPath $Readme) {
    Copy-Item -LiteralPath $Readme -Destination (Join-Path $ProductRoot "使用说明.md") -Force
    Copy-Item -LiteralPath $Readme -Destination (Join-Path $RoamingRoot "使用说明.md") -Force
    if (Test-Path -LiteralPath $DeskewRoot) {
        Copy-Item -LiteralPath $Readme -Destination (Join-Path $DeskewRoot "环境配置说明.md") -Force
    }
}

$Bat = Join-Path $PSScriptRoot "以管理员运行.bat"
Copy-Item -LiteralPath $Bat -Destination (Join-Path $ProductRoot "以管理员运行.bat") -Force
Copy-Item -LiteralPath $Bat -Destination (Join-Path $RoamingRoot "以管理员运行.bat") -Force

Write-Host ""
Write-Host "构建完成：" -ForegroundColor Green
Write-Host "  $Exe"
Write-Host "  $ProductRoot\$Name.exe"
Write-Host "  $RoamingRoot\$Name.exe"
if (Test-Path -LiteralPath $DeskewRoot) {
    Write-Host "  $DeskewRoot\请先运行-环境配置.exe"
}
