# SPDX-FileCopyrightText: 2026 KDE Connect Hotkeys contributors
# SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL

param(
    [Parameter(Mandatory = $true)][string]$InstallRoot,
    [switch]$AllowExternal
)

$ErrorActionPreference = 'SilentlyContinue'
$resolvedRoot = [IO.Path]::GetFullPath($InstallRoot).TrimEnd('\') + '\'
$names = @('kdeconnect-indicator.exe', 'kdeconnectd.exe', 'dbus-daemon.exe')

# Prefer the application's own D-Bus quit path so journals and sockets close
# cleanly.  The bounded process termination below remains the automatic
# fallback when an older/broken process no longer answers.
$qdbus = Join-Path $resolvedRoot 'bin\qdbus.exe'
if (Test-Path -LiteralPath $qdbus -PathType Leaf) {
    foreach ($service in @('org.kde.kdeconnect.indicator', 'org.kde.kdeconnect.daemon', 'org.kde.kdeconnect')) {
        $request = Start-Process -FilePath $qdbus `
            -ArgumentList @($service, '/MainApplication', 'org.qtproject.Qt.QCoreApplication.quit') `
            -WindowStyle Hidden -PassThru
        if ($request -and -not $request.WaitForExit(2000)) {
            Stop-Process -Id $request.Id -Force -ErrorAction SilentlyContinue
        }
    }
    Start-Sleep -Milliseconds 400
}

$kdeProcesses = @(Get-CimInstance Win32_Process | Where-Object { $_.Name -in $names -and $_.ExecutablePath })
$conflicts = @($kdeProcesses | Where-Object {
    -not ([IO.Path]::GetFullPath($_.ExecutablePath).StartsWith($resolvedRoot, [StringComparison]::OrdinalIgnoreCase))
})
if (-not $AllowExternal -and $conflicts.Count -gt 0) {
    exit 23
}

$owned = $kdeProcesses | Where-Object {
    ([IO.Path]::GetFullPath($_.ExecutablePath).StartsWith($resolvedRoot, [StringComparison]::OrdinalIgnoreCase))
}

foreach ($process in $owned) {
    Stop-Process -Id $process.ProcessId -ErrorAction SilentlyContinue
}

$deadline = [DateTime]::UtcNow.AddSeconds(8)
do {
    $remaining = @($owned | Where-Object { Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue })
    if ($remaining.Count -eq 0) { break }
    Start-Sleep -Milliseconds 200
} while ([DateTime]::UtcNow -lt $deadline)

foreach ($process in $remaining) {
    Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue
}
