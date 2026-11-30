# SPDX-FileCopyrightText: 2026 KDE Connect Hotkeys contributors
# SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL

[CmdletBinding()]
param(
    [string]$CustomInstallRoot,
    [string]$BackupScript,
    [string]$LogDirectory,
    [switch]$AuditOnly,
    [switch]$SelfTest
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2.0
$script:LogPath = $null
$script:CurrentAppId = '{2E87C10F-1F5D-42C8-833D-72DA01027689}_is1'
$script:ProcessNames = @('WiFiSpeedTransfer.exe', 'KDEConnectHotkeys.exe', 'kdeconnect-indicator.exe', 'kdeconnectd.exe', 'dbus-daemon.exe')

function Write-PreflightLog([string]$Message) {
    $line = '{0:o} {1}' -f [DateTime]::Now, $Message
    Write-Output $line
    if ($script:LogPath) {
        Add-Content -LiteralPath $script:LogPath -Value $line -Encoding UTF8
    }
}

function Stop-WithCode([int]$Code, [string]$Message) {
    Write-PreflightLog "failure code=$Code message=$Message"
    exit $Code
}

function Get-NormalizedRoot([string]$Path) {
    if ([string]::IsNullOrWhiteSpace($Path) -or -not [IO.Path]::IsPathRooted($Path)) {
        throw "The installation root is not an absolute path: $Path"
    }
    return [IO.Path]::GetFullPath($Path).TrimEnd('\') + '\'
}

function Test-PathInsideRoot([string]$Candidate, [string]$Root) {
    if ([string]::IsNullOrWhiteSpace($Candidate) -or [string]::IsNullOrWhiteSpace($Root)) {
        return $false
    }
    $fullCandidate = [IO.Path]::GetFullPath($Candidate)
    $normalizedRoot = Get-NormalizedRoot $Root
    return $fullCandidate.StartsWith($normalizedRoot, [StringComparison]::OrdinalIgnoreCase)
}

function Split-UninstallCommand([string]$Command) {
    if ([string]::IsNullOrWhiteSpace($Command)) {
        return $null
    }
    $trimmed = $Command.Trim()
    if ($trimmed -match '^"([^"]+)"\s*(.*)$') {
        return [pscustomobject]@{ FilePath = $matches[1]; Arguments = $matches[2].Trim() }
    }
    if ($trimmed -match '^(.+?\.exe)\s*(.*)$') {
        return [pscustomobject]@{ FilePath = $matches[1].Trim(); Arguments = $matches[2].Trim() }
    }
    throw "Cannot safely parse uninstall command: $Command"
}

function Get-RootFromCommand([string]$Command) {
    $parts = Split-UninstallCommand $Command
    if (-not $parts -or [string]::IsNullOrWhiteSpace($parts.FilePath)) {
        return ''
    }
    $leaf = [IO.Path]::GetFileName($parts.FilePath)
    if ($leaf -ieq 'msiexec.exe') {
        return ''
    }
    return [IO.Path]::GetDirectoryName([IO.Path]::GetFullPath($parts.FilePath))
}

function Get-UninstallSpec($Installation) {
    $quiet = [string]$Installation.QuietUninstallString
    $normal = [string]$Installation.UninstallString
    $command = if (-not [string]::IsNullOrWhiteSpace($quiet)) { $quiet } else { $normal }
    $parts = Split-UninstallCommand $command
    if (-not $parts) {
        throw "No uninstaller was registered for $($Installation.DisplayName)."
    }

    $leaf = [IO.Path]::GetFileName($parts.FilePath)
    if ($leaf -ieq 'msiexec.exe') {
        $guidMatch = [regex]::Match($parts.Arguments, '\{[0-9A-Fa-f-]{36}\}')
        if (-not $guidMatch.Success) {
            throw "The MSI product code is missing for $($Installation.DisplayName)."
        }
        return [pscustomobject]@{
            FilePath = Join-Path $env:SystemRoot 'System32\msiexec.exe'
            Arguments = '/x {0} /qn /norestart' -f $guidMatch.Value
            RequiresRootValidation = $false
        }
    }

    $arguments = $parts.Arguments
    if ([string]::IsNullOrWhiteSpace($quiet)) {
        if ($leaf -ieq 'uninstall.exe') {
            # KDE Craft uses NSIS. /S also selects the process-dialog default
            # (IDYES), so a stuck daemon is closed without a user prompt.
            $arguments = '/S'
        } elseif ($leaf -match '^unins\d*\.exe$') {
            $arguments = '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP-'
        } else {
            throw "Unsupported interactive uninstaller for $($Installation.DisplayName): $leaf"
        }
    }

    return [pscustomobject]@{
        FilePath = [IO.Path]::GetFullPath($parts.FilePath)
        Arguments = $arguments
        RequiresRootValidation = $true
    }
}

function Get-RegisteredInstallations {
    $items = New-Object System.Collections.Generic.List[object]
    $hives = @(
        [Microsoft.Win32.RegistryHive]::CurrentUser,
        [Microsoft.Win32.RegistryHive]::LocalMachine
    )
    $views = @(
        [Microsoft.Win32.RegistryView]::Registry64,
        [Microsoft.Win32.RegistryView]::Registry32
    )

    foreach ($hive in $hives) {
        foreach ($view in $views) {
            $baseKey = $null
            $uninstallKey = $null
            try {
                $baseKey = [Microsoft.Win32.RegistryKey]::OpenBaseKey($hive, $view)
                $uninstallKey = $baseKey.OpenSubKey('Software\Microsoft\Windows\CurrentVersion\Uninstall')
                if (-not $uninstallKey) { continue }
                foreach ($keyName in $uninstallKey.GetSubKeyNames()) {
                    $key = $null
                    try {
                        $key = $uninstallKey.OpenSubKey($keyName)
                        if (-not $key) { continue }
                        $displayName = [string]$key.GetValue('DisplayName', '')
                        $customNamePattern = '^KDE Connect \u5FEB\u6377\u53D1\u9001'
                        $isLegacyCustom = $displayName -match $customNamePattern -and $keyName -ne $script:CurrentAppId
                        if (-not $isLegacyCustom) { continue }

                        $normal = [string]$key.GetValue('UninstallString', '')
                        $quiet = [string]$key.GetValue('QuietUninstallString', '')
                        $installRoot = [string]$key.GetValue('InstallLocation', '')
                        if ([string]::IsNullOrWhiteSpace($installRoot)) {
                            $installRoot = Get-RootFromCommand $(if ($quiet) { $quiet } else { $normal })
                        }
                        $items.Add([pscustomobject]@{
                            Kind = 'LegacyCustom'
                            DisplayName = $displayName
                            RegistryHive = [string]$hive
                            RegistryView = [string]$view
                            RegistryKeyName = $keyName
                            InstallRoot = $installRoot
                            UninstallString = $normal
                            QuietUninstallString = $quiet
                        })
                    } finally {
                        if ($key) { $key.Dispose() }
                    }
                }
            } finally {
                if ($uninstallKey) { $uninstallKey.Dispose() }
                if ($baseKey) { $baseKey.Dispose() }
            }
        }
    }
    return $items.ToArray()
}

function Get-KdeProcessesInRoots([string[]]$Roots) {
    $normalizedRoots = @($Roots | Where-Object { $_ } | ForEach-Object { Get-NormalizedRoot $_ } | Select-Object -Unique)
    return @(Get-CimInstance Win32_Process | Where-Object {
        if ($_.Name -notin $script:ProcessNames -or -not $_.ExecutablePath) { return $false }
        $path = [IO.Path]::GetFullPath($_.ExecutablePath)
        return @($normalizedRoots | Where-Object { $path.StartsWith($_, [StringComparison]::OrdinalIgnoreCase) }).Count -gt 0
    })
}

function Get-RunningKdeRoots {
    $roots = New-Object System.Collections.Generic.List[string]
    foreach ($process in @(Get-CimInstance Win32_Process | Where-Object {
        $_.Name -in @('WiFiSpeedTransfer.exe', 'KDEConnectHotkeys.exe', 'kdeconnect-indicator.exe', 'kdeconnectd.exe') -and $_.ExecutablePath
    })) {
        $executableDirectory = [IO.Path]::GetDirectoryName([IO.Path]::GetFullPath($process.ExecutablePath))
        $root = if ([IO.Path]::GetFileName($executableDirectory) -ieq 'bin') {
            [IO.Path]::GetDirectoryName($executableDirectory)
        } else {
            $executableDirectory
        }
        # Official KDE Connect uses the same daemon/indicator filenames. Only
        # roots carrying one of our launchers belong to this upgrade.
        $isCustomRoot = $root -and ((Test-Path -LiteralPath (Join-Path $root 'WiFiSpeedTransfer.exe') -PathType Leaf) -or
            (Test-Path -LiteralPath (Join-Path $root 'KDEConnectHotkeys.exe') -PathType Leaf))
        if ($isCustomRoot) {
            $roots.Add($root)
        }
    }
    return @($roots | Select-Object -Unique)
}

function Stop-KdeProcessesInRoots([string[]]$Roots) {
    $orderedNames = @('WiFiSpeedTransfer.exe', 'KDEConnectHotkeys.exe', 'kdeconnect-indicator.exe', 'kdeconnectd.exe', 'dbus-daemon.exe')
    foreach ($root in @($Roots | Select-Object -Unique)) {
        foreach ($qdbusName in @('qdbus.exe', 'qdbus6.exe')) {
            $qdbus = Join-Path $root "bin\$qdbusName"
            if (-not (Test-Path -LiteralPath $qdbus -PathType Leaf)) { continue }
            foreach ($service in @('org.kde.wifispeedtransfer.daemon', 'org.kde.kdeconnect.indicator', 'org.kde.kdeconnect.daemon', 'org.kde.kdeconnect')) {
                try {
                    $request = Start-Process -FilePath $qdbus -ArgumentList @($service, '/MainApplication', 'org.qtproject.Qt.QCoreApplication.quit') -WindowStyle Hidden -PassThru
                    if ($request -and -not $request.WaitForExit(1500)) {
                        Stop-Process -Id $request.Id -Force -ErrorAction SilentlyContinue
                    }
                } catch {
                    Write-PreflightLog "graceful_quit_failed root=$root service=$service error=$($_.Exception.Message)"
                }
            }
            break
        }
    }

    Start-Sleep -Milliseconds 500
    foreach ($name in $orderedNames) {
        foreach ($process in @(Get-KdeProcessesInRoots $Roots | Where-Object { $_.Name -ieq $name })) {
            Write-PreflightLog "stopping pid=$($process.ProcessId) path=$($process.ExecutablePath)"
            try {
                $runtimeProcess = [Diagnostics.Process]::GetProcessById($process.ProcessId)
                [void]$runtimeProcess.CloseMainWindow()
            } catch {}
        }
        Start-Sleep -Milliseconds 300
    }

    $deadline = [DateTime]::UtcNow.AddSeconds(5)
    do {
        $remaining = @(Get-KdeProcessesInRoots $Roots)
        if ($remaining.Count -eq 0) { return }
        foreach ($process in $remaining) {
            Stop-Process -Id $process.ProcessId -ErrorAction SilentlyContinue
        }
        Start-Sleep -Milliseconds 250
    } while ([DateTime]::UtcNow -lt $deadline)

    foreach ($process in @(Get-KdeProcessesInRoots $Roots)) {
        Write-PreflightLog "force_stopping pid=$($process.ProcessId) path=$($process.ExecutablePath)"
        Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue
    }
    Start-Sleep -Milliseconds 500
    if (@(Get-KdeProcessesInRoots $Roots).Count -gt 0) {
        $remaining = @(Get-KdeProcessesInRoots $Roots | ForEach-Object { "$($_.Name):$($_.ProcessId):$($_.ExecutablePath)" })
        Write-PreflightLog "process_shutdown_warning remaining=$([string]::Join('|', $remaining)) action=continue_installation"
    }
}

function Test-IsAdministrator {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($identity)
    return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Invoke-SupportedUninstaller($Installation, $Spec) {
    if ($Spec.RequiresRootValidation) {
        if (-not $Installation.InstallRoot -or -not (Test-PathInsideRoot $Spec.FilePath $Installation.InstallRoot)) {
            Write-PreflightLog "uninstall_warning name=$($Installation.DisplayName) reason=uninstaller_outside_validated_root file=$($Spec.FilePath) action=continue_installation"
            return $false
        }
    }
    if (-not (Test-Path -LiteralPath $Spec.FilePath -PathType Leaf)) {
        Write-PreflightLog "uninstall_warning name=$($Installation.DisplayName) reason=uninstaller_missing file=$($Spec.FilePath) action=continue_installation"
        return $false
    }

    Write-PreflightLog "uninstalling kind=$($Installation.Kind) name=$($Installation.DisplayName) file=$($Spec.FilePath) arguments=$($Spec.Arguments)"
    try {
        $start = @{
            FilePath = $Spec.FilePath
            ArgumentList = $Spec.Arguments
            PassThru = $true
            Wait = $true
            WindowStyle = 'Hidden'
        }
        $underProgramFiles = $Installation.InstallRoot -and (
            (Test-PathInsideRoot $Installation.InstallRoot $env:ProgramFiles) -or
            (${env:ProgramFiles(x86)} -and (Test-PathInsideRoot $Installation.InstallRoot ${env:ProgramFiles(x86)}))
        )
        if ($underProgramFiles -and -not (Test-IsAdministrator)) {
            # Windows may show one UAC consent. The process/uninstall prompts
            # themselves remain silent; privilege elevation is not bypassed.
            $start['Verb'] = 'RunAs'
            $start.Remove('WindowStyle')
        }
        $process = Start-Process @start
        if ($process.ExitCode -notin @(0, 3010)) {
            Write-PreflightLog "uninstall_warning name=$($Installation.DisplayName) exit_code=$($process.ExitCode) action=continue_installation"
            return $false
        }
        return $true
    } catch {
        Write-PreflightLog "uninstall_warning name=$($Installation.DisplayName) hresult=$('0x{0:X8}' -f ($_.Exception.HResult -band 0xffffffffL)) error=$($_.Exception.Message) action=continue_installation"
        return $false
    }
}

function Remove-StaleInstallationRegistration($Installation) {
    if ([string]::IsNullOrWhiteSpace([string]$Installation.RegistryKeyName) -or
        [string]::IsNullOrWhiteSpace([string]$Installation.RegistryHive) -or
        [string]::IsNullOrWhiteSpace([string]$Installation.RegistryView)) {
        Write-PreflightLog "registration_cleanup_skipped name=$($Installation.DisplayName) reason=no_registry_identity"
        return
    }

    $baseKey = $null
    $uninstallKey = $null
    try {
        $hive = [Enum]::Parse([Microsoft.Win32.RegistryHive], [string]$Installation.RegistryHive)
        $view = [Enum]::Parse([Microsoft.Win32.RegistryView], [string]$Installation.RegistryView)
        $baseKey = [Microsoft.Win32.RegistryKey]::OpenBaseKey($hive, $view)
        $uninstallKey = $baseKey.OpenSubKey('Software\Microsoft\Windows\CurrentVersion\Uninstall', $true)
        if ($uninstallKey) {
            $uninstallKey.DeleteSubKeyTree([string]$Installation.RegistryKeyName, $false)
            Write-PreflightLog "registration_cleanup_complete name=$($Installation.DisplayName) hive=$hive view=$view key=$($Installation.RegistryKeyName)"
        }
    } catch {
        Write-PreflightLog "registration_cleanup_warning name=$($Installation.DisplayName) hresult=$('0x{0:X8}' -f ($_.Exception.HResult -band 0xffffffffL)) error=$($_.Exception.Message) action=continue_installation"
    } finally {
        if ($uninstallKey) { $uninstallKey.Dispose() }
        if ($baseKey) { $baseKey.Dispose() }
    }
}

function Remove-StaleRunValues([string[]]$OldRoots) {
    $runKey = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Software\Microsoft\Windows\CurrentVersion\Run', $true)
    if (-not $runKey) { return }
    try {
        foreach ($valueName in $runKey.GetValueNames()) {
            $value = [string]$runKey.GetValue($valueName, '')
            $parts = $null
            try { $parts = Split-UninstallCommand $value } catch { continue }
            if (-not $parts) { continue }
            $insideOldRoot = @($OldRoots | Where-Object { Test-PathInsideRoot $parts.FilePath $_ }).Count -gt 0
            if ($insideOldRoot) {
                Write-PreflightLog "removing_stale_run_value name=$valueName data=$value"
                $runKey.DeleteValue($valueName, $false)
            }
        }
    } finally {
        $runKey.Dispose()
    }
}

function Invoke-SelfTest {
    function Assert([bool]$Condition, [string]$Message) {
        if (-not $Condition) { throw "Self-test failed: $Message" }
    }

    Assert (-not (Test-PathInsideRoot 'C:\Program Files\KDE Connect Evil\bin\kdeconnectd.exe' 'C:\Program Files\KDE Connect')) 'path boundary'
    Assert (Test-PathInsideRoot 'C:\Program Files\KDE Connect\bin\kdeconnectd.exe' 'C:\Program Files\KDE Connect') 'path inclusion'

    $nsis = [pscustomobject]@{ DisplayName = 'KDE Connect'; InstallRoot = 'C:\Program Files\KDE Connect'; UninstallString = '"C:\Program Files\KDE Connect\uninstall.exe"'; QuietUninstallString = '' }
    $nsisSpec = Get-UninstallSpec $nsis
    Assert ($nsisSpec.Arguments -eq '/S') 'Craft NSIS silent flag'

    $inno = [pscustomobject]@{ DisplayName = 'KDE Connect Custom'; InstallRoot = 'C:\Example\App'; UninstallString = '"C:\Example\App\unins000.exe"'; QuietUninstallString = '' }
    $innoSpec = Get-UninstallSpec $inno
    Assert ($innoSpec.Arguments -match '/VERYSILENT') 'Inno silent flag'

    $msi = [pscustomobject]@{ DisplayName = 'KDE Connect'; InstallRoot = ''; UninstallString = 'MsiExec.exe /I{11111111-2222-3333-4444-555555555555}'; QuietUninstallString = '' }
    $msiSpec = Get-UninstallSpec $msi
    Assert ($msiSpec.Arguments -eq '/x {11111111-2222-3333-4444-555555555555} /qn /norestart') 'MSI quiet uninstall conversion'
    Write-Output 'Installer preflight self-test passed.'
}

if ($SelfTest) {
    Invoke-SelfTest
    exit 0
}

if ([string]::IsNullOrWhiteSpace($CustomInstallRoot)) {
    throw 'CustomInstallRoot is required unless SelfTest is used.'
}

if ([string]::IsNullOrWhiteSpace($LogDirectory)) {
    $LogDirectory = Join-Path $env:LOCALAPPDATA 'WiFiSpeedTransfer\installer-logs'
}
New-Item -ItemType Directory -Path $LogDirectory -Force | Out-Null
$script:LogPath = Join-Path $LogDirectory ('preflight-{0}.log' -f (Get-Date -Format 'yyyyMMdd-HHmmss'))

try {
    $customRoot = Get-NormalizedRoot $CustomInstallRoot
    Write-PreflightLog "preflight_started audit=$AuditOnly custom_root=$customRoot elevated=$(Test-IsAdministrator)"
    $installations = @(Get-RegisteredInstallations)
    foreach ($entry in $installations) {
        Write-PreflightLog "detected kind=$($entry.Kind) name=$($entry.DisplayName) root=$($entry.InstallRoot) uninstall=$($entry.UninstallString)"
    }

    $plans = New-Object System.Collections.Generic.List[object]
    $staleInstallations = New-Object System.Collections.Generic.List[object]
    foreach ($entry in $installations) {
        if (-not $entry.InstallRoot) {
            Write-PreflightLog "stale_installation name=$($entry.DisplayName) reason=missing_install_root action=remove_registration_and_continue"
            $staleInstallations.Add($entry)
            continue
        }
        try {
            $spec = Get-UninstallSpec $entry
        } catch {
            Write-PreflightLog "stale_installation name=$($entry.DisplayName) reason=unsupported_uninstall error=$($_.Exception.Message) action=remove_registration_and_continue"
            $staleInstallations.Add($entry)
            continue
        }
        if (-not (Test-Path -LiteralPath $spec.FilePath -PathType Leaf)) {
            Write-PreflightLog "stale_installation name=$($entry.DisplayName) reason=missing_uninstaller file=$($spec.FilePath) action=remove_registration_and_continue"
            $staleInstallations.Add($entry)
            continue
        }
        $plans.Add([pscustomobject]@{ Installation = $entry; Spec = $spec })
    }

    if ($AuditOnly) {
        Write-PreflightLog "audit_complete uninstallable=$($plans.Count) stale=$($staleInstallations.Count) log=$script:LogPath"
        exit 0
    }

    $oldRoots = @($installations | Where-Object { $_.InstallRoot } | ForEach-Object { $_.InstallRoot } | Select-Object -Unique)
    $runningRoots = @(Get-RunningKdeRoots)
    foreach ($root in $runningRoots) {
        Write-PreflightLog "detected_running_kde_root root=$root"
    }
    $rootsToStop = @($customRoot) + @($oldRoots) + @($runningRoots)
    Stop-KdeProcessesInRoots $rootsToStop

    if (-not $BackupScript -or -not (Test-Path -LiteralPath $BackupScript -PathType Leaf)) {
        Write-PreflightLog 'configuration_backup_warning reason=backup_script_missing action=continue_installation'
    } else {
        try {
            $backupOutput = @(& $BackupScript 2>&1)
            foreach ($line in $backupOutput) {
                Write-PreflightLog "configuration_backup_detail $line"
            }
            Write-PreflightLog 'configuration_backup_complete'
        } catch {
            Write-PreflightLog "configuration_backup_warning reason=unexpected_exception hresult=$('0x{0:X8}' -f ($_.Exception.HResult -band 0xffffffffL)) error=$($_.Exception.Message) action=continue_installation"
        }
    }

    foreach ($entry in $staleInstallations) {
        Remove-StaleInstallationRegistration $entry
    }
    $removedCount = 0
    foreach ($plan in $plans) {
        if (Invoke-SupportedUninstaller $plan.Installation $plan.Spec) {
            ++$removedCount
        } else {
            Remove-StaleInstallationRegistration $plan.Installation
        }
    }
    Remove-StaleRunValues $oldRoots

    foreach ($root in $oldRoots) {
        foreach ($relative in @('bin\kdeconnectd.exe', 'bin\kdeconnect-indicator.exe', 'bin\dbus-daemon.exe')) {
            if (Test-Path -LiteralPath (Join-Path $root $relative) -PathType Leaf) {
                Write-PreflightLog "old_file_warning root=$root relative=$relative action=continue_installation"
            }
        }
    }
    Write-PreflightLog "preflight_complete removed_installations=$removedCount stale_installations=$($staleInstallations.Count) log=$script:LogPath"
    exit 0
} catch {
    Write-PreflightLog "unexpected_failure error=$($_.Exception.Message) position=$($_.InvocationInfo.PositionMessage) stack=$($_.ScriptStackTrace)"
    Write-PreflightLog 'unexpected_failure_action=continue_installation'
    exit 0
}
