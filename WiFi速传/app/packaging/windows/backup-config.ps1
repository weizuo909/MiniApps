# SPDX-FileCopyrightText: 2026 KDE Connect Hotkeys contributors
# SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL

[CmdletBinding()]
param(
    [string]$LocalSource,
    [string]$RoamingSource,
    [string]$BackupRoot
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2.0

if ([string]::IsNullOrWhiteSpace($LocalSource)) {
    $LocalSource = Join-Path $env:LOCALAPPDATA 'wifispeedtransfer'
}
if ([string]::IsNullOrWhiteSpace($RoamingSource)) {
    $RoamingSource = Join-Path $env:APPDATA 'wifispeedtransfer'
}
if ([string]::IsNullOrWhiteSpace($BackupRoot)) {
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
    $BackupRoot = Join-Path $env:LOCALAPPDATA "WiFiSpeedTransfer\backup\$stamp"
}

$transientRootNames = @('logs', 'reliable-transfer', 'screenshots', 'cache')
$transientExtensions = @('.log', '.part', '.tmp', '.lock')
$sources = @(
    @{ Name = 'Local'; Path = $LocalSource },
    @{ Name = 'Roaming'; Path = $RoamingSource }
)

function Test-TransientPath([string]$RelativePath) {
    $normalized = $RelativePath.Replace('/', '\').TrimStart('\')
    $firstSeparator = $normalized.IndexOf('\')
    $firstSegment = if ($firstSeparator -ge 0) { $normalized.Substring(0, $firstSeparator) } else { $normalized }
    if ($firstSegment -in $transientRootNames) {
        return $true
    }
    return [IO.Path]::GetExtension($normalized) -in $transientExtensions
}

function Get-Sha256([string]$Path) {
    $stream = $null
    $algorithm = $null
    try {
        $stream = [IO.File]::Open($Path, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::Read)
        $algorithm = [Security.Cryptography.SHA256]::Create()
        $bytes = $algorithm.ComputeHash($stream)
        return ([BitConverter]::ToString($bytes)).Replace('-', '')
    } finally {
        if ($algorithm) { $algorithm.Dispose() }
        if ($stream) { $stream.Dispose() }
    }
}

function Copy-VerifiedFile([string]$Source, [string]$Destination, [string]$RelativePath) {
    $lastError = $null
    for ($attempt = 1; $attempt -le 3; ++$attempt) {
        try {
            $destinationDirectory = [IO.Path]::GetDirectoryName($Destination)
            New-Item -ItemType Directory -Path $destinationDirectory -Force | Out-Null
            Copy-Item -LiteralPath $Source -Destination $Destination -Force

            $sourceFile = Get-Item -LiteralPath $Source -Force
            $destinationFile = Get-Item -LiteralPath $Destination -Force
            if ($sourceFile.Length -ne $destinationFile.Length) {
                throw "Length verification failed ($($sourceFile.Length) != $($destinationFile.Length))."
            }
            $sourceHash = Get-Sha256 $Source
            $destinationHash = Get-Sha256 $Destination
            if ($sourceHash -ne $destinationHash) {
                throw 'SHA-256 verification failed.'
            }
            return [pscustomobject]@{
                Success = $true
                Message = "backup_file_ok relative=$RelativePath bytes=$($sourceFile.Length) verified=sha256"
            }
        } catch {
            $lastError = $_
            Remove-Item -LiteralPath $Destination -Force -ErrorAction SilentlyContinue
            if ($attempt -lt 3) {
                Start-Sleep -Milliseconds (200 * $attempt)
            }
        }
    }

    $hresult = if ($lastError.Exception) { '0x{0:X8}' -f ($lastError.Exception.HResult -band 0xffffffffL) } else { 'unknown' }
    return [pscustomobject]@{
        Success = $false
        Message = "backup_file_warning relative=$RelativePath hresult=$hresult error=$($lastError.Exception.Message)"
    }
}

$copiedCount = 0
$warningCount = 0
foreach ($entry in $sources) {
    $source = [IO.Path]::GetFullPath([string]$entry.Path).TrimEnd('\')
    if (-not (Test-Path -LiteralPath $source -PathType Container)) {
        Write-Output "backup_source_absent name=$($entry.Name) path=$source"
        continue
    }

    try {
        $files = @(Get-ChildItem -LiteralPath $source -Force -File -Recurse | Where-Object {
            $candidate = [IO.Path]::GetFullPath($_.FullName)
            if (-not $candidate.StartsWith($source + '\', [StringComparison]::OrdinalIgnoreCase)) {
                return $false
            }
            $relative = $candidate.Substring($source.Length + 1)
            return -not (Test-TransientPath $relative)
        })
    } catch {
        ++$warningCount
        Write-Output "backup_enumeration_warning name=$($entry.Name) path=$source hresult=$('0x{0:X8}' -f ($_.Exception.HResult -band 0xffffffffL)) error=$($_.Exception.Message)"
        continue
    }
    if ($files.Count -eq 0) {
        Write-Output "backup_no_persistent_files name=$($entry.Name) path=$source"
        continue
    }

    $destinationRoot = Join-Path ([IO.Path]::GetFullPath($BackupRoot)) ([string]$entry.Name)
    foreach ($file in $files) {
        $relative = $file.FullName.Substring($source.Length + 1)
        $destination = Join-Path $destinationRoot $relative
        try {
            $copyResult = Copy-VerifiedFile $file.FullName $destination $relative
            Write-Output $copyResult.Message
            if ($copyResult.Success) {
                ++$copiedCount
            } else {
                ++$warningCount
            }
        } catch {
            ++$warningCount
            Write-Output "backup_file_warning relative=$relative hresult=$('0x{0:X8}' -f ($_.Exception.HResult -band 0xffffffffL)) error=$($_.Exception.Message)"
        }
    }
}

Write-Output "backup_complete files=$copiedCount warnings=$warningCount root=$([IO.Path]::GetFullPath($BackupRoot))"
