$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
$programRoot = Split-Path -Parent (Split-Path -Parent $projectRoot)
$manifestPath = Join-Path $PSScriptRoot "Cargo.toml"
$targetDirectory = Join-Path $projectRoot "src-tauri\target"
$outputPath = Join-Path $targetDirectory "release\promptbook-studio-launcher.exe"
$appOutputPath = Join-Path $targetDirectory "release\promptbook-studio.exe"
$launcherName = "PromptBook Studio " + [char]0x542F + [char]0x52A8 + [char]0x5668 + ".exe"
$destinationPath = Join-Path $programRoot $launcherName

$npmCommand = Get-Command npm.cmd -ErrorAction SilentlyContinue
if ($null -ne $npmCommand) {
    $npmPath = $npmCommand.Source
} else {
    $npmPath = "C:\Program Files\nodejs\npm.cmd"
}

if (-not (Test-Path -LiteralPath $npmPath -PathType Leaf)) {
    throw "npm.cmd was not found. Install Node.js first."
}

$cargoCommand = Get-Command cargo.exe -ErrorAction SilentlyContinue
if ($null -ne $cargoCommand) {
    $cargoPath = $cargoCommand.Source
} else {
    $cargoPath = Join-Path $env:USERPROFILE ".cargo\bin\cargo.exe"
}

if (-not (Test-Path -LiteralPath $cargoPath -PathType Leaf)) {
    throw "cargo.exe was not found. Install the Rust toolchain first."
}

$previousTargetDirectory = $env:CARGO_TARGET_DIR
$previousPathValue = $env:PATH
try {
    $env:CARGO_TARGET_DIR = $targetDirectory
    $buildPathParts = @(
        (Split-Path -Parent $cargoPath)
        (Split-Path -Parent $npmPath)
        $previousPathValue
    )
    $env:PATH = $buildPathParts -join [IO.Path]::PathSeparator
    Push-Location $projectRoot
    try {
        & $npmPath run tauri build -- --no-bundle
        if ($LASTEXITCODE -ne 0) {
            throw "PromptBook Studio build failed. npm exit code: $LASTEXITCODE"
        }
    } finally {
        Pop-Location
    }
    & $cargoPath build --manifest-path $manifestPath --release
    if ($LASTEXITCODE -ne 0) {
        throw "Launcher build failed. Cargo exit code: $LASTEXITCODE"
    }
} finally {
    $env:PATH = $previousPathValue
    if ($null -eq $previousTargetDirectory) {
        Remove-Item Env:CARGO_TARGET_DIR -ErrorAction SilentlyContinue
    } else {
        $env:CARGO_TARGET_DIR = $previousTargetDirectory
    }
}

if (-not (Test-Path -LiteralPath $appOutputPath -PathType Leaf)) {
    throw "Compiled PromptBook Studio was not found: $appOutputPath"
}
Copy-Item -LiteralPath $outputPath -Destination $destinationPath -Force
Write-Host "PromptBook Studio generated: $appOutputPath"
Write-Host "Launcher generated: $destinationPath"
