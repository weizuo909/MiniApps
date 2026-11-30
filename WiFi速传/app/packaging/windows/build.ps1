# SPDX-FileCopyrightText: 2026 KDE Connect Hotkeys contributors
# SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL

param(
    [string]$CraftRoot = 'C:\CraftRoot',
    [string]$Configuration = 'RelWithDebInfo',
    [string]$Version = '2026.08.31.1',
    [switch]$SkipDependencies
)

$ErrorActionPreference = 'Stop'
$sourceRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$localRoot = Join-Path $env:LOCALAPPDATA 'WiFiSpeedTransfer'
$sourceMirror = Join-Path $localRoot 'source-mirror'
$generatedRoot = Join-Path $localRoot 'build-mirror'
$buildRoot = Join-Path $generatedRoot 'windows-x64'
$stageRoot = Join-Path $generatedRoot 'stage'
$expectedBuildRoot = [IO.Path]::GetFullPath($generatedRoot)
$craftEnvironment = Join-Path $CraftRoot 'craft\craftenv.ps1'

New-Item -ItemType Directory -Path $localRoot -Force | Out-Null
$resolvedLocalRoot = (Resolve-Path -LiteralPath $localRoot).Path
$fullMirror = [IO.Path]::GetFullPath($sourceMirror)
if (-not $fullMirror.StartsWith($resolvedLocalRoot + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
    throw "Refusing to mirror outside the local WiFiSpeedTransfer build root: $sourceMirror"
}

# Dropbox exposes hydrated files as cloud reparse points. CMake's Windows
# installer can mistake those for symbolic links, so build from a disposable
# normal-file mirror. /MIR only targets the verified LocalAppData directory.
& robocopy $sourceRoot $sourceMirror /MIR /COPY:DAT /DCOPY:DAT /R:2 /W:1 /NFL /NDL /NJH /NJS /NP /XD .git build release .codex-backups /XF .git
$robocopyExit = $LASTEXITCODE
if ($robocopyExit -ge 8) {
    throw "Creating the local source mirror failed with robocopy exit code $robocopyExit"
}

if (-not (Test-Path -LiteralPath $craftEnvironment -PathType Leaf)) {
    throw "KDE Craft not found: $craftEnvironment"
}

# craftenv starts with the `cls` alias. Clear-Host throws before craftenv can
# initialise the environment when this script is run with redirected output.
# Temporarily shadow that alias with a no-op so CI and packaging builds use the
# exact same environment setup as an interactive terminal.
$savedErrorPreference = $ErrorActionPreference
$savedLocation = Get-Location
$savedClsAlias = Get-Alias -Name cls -ErrorAction SilentlyContinue
try {
    if ($savedClsAlias) {
        Remove-Item -LiteralPath Alias:cls -Force
    }
    function cls {}
    $ErrorActionPreference = 'SilentlyContinue'
    . $craftEnvironment
} finally {
    Remove-Item -LiteralPath Function:cls -Force -ErrorAction SilentlyContinue
    if ($savedClsAlias) {
        Set-Alias -Name cls -Value $savedClsAlias.Definition -Scope Script
    }
    $ErrorActionPreference = $savedErrorPreference
    Set-Location $savedLocation
}

if (-not $SkipDependencies) {
    craft --install-deps kde/applications/kdeconnect-kde
    if ($LASTEXITCODE -ne 0) {
        throw "KDE Craft dependency installation failed with exit code $LASTEXITCODE"
    }
}

if (-not ([IO.Path]::GetFullPath($stageRoot).StartsWith($expectedBuildRoot + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase))) {
    throw "Refusing to clean staging directory outside the source build tree: $stageRoot"
}
if (Test-Path -LiteralPath $stageRoot) {
    Remove-Item -LiteralPath $stageRoot -Recurse -Force
}

New-Item -ItemType Directory -Path $buildRoot -Force | Out-Null
New-Item -ItemType Directory -Path $stageRoot -Force | Out-Null

cmake -S $sourceMirror -B $buildRoot -G Ninja `
    "-DCMAKE_BUILD_TYPE=$Configuration" `
    "-DCMAKE_INSTALL_PREFIX=$stageRoot" `
    "-DOPENSSL_ROOT_DIR=$CraftRoot" `
    -DBUILD_TESTING=ON `
    -DBLUETOOTH_ENABLED=OFF `
    -DKDECONNECT_WINDOWS_CUSTOM=ON `
    "-DKDECONNECT_CUSTOM_VERSION=$Version"
if ($LASTEXITCODE -ne 0) {
    throw "CMake configure failed with exit code $LASTEXITCODE"
}

cmake --build $buildRoot --parallel
if ($LASTEXITCODE -ne 0) {
    throw "Build failed with exit code $LASTEXITCODE"
}

ctest --test-dir $buildRoot --output-on-failure
if ($LASTEXITCODE -ne 0) {
    throw "Tests failed with exit code $LASTEXITCODE"
}

cmake --install $buildRoot
if ($LASTEXITCODE -ne 0) {
    throw "Install staging failed with exit code $LASTEXITCODE"
}

Write-Host "Build and tests completed: $stageRoot"
