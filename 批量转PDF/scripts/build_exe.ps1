$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root

$py = (Get-Command python).Source
Write-Host "Python: $py"
& $py -m pip install -r requirements.txt
& $py -m pytest tests
if ($LASTEXITCODE -ne 0) {
    throw "tests failed"
}
& $py (Join-Path $PSScriptRoot 'build_exe.py')
if ($LASTEXITCODE -ne 0) {
    throw "pyinstaller failed"
}
