# SPDX-FileCopyrightText: 2026 KDE Connect Hotkeys contributors
# SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL

param(
    [string]$CraftRoot = 'C:\CraftRoot',
    [string]$SourceStage = '',
    [string]$RuntimeStage = ''
)

$ErrorActionPreference = 'Stop'
$sourceRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$buildRoot = [IO.Path]::GetFullPath((Join-Path $env:LOCALAPPDATA 'WiFiSpeedTransfer\build-mirror'))
if (-not $SourceStage) {
    $SourceStage = Join-Path $buildRoot 'stage'
}
if (-not $RuntimeStage) {
    $RuntimeStage = Join-Path $buildRoot 'runtime'
}
$SourceStage = [IO.Path]::GetFullPath($SourceStage)
$RuntimeStage = [IO.Path]::GetFullPath($RuntimeStage)
$craftBin = Join-Path $CraftRoot 'bin'

function Assert-BuildChild([string]$Path, [string]$Purpose) {
    if (-not $Path.StartsWith($buildRoot + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
        throw "$Purpose must stay inside the source build directory: $Path"
    }
}

function Copy-DirectoryContents([string]$Source, [string]$Destination) {
    if (-not (Test-Path -LiteralPath $Source -PathType Container)) {
        return
    }
    New-Item -ItemType Directory -Path $Destination -Force | Out-Null
    Get-ChildItem -LiteralPath $Source -Force | Copy-Item -Destination $Destination -Recurse -Force
}

function Get-PeDependencies([string]$Path) {
    $output = & $script:dumpbin /DEPENDENTS $Path 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw "dumpbin failed for $Path"
    }
    foreach ($line in $output) {
        if ($line -match '^\s*([A-Za-z0-9][A-Za-z0-9._+-]*\.dll)\s*$') {
            $Matches[1]
        }
    }
}

Assert-BuildChild $SourceStage 'Source stage'
Assert-BuildChild $RuntimeStage 'Runtime stage'
if (-not (Test-Path -LiteralPath (Join-Path $SourceStage 'bin\kdeconnect-indicator.exe') -PathType Leaf) -or
    -not (Test-Path -LiteralPath (Join-Path $SourceStage 'bin\kdeconnectd.exe') -PathType Leaf)) {
    throw "Compiled stage is incomplete: $SourceStage"
}
if (Test-Path -LiteralPath $RuntimeStage) {
    Remove-Item -LiteralPath $RuntimeStage -Recurse -Force
}
New-Item -ItemType Directory -Path $RuntimeStage -Force | Out-Null
Copy-DirectoryContents $SourceStage $RuntimeStage

$runtimeBin = Join-Path $RuntimeStage 'bin'
$installedPluginRoot = Join-Path $RuntimeStage 'lib\plugins\kdeconnect'
$runtimePluginRoot = Join-Path $runtimeBin 'kdeconnect'
if (Test-Path -LiteralPath $installedPluginRoot -PathType Container) {
    Copy-DirectoryContents $installedPluginRoot $runtimePluginRoot
}
$runtimeLib = Join-Path $RuntimeStage 'lib'
if (Test-Path -LiteralPath $runtimeLib) {
    Remove-Item -LiteralPath $runtimeLib -Recurse -Force
}

$windeployqt = Join-Path $craftBin 'windeployqt.exe'
if (-not (Test-Path -LiteralPath $windeployqt -PathType Leaf)) {
    throw "windeployqt not found: $windeployqt"
}

