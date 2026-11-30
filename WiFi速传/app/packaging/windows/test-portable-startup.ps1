# SPDX-FileCopyrightText: 2026 KDE Connect Hotkeys contributors
# SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL

param(
    [Parameter(Mandatory = $true)]
    [string]$RuntimeStage,
    [int]$StableSeconds = 8
)

$ErrorActionPreference = 'Stop'
$RuntimeStage = [IO.Path]::GetFullPath($RuntimeStage)
$launcher = Join-Path $RuntimeStage 'WiFiSpeedTransfer.exe'
$expectedPaths = @(
    (Join-Path $RuntimeStage 'bin\kdeconnect-indicator.exe'),
    (Join-Path $RuntimeStage 'bin\kdeconnectd.exe'),
    (Join-Path $RuntimeStage 'bin\dbus-daemon.exe')
)

function Get-RuntimeProcesses {
    @(Get-CimInstance Win32_Process | Where-Object {
        $_.ExecutablePath -and
        $_.ExecutablePath.StartsWith($RuntimeStage + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)
    })
}

if (-not (Test-Path -LiteralPath $launcher -PathType Leaf)) {
    throw "Portable launcher is missing: $launcher"
}
$existing = @(Get-RuntimeProcesses)
if ($existing.Count -gt 0) {
    throw "Portable startup test requires a stopped runtime: $([string]::Join(', ', $existing.Name))"
}

$launcherProcess = $null
try {
    $launcherProcess = Start-Process -FilePath $launcher -ArgumentList '--background' -PassThru
    $deadline = (Get-Date).AddSeconds($StableSeconds)
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Milliseconds 250
        $launcherProcess.Refresh()
        if ($launcherProcess.HasExited -and $launcherProcess.ExitCode -ne 0) {
            throw "Portable launcher exited with code $($launcherProcess.ExitCode)"
        }
    }

    $runningPaths = @(Get-RuntimeProcesses | ForEach-Object { [IO.Path]::GetFullPath($_.ExecutablePath) })
    $missing = @($expectedPaths | Where-Object { $_ -notin $runningPaths })
    if ($missing.Count -gt 0) {
        throw "Portable runtime did not remain alive for $StableSeconds seconds. Missing: $([string]::Join(', ', $missing))"
    }

    Write-Host "Portable startup smoke test passed: indicator, daemon and D-Bus remained alive for $StableSeconds seconds."
} finally {
    # These are test-owned processes and are selected by their fully resolved
    # path, so no installed or user-launched KDE Connect process is touched.
    Get-RuntimeProcesses | ForEach-Object {
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    }
}
