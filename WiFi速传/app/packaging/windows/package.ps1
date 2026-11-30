# SPDX-FileCopyrightText: 2026 WiFi速传 contributors
# SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL

param(
    [string]$Version = '2026.08.31.1',
    [string]$CraftRoot = 'C:\CraftRoot',
    [string]$IsccPath = '',
    [switch]$SkipBuild
)

$ErrorActionPreference = 'Stop'
$sourceRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$generatedRoot = Join-Path $env:LOCALAPPDATA 'WiFiSpeedTransfer\build-mirror'
$compiledStageRoot = Join-Path $generatedRoot 'stage'
$stageRoot = Join-Path $generatedRoot 'runtime'
$releaseRoot = Join-Path $sourceRoot 'release'

function New-IcoFromPngs([string]$Destination, [string]$IconsRoot) {
    $sizes = @(32, 48, 64, 128, 256)
    $images = foreach ($size in $sizes) {
        $path = Join-Path $IconsRoot "$size-apps-wifispeedtransfer.png"
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
            throw "Installer icon source is missing: $path"
        }
        [pscustomobject]@{ Size = $size; Bytes = [IO.File]::ReadAllBytes($path) }
    }
    $stream = [IO.File]::Open($Destination, [IO.FileMode]::Create, [IO.FileAccess]::Write, [IO.FileShare]::None)
    try {
        $writer = [IO.BinaryWriter]::new($stream)
        $writer.Write([uint16]0)
        $writer.Write([uint16]1)
        $writer.Write([uint16]$images.Count)
        $offset = 6 + 16 * $images.Count
        foreach ($image in $images) {
            $dimension = if ($image.Size -eq 256) { 0 } else { $image.Size }
            $writer.Write([byte]$dimension)
            $writer.Write([byte]$dimension)
            $writer.Write([byte]0)
            $writer.Write([byte]0)
            $writer.Write([uint16]1)
            $writer.Write([uint16]32)
            $writer.Write([uint32]$image.Bytes.Length)
            $writer.Write([uint32]$offset)
            $offset += $image.Bytes.Length
        }
        foreach ($image in $images) {
            $writer.Write($image.Bytes)
        }
        $writer.Flush()
    } finally {
        $stream.Dispose()
    }
}

if (-not $SkipBuild) {
    & (Join-Path $PSScriptRoot 'build.ps1') -CraftRoot $CraftRoot -Version $Version
}
if (-not (Test-Path -LiteralPath $compiledStageRoot -PathType Container)) {
    throw "Compiled stage directory not found: $compiledStageRoot"
}
& (Join-Path $PSScriptRoot 'deploy-runtime.ps1') -CraftRoot $CraftRoot -SourceStage $compiledStageRoot -RuntimeStage $stageRoot
New-Item -ItemType Directory -Path $releaseRoot -Force | Out-Null

$dirtyTracked = (& git -C $sourceRoot status --porcelain --untracked-files=normal)
if ($LASTEXITCODE -ne 0) {
    throw 'Unable to inspect source repository before creating release artifacts.'
}
if ($dirtyTracked) {
    throw 'The source tree has uncommitted files. Commit the exact build first so the GPL source archive matches the binaries.'
}

New-IcoFromPngs (Join-Path $stageRoot 'icon.ico') (Join-Path $sourceRoot 'icons\windows')

$portablePath = Join-Path $releaseRoot "WiFiSpeedTransfer-$Version-win-x64-portable.zip"
$setupPath = Join-Path $releaseRoot "WiFiSpeedTransfer-$Version-win-x64-setup.exe"
$sourceArchive = Join-Path $releaseRoot "WiFiSpeedTransfer-$Version-source.zip"
$manifestPath = Join-Path $releaseRoot "SHA256SUMS-$Version.txt"
foreach ($oldOutput in @($portablePath, $setupPath, $sourceArchive, $manifestPath)) {
    if (Test-Path -LiteralPath $oldOutput -PathType Leaf) {
        Remove-Item -LiteralPath $oldOutput -Force
    }
}
Compress-Archive -Path (Join-Path $stageRoot '*') -DestinationPath $portablePath -CompressionLevel Optimal -Force

if (-not $IsccPath) {
    $candidates = @(
        (Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe'),
        (Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe')
    )
    $IsccPath = $candidates | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
}
if (-not $IsccPath) {
    throw 'Inno Setup 6 compiler not found. Install Inno Setup or pass -IsccPath.'
}

& $IsccPath (Join-Path $PSScriptRoot 'WiFiSpeedTransfer.iss') "/DSourceDir=$stageRoot" "/DOutputDir=$releaseRoot" "/DAppVersion=$Version"
if ($LASTEXITCODE -ne 0) {
    throw "Inno Setup failed with exit code $LASTEXITCODE"
}
if (-not (Test-Path -LiteralPath $setupPath -PathType Leaf)) {
    throw "Inno Setup reported success but the installer is missing: $setupPath"
}

& git -C $sourceRoot archive --format=zip --output=$sourceArchive HEAD
if ($LASTEXITCODE -ne 0) {
    throw 'Creating the corresponding-source archive failed.'
}

$lines = @($portablePath, $setupPath, $sourceArchive) |
    ForEach-Object { Get-Item -LiteralPath $_ } |
    Sort-Object Name |
    ForEach-Object { "{0}  {1}" -f (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant(), $_.Name }
[IO.File]::WriteAllLines($manifestPath, $lines, [Text.UTF8Encoding]::new($false))

Write-Host "Packages completed: $releaseRoot"