& $windeployqt --release --dir $runtimeBin --plugindir $runtimeBin `
    --no-translations --no-system-d3d-compiler --no-system-dxc-compiler `
    --no-opengl-sw --no-compiler-runtime --no-quick-import --no-ffmpeg `
    --openssl-root $CraftRoot `
    --include-plugins qwindows,qmodernwindowsstyle,qnetworklistmanager,qopensslbackend,qschannelbackend,qcertonlybackend,qsvgicon,qsvg,qico,qjpeg,qgif `
    (Join-Path $runtimeBin 'kdeconnect-indicator.exe') (Join-Path $runtimeBin 'kdeconnectd.exe')
if ($LASTEXITCODE -ne 0) {
    throw "windeployqt failed with exit code $LASTEXITCODE"
}

# Qt D-Bus autolaunch needs the daemon beside the application. qdbus is kept
# so upgrades can request an orderly shutdown before using the bounded kill
# fallback.
foreach ($name in @('dbus-daemon.exe', 'qdbus.exe')) {
    $source = Join-Path $craftBin $name
    if (-not (Test-Path -LiteralPath $source -PathType Leaf)) {
        throw "Required D-Bus runtime not found: $source"
    }
    Copy-Item -LiteralPath $source -Destination (Join-Path $runtimeBin $name) -Force
}

$sessionConfig = Join-Path $PSScriptRoot 'dbus-session.conf'
if (-not (Test-Path -LiteralPath $sessionConfig -PathType Leaf)) {
    throw "Portable D-Bus session configuration not found: $sessionConfig"
}
foreach ($destination in @(
    (Join-Path $RuntimeStage 'etc\dbus-1\session.conf'),
    (Join-Path $runtimeBin 'data\dbus-1\session.conf')
)) {
    New-Item -ItemType Directory -Path (Split-Path -Parent $destination) -Force | Out-Null
    Copy-Item -LiteralPath $sessionConfig -Destination $destination -Force
}

# Recursively close every native import. This covers KDE Framework DLLs,
# OpenSSL and the MSVC runtime without copying unrelated Craft packages.
$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
if (-not (Test-Path -LiteralPath $vswhere -PathType Leaf)) {
    throw "Visual Studio locator not found: $vswhere"
}
$vsInstall = (& $vswhere -latest -version '[17.0,18.0)' -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath |
    Where-Object { $_ -and (Test-Path -LiteralPath (Join-Path $_ 'VC\Tools\MSVC') -PathType Container) } |
    Select-Object -First 1)
if (-not $vsInstall) {
    throw 'Visual Studio C++ build tools were not found.'
}
$script:dumpbin = Get-ChildItem -LiteralPath (Join-Path $vsInstall 'VC\Tools\MSVC') -Recurse -Filter dumpbin.exe -File |
    Where-Object { $_.FullName -match '\\bin\\Hostx64\\x64\\dumpbin\.exe$' } |
    Sort-Object FullName -Descending |
    Select-Object -ExpandProperty FullName -First 1
if (-not $script:dumpbin) {
    throw "dumpbin.exe was not found below $vsInstall"
}
$queue = [Collections.Generic.Queue[string]]::new()
$known = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
Get-ChildItem -LiteralPath $runtimeBin -Recurse -File |
    Where-Object { $_.Extension -in @('.exe', '.dll') } |
    ForEach-Object { $queue.Enqueue($_.FullName) }

$systemDirectories = @(
    [Environment]::SystemDirectory,
    (Join-Path $env:WINDIR 'SysWOW64')
) | Where-Object { $_ -and (Test-Path -LiteralPath $_ -PathType Container) }
$unresolved = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)

while ($queue.Count -gt 0) {
    $binary = $queue.Dequeue()
    $binaryKey = [IO.Path]::GetFullPath($binary)
    if (-not $known.Add($binaryKey)) {
        continue
    }
    foreach ($dependency in (Get-PeDependencies $binary)) {
        $localMatch = Get-ChildItem -LiteralPath $runtimeBin -Recurse -File -Filter $dependency -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($localMatch) {
            $queue.Enqueue($localMatch.FullName)
            continue
        }

        $craftMatch = Join-Path $craftBin $dependency
        if (Test-Path -LiteralPath $craftMatch -PathType Leaf) {
            $destination = Join-Path $runtimeBin $dependency
            Copy-Item -LiteralPath $craftMatch -Destination $destination -Force
            $queue.Enqueue($destination)
            continue
        }

        $isSystem = $dependency.StartsWith('api-ms-win-', [StringComparison]::OrdinalIgnoreCase) -or
                    $dependency.StartsWith('ext-ms-win-', [StringComparison]::OrdinalIgnoreCase)
        if (-not $isSystem) {
            foreach ($directory in $systemDirectories) {
                if (Test-Path -LiteralPath (Join-Path $directory $dependency) -PathType Leaf) {
                    $isSystem = $true
                    break
                }
            }
        }
        if (-not $isSystem) {
            [void]$unresolved.Add($dependency)
        }
    }
}

if ($unresolved.Count -gt 0) {
    throw "Unresolved runtime imports: $([string]::Join(', ', ($unresolved | Sort-Object)))"
}

$requiredFiles = @(
    'WiFiSpeedTransfer.exe',
    'bin\kdeconnect-indicator.exe',
    'bin\kdeconnectd.exe',
    'bin\kdeconnectcore.dll',
    'bin\kdeconnect\kdeconnect_reliabletransfer.dll',
    'bin\Qt6Core.dll',
    'bin\Qt6Network.dll',
    'bin\Qt6DBus.dll',
    'bin\platforms\qwindows.dll',
    'bin\tls\qopensslbackend.dll',
    'bin\dbus-daemon.exe',
    'bin\data\dbus-1\session.conf'
)
$missingRequired = @($requiredFiles | Where-Object { -not (Test-Path -LiteralPath (Join-Path $RuntimeStage $_) -PathType Leaf) })
if ($missingRequired.Count -gt 0) {
    throw "Required runtime files are missing: $([string]::Join(', ', $missingRequired))"
}

# The root launcher executes before it can switch to bin/. It must therefore
# never depend on a separately installed Visual C++ redistributable.
$launcherPath = Join-Path $RuntimeStage 'WiFiSpeedTransfer.exe'
$externalLauncherRuntime = @(Get-PeDependencies $launcherPath | Where-Object {
    $_ -match '^(MSVCP|VCRUNTIME|CONCRT|ucrtbase).*\.dll$'
})
if ($externalLauncherRuntime.Count -gt 0) {
    throw "Root launcher depends on an external Visual C++ runtime: $([string]::Join(', ', $externalLauncherRuntime))"
}
$probe = Start-Process -FilePath $launcherPath -ArgumentList '--probe' -Wait -PassThru
if ($probe.ExitCode -ne 0) {
    throw "Root launcher package probe failed with exit code $($probe.ExitCode)"
}

$runtimeFiles = @(Get-ChildItem -LiteralPath $RuntimeStage -Recurse -File)
$runtimeBytes = ($runtimeFiles | Measure-Object Length -Sum).Sum
Write-Host ("Runtime image verified: {0} files, {1:N2} MiB at {2}" -f $runtimeFiles.Count, ($runtimeBytes / 1MB), $RuntimeStage)
