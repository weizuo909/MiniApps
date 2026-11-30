# SPDX-FileCopyrightText: 2026 KDE Connect Hotkeys contributors
# SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL

param(
    [Parameter(Mandatory = $true)][ValidateSet('Sender', 'Receiver')][string]$Role,
    [Parameter(Mandatory = $true)][string]$WorkingDirectory,
    [int]$ExpectedTextCount = 1000,
    [int]$ExpectedScreenshotCount = 500
)

$ErrorActionPreference = 'Stop'
$root = [IO.Path]::GetFullPath($WorkingDirectory)
New-Item -ItemType Directory -Path $root -Force | Out-Null
$resultPath = Join-Path $root ("acceptance-{0}-{1}.json" -f $Role.ToLowerInvariant(), (Get-Date -Format 'yyyyMMdd-HHmmss'))

$sizes = @(0L, 1L, 1MB, 1GB, 10GB)
$fixtures = @()
if ($Role -eq 'Sender') {
    foreach ($size in $sizes) {
        $path = Join-Path $root ("fixture-{0}.bin" -f $size)
        $stream = [IO.File]::Open($path, [IO.FileMode]::Create, [IO.FileAccess]::Write, [IO.FileShare]::None)
        try {
            $stream.SetLength($size)
            if ($size -gt 0) {
                $stream.Position = 0
                $head = [Text.Encoding]::ASCII.GetBytes("WiFiSpeedTransfer-$size")
                $stream.Write($head, 0, [Math]::Min($head.Length, [int][Math]::Min($size, [int]::MaxValue)))
                $stream.Flush($true)
            }
        } finally {
            $stream.Dispose()
        }
        $fixtures += [ordered]@{ Path = $path; Bytes = $size; SHA256 = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant() }
    }
}

$exclusiveChecks = @()
if ($Role -eq 'Receiver') {
    Get-ChildItem -LiteralPath $root -File -Recurse | Where-Object { $_.Name -notlike 'acceptance-*.json' } | ForEach-Object {
        $opened = $false
        $deadline = [DateTime]::UtcNow.AddSeconds(1)
        do {
            try {
                $stream = [IO.File]::Open($_.FullName, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::None)
                $stream.Dispose()
                $opened = $true
            } catch {
                Start-Sleep -Milliseconds 50
            }
        } while (-not $opened -and [DateTime]::UtcNow -lt $deadline)
        $exclusiveChecks += [ordered]@{
            Path = $_.FullName
            Bytes = $_.Length
            SHA256 = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
            ExclusiveOpenWithinOneSecond = $opened
        }
    }
}

$result = [ordered]@{
    Created = (Get-Date).ToString('o')
    Role = $Role
    Computer = $env:COMPUTERNAME
    OS = (Get-CimInstance Win32_OperatingSystem | Select-Object Caption, Version, BuildNumber)
    ExpectedTextCount = $ExpectedTextCount
    ExpectedScreenshotCount = $ExpectedScreenshotCount
    Fixtures = $fixtures
    ReceivedFiles = $exclusiveChecks
    ManualCyclesRequired = 200
    ContinuousRunHoursRequired = 24
    Instructions = @(
        '两台电脑均安装同一 SHA-256 的定制版并完成配对。',
        '先解除一次配对并重新请求：确认接收端 30 秒系统提醒只出现一次，点击后直接进入含验证码的设备连接页。',
        '发送端在界面中依次发送生成的五个 fixture；接收端随后再次运行 Receiver 模式。',
        '使用快捷键完成 1000 次文字和 500 次截图，记录任何未收到 persisted verified 的任务。',
        '执行断网、Wi-Fi 重连、睡眠唤醒和 IP 变化合计至少 200 次，并核对每次恢复不超过 15 秒。',
        '保持稳定局域网连续运行 24 小时，导出双方诊断包并检查内存、句柄、GDI 和 USER 对象无单调增长。'
    )
}
[IO.File]::WriteAllText($resultPath, ($result | ConvertTo-Json -Depth 8), [Text.UTF8Encoding]::new($false))
Write-Host "Acceptance record: $resultPath"
