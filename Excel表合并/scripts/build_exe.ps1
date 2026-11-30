$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root

$py = (Get-Command python).Source
Write-Host "Python: $py"
& $py -m pip install -r requirements.txt
& $py -m pytest -q
if ($LASTEXITCODE -ne 0) {
    throw "tests failed"
}

$icon = Join-Path $root 'app\assets\app.ico'
$args = @(
    '--noconfirm',
    '--clean',
    '--windowed',
    '--onefile',
    '--name', 'Excel字段合并',
    '--icon', $icon,
    '--paths', $root,
    '--add-data', 'app\assets\app.ico;assets',
    '--add-data', 'app\assets\logo.png;assets',
    '--add-data', 'app\assets\logo-256.png;assets',
    '--hidden-import', 'app',
    '--hidden-import', 'app.main',
    '--hidden-import', 'app.ui.window',
    '--hidden-import', 'app.engine.merge',
    '--hidden-import', 'openpyxl',
    '--hidden-import', 'pandas',
    '--collect-submodules', 'openpyxl',
    '--exclude-module', 'matplotlib',
    '--exclude-module', 'scipy',
    '--exclude-module', 'pytest',
    '--exclude-module', 'tkinter',
    '--distpath', 'dist',
    '--workpath', 'build',
    '--specpath', $root,
    'run.py'
)
& $py -m PyInstaller @args
if ($LASTEXITCODE -ne 0) {
    throw "pyinstaller failed"
}

$exe = Join-Path $root 'dist\Excel字段合并.exe'
if (-not (Test-Path -LiteralPath $exe)) {
    throw "exe not found: $exe"
}
Get-Item -LiteralPath $exe | Format-List FullName, Length, LastWriteTime
