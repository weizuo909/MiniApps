param(
    [string]$Url,
    [switch]$NoGui,
    [switch]$ListPets,
    [switch]$BuildThumbnails,
    [switch]$PreviewSmokeTest,
    [string]$RemovePetId
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

function Get-CodexHome {
    if ($env:CODEX_HOME -and $env:CODEX_HOME.Trim()) {
        return [System.IO.Path]::GetFullPath($env:CODEX_HOME.Trim())
    }
    return (Join-Path ([Environment]::GetFolderPath("UserProfile")) ".codex")
}

function ConvertTo-SafePetId {
    param(
        [string]$Value,
        [string]$Fallback
    )
    $raw = $Value
    if (-not $raw -or -not $raw.Trim()) { $raw = $Fallback }
    $safe = $raw.ToLowerInvariant().Trim()
    $safe = [regex]::Replace($safe, "[^a-z0-9]+", "-").Trim("-")
    if (-not $safe) {
        $safe = [regex]::Replace(($Fallback.ToLowerInvariant()), "[^a-z0-9]+", "-").Trim("-")
    }
    if (-not $safe) { throw "无法生成安全的宠物 ID。" }
    if ($safe.Length -gt 80) { $safe = $safe.Substring(0, 80).Trim("-") }
    return $safe
}

function Write-Utf8NoBomFile {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$Text
    )
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($Path, $Text, $utf8NoBom)
}

function Set-JsonProperty {
    param(
        [Parameter(Mandatory = $true)]$Object,
        [Parameter(Mandatory = $true)][string]$Name,
        $Value
    )
    if ($Object.PSObject.Properties[$Name]) {
        $Object.$Name = $Value
    } else {
        $Object | Add-Member -NotePropertyName $Name -NotePropertyValue $Value
    }
}

function Get-PetsRoot {
    return (Join-Path (Get-CodexHome) "pets")
}

function Get-BackupRoot {
    return (Join-Path (Get-CodexHome) "pet-install-backups")
}

function Get-ThumbnailRoot {
    return (Join-Path (Get-CodexHome) "pet-installer-thumbnails")
}

function Get-InstallerSettingsPath {
    return (Join-Path (Get-CodexHome) "pet-installer-settings.json")
}

function Get-ClampedSize {
    param(
        [int]$Width,
        [int]$Height,
        [System.Drawing.Size]$MinimumSize,
        [System.Drawing.Size]$DefaultSize
    )

    if ($Width -le 0) { $Width = $DefaultSize.Width }
    if ($Height -le 0) { $Height = $DefaultSize.Height }

    $workingArea = [System.Windows.Forms.Screen]::PrimaryScreen.WorkingArea
    $maxWidth = [Math]::Max($MinimumSize.Width, $workingArea.Width - 80)
    $maxHeight = [Math]::Max($MinimumSize.Height, $workingArea.Height - 80)

    $safeWidth = [Math]::Min([Math]::Max($Width, $MinimumSize.Width), $maxWidth)
    $safeHeight = [Math]::Min([Math]::Max($Height, $MinimumSize.Height), $maxHeight)
    return (New-Object System.Drawing.Size($safeWidth, $safeHeight))
}

function Get-InstallerWindowSettings {
    param(
        [System.Drawing.Size]$MinimumClientSize,
        [System.Drawing.Size]$DefaultClientSize
    )

    $clientSize = $DefaultClientSize
    $windowState = "Normal"
    $path = Get-InstallerSettingsPath

    if (Test-Path -LiteralPath $path) {
        try {
            $settings = Get-Content -LiteralPath $path -Raw -Encoding UTF8 | ConvertFrom-Json
            $clientSize = Get-ClampedSize -Width ([int]$settings.ClientWidth) -Height ([int]$settings.ClientHeight) -MinimumSize $MinimumClientSize -DefaultSize $DefaultClientSize
            if ([string]$settings.WindowState -eq "Maximized") {
                $windowState = "Maximized"
            }
        } catch {
            $clientSize = $DefaultClientSize
            $windowState = "Normal"
        }
    }

    return [pscustomobject]@{
        ClientSize = $clientSize
        WindowState = $windowState
    }
}

function Save-InstallerWindowSettings {
    param(
        [Parameter(Mandatory = $true)][System.Windows.Forms.Form]$Form,
        [Parameter(Mandatory = $true)]$State
    )

    $clientSize = $State.LastNormalClientSize
    if ($Form.WindowState -eq [System.Windows.Forms.FormWindowState]::Normal) {
        $clientSize = $Form.ClientSize
    }
    if (-not $clientSize -or $clientSize.Width -le 0 -or $clientSize.Height -le 0) {
        $clientSize = New-Object System.Drawing.Size(852, 820)
    }

    $windowState = "Normal"
    if ($Form.WindowState -eq [System.Windows.Forms.FormWindowState]::Maximized) {
        $windowState = "Maximized"
    }

    $path = Get-InstallerSettingsPath
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $path) | Out-Null
    $payload = [pscustomobject]@{
        ClientWidth = [int]$clientSize.Width
        ClientHeight = [int]$clientSize.Height
        WindowState = $windowState
    }
    Write-Utf8NoBomFile -Path $path -Text ($payload | ConvertTo-Json -Depth 3)
}

function Get-MagickPath {
    $command = Get-Command magick.exe -ErrorAction SilentlyContinue
    if ($command) { return $command.Source }

    $candidates = @()
    if ($env:ProgramFiles) {
        $candidates += Get-ChildItem -LiteralPath $env:ProgramFiles -Directory -Filter "ImageMagick*" -ErrorAction SilentlyContinue |
            ForEach-Object { Join-Path $_.FullName "magick.exe" }
    }
    if (${env:ProgramFiles(x86)}) {
        $candidates += Get-ChildItem -LiteralPath ${env:ProgramFiles(x86)} -Directory -Filter "ImageMagick*" -ErrorAction SilentlyContinue |
            ForEach-Object { Join-Path $_.FullName "magick.exe" }
    }
    foreach ($candidate in $candidates) {
        if (Test-Path -LiteralPath $candidate) { return $candidate }
    }
    return $null
}

function Test-PathInsideRoot {
    param(
        [Parameter(Mandatory = $true)][string]$Root,
        [Parameter(Mandatory = $true)][string]$Child
    )
    $rootFull = [System.IO.Path]::GetFullPath($Root).TrimEnd([System.IO.Path]::DirectorySeparatorChar, [System.IO.Path]::AltDirectorySeparatorChar) + [System.IO.Path]::DirectorySeparatorChar
    $childFull = [System.IO.Path]::GetFullPath($Child).TrimEnd([System.IO.Path]::DirectorySeparatorChar, [System.IO.Path]::AltDirectorySeparatorChar) + [System.IO.Path]::DirectorySeparatorChar
    return $childFull.StartsWith($rootFull, [System.StringComparison]::OrdinalIgnoreCase)
}

function Get-InstalledCodexPets {
    $petsRoot = Get-PetsRoot
    if (-not (Test-Path -LiteralPath $petsRoot)) { return @() }

    $items = @()
    foreach ($dir in Get-ChildItem -LiteralPath $petsRoot -Directory -Force | Sort-Object Name) {
        $jsonPath = Join-Path $dir.FullName "pet.json"
        $id = ""
        $displayName = ""
        $description = ""
        $spritePath = ""
        $status = "无 pet.json"
        $jsonOk = $false

        if (Test-Path -LiteralPath $jsonPath) {
            try {
                $manifest = Get-Content -LiteralPath $jsonPath -Raw -Encoding UTF8 | ConvertFrom-Json
                $id = [string]$manifest.id
                $displayName = [string]$manifest.displayName
                $description = [string]$manifest.description
                $spritePath = [string]$manifest.spritesheetPath
                $jsonOk = $true
                if ($spritePath -and (Test-Path -LiteralPath (Join-Path $dir.FullName $spritePath))) {
                    $status = "可显示"
                } else {
                    $status = "缺 spritesheet"
                }
            } catch {
                $status = "pet.json 异常"
            }
        }

        if (-not $displayName) { $displayName = $dir.Name }
        $items += [pscustomobject]@{
            FolderName = $dir.Name
            DisplayName = $displayName
            Id = $id
            Description = $description
            SpritePath = $spritePath
            Status = $status
            JsonOk = $jsonOk
            FullPath = $dir.FullName
        }
    }
    return $items
}

function Resolve-CodexPetFolderName {
    param([Parameter(Mandatory = $true)][string]$Value)
    $needle = $Value.Trim()
    if (-not $needle) { throw "未指定要删除的宠物。" }

    $matches = @(Get-InstalledCodexPets | Where-Object {
        $_.FolderName -eq $needle -or $_.Id -eq $needle -or $_.DisplayName -eq $needle
    })
    if ($matches.Count -eq 0) {
        throw "没有找到宠物：$needle"
    }
    if ($matches.Count -gt 1) {
        $names = ($matches | ForEach-Object { "$($_.FolderName) / $($_.DisplayName)" }) -join "; "
        throw "匹配到多个宠物，请改用文件夹名：$names"
    }
    return $matches[0].FolderName
}

function Move-CodexPetToBackup {
    param(
        [Parameter(Mandatory = $true)][string]$FolderName,
        [scriptblock]$Progress
    )

    if ($FolderName -notmatch "^[^\\/:*?`"<>|]+$") {
        throw "宠物文件夹名包含非法字符：$FolderName"
    }

    $petsRoot = Get-PetsRoot
    $backupRoot = Get-BackupRoot
    $source = Join-Path $petsRoot $FolderName
    if (-not (Test-Path -LiteralPath $source)) {
        throw "宠物目录不存在：$source"
    }
    if (-not (Test-PathInsideRoot -Root $petsRoot -Child $source)) {
        throw "路径校验失败，拒绝移动 pets 目录外的路径：$source"
    }
    $item = Get-Item -LiteralPath $source -Force
    if (($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
        throw "该目录是链接/重解析点，为避免误伤外部路径，拒绝移动：$source"
    }

    New-Item -ItemType Directory -Force -Path $backupRoot | Out-Null
    $stamp = Get-Date -Format "yyyyMMdd-HHmmss-fff"
    $baseName = "deleted-$FolderName-$stamp"
    $destination = Join-Path $backupRoot $baseName
    $index = 1
    while (Test-Path -LiteralPath $destination) {
        $destination = Join-Path $backupRoot "$baseName-$index"
        $index += 1
    }

    if ($Progress) { & $Progress "移到备份：$source -> $destination" }
    try {
        Move-Item -LiteralPath $source -Destination $destination
    } catch {
        throw "移动失败：$($_.Exception.Message)。如果 Codex 正在使用这个宠物，请先退出 Codex 后再试。"
    }

    $thumbPath = Join-Path (Get-ThumbnailRoot) "$FolderName.png"
    if (Test-Path -LiteralPath $thumbPath) {
        Remove-Item -LiteralPath $thumbPath -Force -ErrorAction SilentlyContinue
    }

    return [pscustomobject]@{
        Status = "ok"
        FolderName = $FolderName
        BackupPath = $destination
    }
}

function New-PetPlaceholderBitmap {
    param([string]$Text = "No preview")

    $bitmap = New-Object System.Drawing.Bitmap -ArgumentList 76, 86, ([System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $graphics = [System.Drawing.Graphics]::FromImage($bitmap)
    $graphics.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $graphics.Clear([System.Drawing.Color]::FromArgb(235, 240, 245))

    $borderPen = New-Object System.Drawing.Pen([System.Drawing.Color]::FromArgb(150, 165, 180), 1)
    $graphics.DrawRectangle($borderPen, 0, 0, 75, 85)
    $font = New-Object System.Drawing.Font("Segoe UI", 8, [System.Drawing.FontStyle]::Regular)
    $brush = New-Object System.Drawing.SolidBrush([System.Drawing.Color]::FromArgb(80, 90, 105))
    $format = New-Object System.Drawing.StringFormat
    $format.Alignment = [System.Drawing.StringAlignment]::Center
    $format.LineAlignment = [System.Drawing.StringAlignment]::Center
    $placeholderRect = New-Object System.Drawing.RectangleF -ArgumentList 4, 4, 68, 78
    $graphics.DrawString($Text, $font, $brush, $placeholderRect, $format)

    $format.Dispose()
    $brush.Dispose()
    $font.Dispose()
    $borderPen.Dispose()
    $graphics.Dispose()
    return $bitmap
}

function Get-BitmapFromFileUnlocked {
    param([Parameter(Mandatory = $true)][string]$Path)

    $bytes = [System.IO.File]::ReadAllBytes($Path)
    $stream = New-Object System.IO.MemoryStream(,$bytes)
    try {
        $image = [System.Drawing.Image]::FromStream($stream)
        try {
            $bitmap = New-Object System.Drawing.Bitmap -ArgumentList $image.Width, $image.Height, ([System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
            $graphics = [System.Drawing.Graphics]::FromImage($bitmap)
            try {
                $graphics.Clear([System.Drawing.Color]::Transparent)
                $graphics.DrawImage($image, 0, 0, $image.Width, $image.Height)
            } finally {
                $graphics.Dispose()
            }
            return $bitmap
        } finally {
            $image.Dispose()
        }
    } finally {
        $stream.Dispose()
    }
}

function Get-PetPreviewBitmap {
    param(
        [Parameter(Mandatory = $true)]$Pet,
        [scriptblock]$Log
    )

    if (-not $Pet.SpritePath) {
        return New-PetPlaceholderBitmap -Text "No sprite"
    }

    $spriteFile = Join-Path $Pet.FullPath $Pet.SpritePath
    if (-not (Test-Path -LiteralPath $spriteFile)) {
        return New-PetPlaceholderBitmap -Text "Missing"
    }

    $thumbRoot = Get-ThumbnailRoot
    New-Item -ItemType Directory -Force -Path $thumbRoot | Out-Null
    $thumbPath = Join-Path $thumbRoot "$($Pet.FolderName).png"
    $spriteItem = Get-Item -LiteralPath $spriteFile
    if ((Test-Path -LiteralPath $thumbPath) -and ((Get-Item -LiteralPath $thumbPath).LastWriteTimeUtc -ge $spriteItem.LastWriteTimeUtc)) {
        try { return Get-BitmapFromFileUnlocked -Path $thumbPath } catch {}
    }

    $magick = Get-MagickPath
    if (-not $magick) {
        if ($Log) { & $Log "未找到 ImageMagick，无法生成预览：$($Pet.FolderName)" }
        return New-PetPlaceholderBitmap -Text "No magick"
    }

    try {
        $firstFrame = "${spriteFile}[0]"
        $identify = (& $magick identify -format "%w %h" $firstFrame 2>&1)
        if ($LASTEXITCODE -ne 0) { throw ($identify -join "`n") }
        $parts = ([string]$identify).Trim() -split "\s+"
        if ($parts.Count -lt 2) { throw "无法识别图片尺寸：$identify" }
        $width = [int]$parts[0]
        $height = [int]$parts[1]

        $args = @($firstFrame)
        if ($width -gt 0 -and $height -gt 0 -and ($width % 8 -eq 0) -and ($height % 9 -eq 0)) {
            $frameWidth = [int]($width / 8)
            $frameHeight = [int]($height / 9)
            if ($frameWidth -ge 16 -and $frameHeight -ge 16) {
                $args += @("-crop", "${frameWidth}x${frameHeight}+0+0", "+repage")
            }
        }
        $args += @("-resize", "76x86>", "-background", "transparent", "-gravity", "center", "-extent", "76x86", $thumbPath)
        $convertOutput = (& $magick @args 2>&1)
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $thumbPath)) {
            throw ($convertOutput -join "`n")
        }
        return Get-BitmapFromFileUnlocked -Path $thumbPath
    } catch {
        if ($Log) { & $Log "预览生成失败 $($Pet.FolderName)：$($_.Exception.Message)" }
        return New-PetPlaceholderBitmap -Text "Preview"
    }
}

function Get-PetInputInfo {
    param([Parameter(Mandatory = $true)][string]$InputText)

    $inputValue = $InputText.Trim()
    if (-not $inputValue) { throw "请粘贴 codex-pet.org 的宠物页面网址，或输入宠物 slug。" }

    $npxMatch = [regex]::Match($inputValue, "(?i)\bnpx\s+codex-pet-installer(?:@\S+)?\s+add\s+([a-z0-9]+(?:-[a-z0-9]+)*)\b")
    if ($npxMatch.Success) {
        $slugFromCommand = $npxMatch.Groups[1].Value.ToLowerInvariant()
        return [pscustomobject]@{
            Slug = $slugFromCommand
            PageUrl = "https://codex-pet.org/pets/$slugFromCommand/"
        }
    }

    if ($inputValue -match "^[a-z0-9]+(?:-[a-z0-9]+)*$") {
        return [pscustomobject]@{
            Slug = $inputValue
            PageUrl = "https://codex-pet.org/pets/$inputValue/"
        }
    }

    $uri = $null
    if (-not [System.Uri]::TryCreate($inputValue, [System.UriKind]::Absolute, [ref]$uri)) {
        throw "不是有效网址，也不是有效 slug：$inputValue"
    }

    $hostName = $uri.Host.ToLowerInvariant()
    if ($hostName -ne "codex-pet.org" -and $hostName -ne "www.codex-pet.org") {
        throw "这个工具只安装 https://codex-pet.org/ 的宠物。当前域名：$hostName"
    }

    $segments = $uri.AbsolutePath.Trim("/").Split("/", [System.StringSplitOptions]::RemoveEmptyEntries)
    $petIndex = [Array]::IndexOf($segments, "pets")
    if ($petIndex -lt 0 -or $petIndex + 1 -ge $segments.Count) {
        throw "没有从网址中找到 /pets/<slug>/：$inputValue"
    }
    $slug = $segments[$petIndex + 1].ToLowerInvariant()
    if ($slug -notmatch "^[a-z0-9]+(?:-[a-z0-9]+)*$") {
        throw "宠物 slug 不符合预期格式：$slug"
    }

    return [pscustomobject]@{
        Slug = $slug
        PageUrl = $uri.AbsoluteUri
    }
}

function Select-AssetUrl {
    param(
        [string[]]$Candidates,
        [string]$Slug
    )
    $unique = @()
    foreach ($item in $Candidates) {
        if ($item -and ($unique -notcontains $item)) { $unique += $item }
    }
    if (-not $unique.Count) { return $null }
    $preferred = $unique | Where-Object { $_ -like "*/$Slug/*" } | Select-Object -First 1
    if ($preferred) { return $preferred }
    return ($unique | Select-Object -First 1)
}

function Get-PetAssetLinks {
    param(
        [Parameter(Mandatory = $true)][string]$PageUrl,
        [Parameter(Mandatory = $true)][string]$Slug,
        [scriptblock]$Log
    )

    & $Log "读取页面：$PageUrl"
    $response = Invoke-WebRequest -Uri $PageUrl -UseBasicParsing -TimeoutSec 45
    $html = [System.Net.WebUtility]::HtmlDecode([string]$response.Content).Replace("\/", "/")

    $manifestMatches = [regex]::Matches($html, "https://assets\.codex-pet\.org/[^`"'<>\\\s]+/pet\.json") |
        ForEach-Object { $_.Value }
    $spriteMatches = [regex]::Matches($html, "https://assets\.codex-pet\.org/[^`"'<>\\\s]+/spritesheet\.(?:webp|png)") |
        ForEach-Object { $_.Value }

    $manifestUrl = Select-AssetUrl -Candidates @($manifestMatches) -Slug $Slug
    $spritesheetUrl = Select-AssetUrl -Candidates @($spriteMatches) -Slug $Slug

    if (-not $spritesheetUrl) {
        $ogMatches = [regex]::Matches($html, 'property="og:image"\s+content="([^"]+)"') |
            ForEach-Object { $_.Groups[1].Value }
        $spritesheetUrl = Select-AssetUrl -Candidates @($ogMatches) -Slug $Slug
    }

    if (-not $manifestUrl -and $spritesheetUrl) {
        $manifestUrl = [regex]::Replace($spritesheetUrl, "spritesheet\.(webp|png)(\?.*)?$", "pet.json")
    }

    if (-not $manifestUrl -or -not $spritesheetUrl) {
        throw "没有从页面中找到 pet.json / spritesheet 资源链接。"
    }

    return [pscustomobject]@{
        ManifestUrl = $manifestUrl
        SpritesheetUrl = $spritesheetUrl
    }
}

function Test-WebPFile {
    param([Parameter(Mandatory = $true)][string]$Path)
    $bytes = [System.IO.File]::ReadAllBytes($Path)
    if ($bytes.Length -lt 12) { throw "spritesheet 文件太小，可能下载失败。" }
    $riff = [System.Text.Encoding]::ASCII.GetString($bytes, 0, 4)
    $webp = [System.Text.Encoding]::ASCII.GetString($bytes, 8, 4)
    if ($riff -ne "RIFF" -or $webp -ne "WEBP") {
        throw "spritesheet 不是有效 WebP 文件。"
    }
}

function Install-CodexPet {
    param(
        [Parameter(Mandatory = $true)][string]$InputText,
        [scriptblock]$Progress
    )

    $codexHome = Get-CodexHome
    $petsRoot = Join-Path $codexHome "pets"
    $backupRoot = Join-Path $codexHome "pet-install-backups"
    $logRoot = Join-Path $codexHome "pet-installer-logs"
    New-Item -ItemType Directory -Force -Path $logRoot | Out-Null

    $stamp = Get-Date -Format "yyyyMMdd-HHmmss"
    $logPath = Join-Path $logRoot "codex-pet-install-$stamp.log"

    function Write-Step {
        param([string]$Message)
        $line = "[{0}] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Message
        Add-Content -LiteralPath $logPath -Value $line -Encoding UTF8
        if ($Progress) { & $Progress $line }
    }

    Write-Step "Codex Pet 安装器启动。"
    Write-Step "Codex Home：$codexHome"

    $info = Get-PetInputInfo -InputText $InputText
    Write-Step "识别宠物 slug：$($info.Slug)"

    $links = Get-PetAssetLinks -PageUrl $info.PageUrl -Slug $info.Slug -Log ${function:Write-Step}
    Write-Step "pet.json：$($links.ManifestUrl)"
    Write-Step "spritesheet：$($links.SpritesheetUrl)"

    $tempRoot = Join-Path ([System.IO.Path]::GetTempPath()) ("codex-pet-install-" + [Guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Force -Path $tempRoot | Out-Null
    $originalManifestPath = Join-Path $tempRoot "pet.original.json"
    $patchedManifestPath = Join-Path $tempRoot "pet.json"
    $spritePath = Join-Path $tempRoot "spritesheet.webp"

    Write-Step "下载宠物包到临时目录。"
    Invoke-WebRequest -Uri $links.ManifestUrl -UseBasicParsing -TimeoutSec 45 -OutFile $originalManifestPath
    Invoke-WebRequest -Uri $links.SpritesheetUrl -UseBasicParsing -TimeoutSec 90 -OutFile $spritePath

    $manifest = Get-Content -LiteralPath $originalManifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
    $originalId = [string]$manifest.id
    $safeId = ConvertTo-SafePetId -Value $originalId -Fallback $info.Slug
    if (-not $manifest.displayName) {
        Set-JsonProperty -Object $manifest -Name "displayName" -Value $safeId
    }
    if (-not $manifest.description) {
        Set-JsonProperty -Object $manifest -Name "description" -Value "Installed from codex-pet.org."
    }

    if ($originalId -ne $safeId) {
        Write-Step "原始 id '$originalId' 不适合 Windows 路径，已改为 '$safeId'。"
        Set-JsonProperty -Object $manifest -Name "id" -Value $safeId
    }

    $spriteRel = [string]$manifest.spritesheetPath
    if (-not $spriteRel -or $spriteRel -match "[\\/]" -or $spriteRel -ne "spritesheet.webp") {
        Write-Step "spritesheetPath 已规范为 spritesheet.webp。"
        Set-JsonProperty -Object $manifest -Name "spritesheetPath" -Value "spritesheet.webp"
    }

    Test-WebPFile -Path $spritePath
    Write-Utf8NoBomFile -Path $patchedManifestPath -Text (($manifest | ConvertTo-Json -Depth 20) + [Environment]::NewLine)
    Get-Content -LiteralPath $patchedManifestPath -Raw -Encoding UTF8 | ConvertFrom-Json | Out-Null

    $target = Join-Path $petsRoot $safeId
    $backupPath = $null
    New-Item -ItemType Directory -Force -Path $petsRoot | Out-Null

    Write-Step "准备安装到：$target"
    if (Test-Path -LiteralPath $target) {
        New-Item -ItemType Directory -Force -Path $backupRoot | Out-Null
        $backupPath = Join-Path $backupRoot "$safeId-$stamp"
        Write-Step "发现同名目录，先备份到：$backupPath"
        Move-Item -LiteralPath $target -Destination $backupPath
    }

    $installOk = $false
    try {
        New-Item -ItemType Directory -Force -Path $target | Out-Null
        Copy-Item -LiteralPath $patchedManifestPath -Destination (Join-Path $target "pet.json") -Force
        Copy-Item -LiteralPath $spritePath -Destination (Join-Path $target "spritesheet.webp") -Force

        Get-Content -LiteralPath (Join-Path $target "pet.json") -Raw -Encoding UTF8 | ConvertFrom-Json | Out-Null
        Test-WebPFile -Path (Join-Path $target "spritesheet.webp")
        $installOk = $true
    } catch {
        Write-Step "安装失败：$($_.Exception.Message)"
        if ($backupPath -and (Test-Path -LiteralPath $backupPath) -and -not (Test-Path -LiteralPath $target)) {
            Move-Item -LiteralPath $backupPath -Destination $target
            Write-Step "已恢复备份目录。"
        }
        throw
    }

    $spriteItem = Get-Item -LiteralPath (Join-Path $target "spritesheet.webp")
    Write-Step "安装完成：$($manifest.displayName) -> $target"
    Write-Step "spritesheet 大小：$($spriteItem.Length) bytes"
    Write-Step "日志：$logPath"
    Write-Step "提示：如果 Codex 设置里暂时看不到，请重启 Codex 后再打开 Settings -> Appearance / Pets。"

    return [pscustomobject]@{
        Status = "ok"
        DisplayName = [string]$manifest.displayName
        Id = $safeId
        InstallPath = $target
        BackupPath = $backupPath
        LogPath = $logPath
        SpriteBytes = $spriteItem.Length
    }
}

function Show-InstallerGui {
    Add-Type -AssemblyName System.Windows.Forms
    Add-Type -AssemblyName System.Drawing

    [System.Windows.Forms.Application]::EnableVisualStyles()

    $defaultClientSize = New-Object System.Drawing.Size(852, 820)
    $minimumClientSize = New-Object System.Drawing.Size(852, 720)
    $windowSettings = Get-InstallerWindowSettings -MinimumClientSize $minimumClientSize -DefaultClientSize $defaultClientSize

    $form = New-Object System.Windows.Forms.Form
    $form.Text = "Codex Pet 安装器 - codex-pet.org"
    $form.AutoScaleMode = [System.Windows.Forms.AutoScaleMode]::Dpi
    $form.ClientSize = $windowSettings.ClientSize
    $form.StartPosition = "CenterScreen"
    $form.FormBorderStyle = "Sizable"
    $form.MaximizeBox = $true
    $form.MinimizeBox = $true
    $outerWidth = $form.Width - $form.ClientSize.Width
    $outerHeight = $form.Height - $form.ClientSize.Height
    $form.MinimumSize = New-Object System.Drawing.Size(($minimumClientSize.Width + $outerWidth), ($minimumClientSize.Height + $outerHeight))
    $form.BackColor = [System.Drawing.Color]::FromArgb(246, 248, 251)

    $anchorTopLeftRight = [System.Windows.Forms.AnchorStyles]::Top -bor [System.Windows.Forms.AnchorStyles]::Left -bor [System.Windows.Forms.AnchorStyles]::Right
    $anchorAll = [System.Windows.Forms.AnchorStyles]::Top -bor [System.Windows.Forms.AnchorStyles]::Bottom -bor [System.Windows.Forms.AnchorStyles]::Left -bor [System.Windows.Forms.AnchorStyles]::Right
    $anchorBottomLeft = [System.Windows.Forms.AnchorStyles]::Bottom -bor [System.Windows.Forms.AnchorStyles]::Left
    $anchorBottomLeftRight = [System.Windows.Forms.AnchorStyles]::Bottom -bor [System.Windows.Forms.AnchorStyles]::Left -bor [System.Windows.Forms.AnchorStyles]::Right
    $contentWidth = [Math]::Max(800, $form.ClientSize.Width - 52)

    $iconPath = Join-Path $PSScriptRoot "codex-pet-org.ico"
    if (Test-Path -LiteralPath $iconPath) {
        $form.Icon = New-Object System.Drawing.Icon($iconPath)
    }

    $title = New-Object System.Windows.Forms.Label
    $title.Text = "Codex Pet 安装器"
    $title.Font = New-Object System.Drawing.Font("Microsoft YaHei UI", 18, [System.Drawing.FontStyle]::Bold)
    $title.AutoSize = $true
    $title.Left = 24
    $title.Top = 18
    $form.Controls.Add($title)

    $subtitle = New-Object System.Windows.Forms.Label
    $subtitle.Text = "专用于 https://codex-pet.org/ 的 Codex 宠物安装与管理。支持网址、slug 或 npx 安装命令。"
    $subtitle.Font = New-Object System.Drawing.Font("Microsoft YaHei UI", 9)
    $subtitle.AutoSize = $false
    $subtitle.Left = 26
    $subtitle.Top = 58
    $subtitle.Width = $contentWidth
    $subtitle.Height = 24
    $subtitle.Anchor = $anchorTopLeftRight
    $form.Controls.Add($subtitle)

    $urlLabel = New-Object System.Windows.Forms.Label
    $urlLabel.Text = "宠物网址、slug 或 npx 命令"
    $urlLabel.Left = 26
    $urlLabel.Top = 96
    $urlLabel.Width = 300
    $urlLabel.Height = 22
    $form.Controls.Add($urlLabel)

    $urlBox = New-Object System.Windows.Forms.TextBox
    $urlBox.Left = 26
    $urlBox.Top = 120
    $urlBox.Width = $contentWidth
    $urlBox.Height = 28
    $urlBox.Font = New-Object System.Drawing.Font("Consolas", 10)
    $urlBox.Anchor = $anchorTopLeftRight
    $form.Controls.Add($urlBox)

    try {
        if ([System.Windows.Forms.Clipboard]::ContainsText()) {
            $clip = [System.Windows.Forms.Clipboard]::GetText()
            if ($clip -match "codex-pet\.org/.*/pets/") { $urlBox.Text = $clip.Trim() }
        }
    } catch {}

    $installButton = New-Object System.Windows.Forms.Button
    $installButton.Text = "安装到 Codex"
    $installButton.Left = 26
    $installButton.Top = 164
    $installButton.Width = 140
    $installButton.Height = 34
    $form.Controls.Add($installButton)

    $openPetsButton = New-Object System.Windows.Forms.Button
    $openPetsButton.Text = "打开 pets 文件夹"
    $openPetsButton.Left = 180
    $openPetsButton.Top = 164
    $openPetsButton.Width = 140
    $openPetsButton.Height = 34
    $form.Controls.Add($openPetsButton)

    $logBox = New-Object System.Windows.Forms.TextBox
    $logBox.Left = 26
    $logBox.Top = 216
    $logBox.Width = $contentWidth
    $logBox.Height = 96
    $logBox.Multiline = $true
    $logBox.ScrollBars = "Vertical"
    $logBox.ReadOnly = $true
    $logBox.Font = New-Object System.Drawing.Font("Consolas", 9)
    $logBox.Anchor = $anchorTopLeftRight
    $form.Controls.Add($logBox)

    $manageLabel = New-Object System.Windows.Forms.Label
    $manageLabel.Text = "已安装自定义宠物"
    $manageLabel.Font = New-Object System.Drawing.Font("Microsoft YaHei UI", 11, [System.Drawing.FontStyle]::Bold)
    $manageLabel.AutoSize = $true
    $manageLabel.Left = 26
    $manageLabel.Top = 334
    $form.Controls.Add($manageLabel)

    $cardWidth = 176
    $cardHeight = 168
    $cardMargin = 6
    $cardNormalBack = [System.Drawing.Color]::White
    $cardSelectedBack = [System.Drawing.Color]::FromArgb(226, 241, 255)
    $cardHoverBack = [System.Drawing.Color]::FromArgb(240, 247, 255)
    $cardText = [System.Drawing.Color]::FromArgb(35, 43, 55)
    $cardMuted = [System.Drawing.Color]::FromArgb(106, 118, 133)
    $state = [pscustomobject]@{
        SelectedPet = $null
        SelectedCard = $null
        Cards = New-Object System.Collections.ArrayList
        LastNormalClientSize = $form.ClientSize
    }

    $toolTip = New-Object System.Windows.Forms.ToolTip
    $toolTip.AutoPopDelay = 8000
    $toolTip.InitialDelay = 350

    $petCardsPanel = New-Object System.Windows.Forms.FlowLayoutPanel
    $petCardsPanel.Left = 26
    $petCardsPanel.Top = 364
    $petCardsPanel.Width = $contentWidth
    $petCardsPanel.Height = [Math]::Max(246, $form.ClientSize.Height - 474)
    $petCardsPanel.Padding = New-Object System.Windows.Forms.Padding(8)
    $petCardsPanel.AutoScroll = $true
    $petCardsPanel.WrapContents = $true
    $petCardsPanel.FlowDirection = [System.Windows.Forms.FlowDirection]::LeftToRight
    $petCardsPanel.BackColor = [System.Drawing.Color]::FromArgb(238, 242, 247)
    $petCardsPanel.BorderStyle = [System.Windows.Forms.BorderStyle]::FixedSingle
    $petCardsPanel.Anchor = $anchorAll
    $form.Controls.Add($petCardsPanel)

    $refreshPetsButton = New-Object System.Windows.Forms.Button
    $refreshPetsButton.Text = "刷新列表"
    $refreshPetsButton.Left = 26
    $refreshPetsButton.Top = 728
    $refreshPetsButton.Width = 110
    $refreshPetsButton.Height = 32
    $refreshPetsButton.Anchor = $anchorBottomLeft
    $form.Controls.Add($refreshPetsButton)

    $deletePetButton = New-Object System.Windows.Forms.Button
    $deletePetButton.Text = "移到备份（删除）"
    $deletePetButton.Left = 150
    $deletePetButton.Top = 728
    $deletePetButton.Width = 150
    $deletePetButton.Height = 32
    $deletePetButton.Enabled = $false
    $deletePetButton.Anchor = $anchorBottomLeft
    $form.Controls.Add($deletePetButton)

    $openBackupButton = New-Object System.Windows.Forms.Button
    $openBackupButton.Text = "打开备份"
    $openBackupButton.Left = 314
    $openBackupButton.Top = 728
    $openBackupButton.Width = 110
    $openBackupButton.Height = 32
    $openBackupButton.Anchor = $anchorBottomLeft
    $form.Controls.Add($openBackupButton)

    $footer = New-Object System.Windows.Forms.Label
    $footer.Text = "安装/删除会同步到 %CODEX_HOME%\\pets 或 %USERPROFILE%\\.codex\\pets；Codex 设置页可能需要关闭重开或重启。"
    $footer.Left = 26
    $footer.Top = 782
    $footer.Width = $contentWidth
    $footer.Height = 38
    $footer.Anchor = $anchorBottomLeftRight
    $form.Controls.Add($footer)

    $appendLog = {
        param([string]$Line)
        $logBox.AppendText($Line + [Environment]::NewLine)
        [System.Windows.Forms.Application]::DoEvents()
    }

    $trimText = {
        param([string]$Text, [int]$MaxLength)
        if (-not $Text) { return "" }
        if ($Text.Length -le $MaxLength) { return $Text }
        if ($MaxLength -le 3) { return $Text.Substring(0, $MaxLength) }
        return ($Text.Substring(0, $MaxLength - 3) + "...")
    }

    $disposeCard = {
        param([System.Windows.Forms.Control]$Control)
        foreach ($child in @($Control.Controls)) {
            & $disposeCard $child
        }
        if ($Control -is [System.Windows.Forms.PictureBox]) {
            $image = $Control.Image
            $Control.Image = $null
            if ($image) { try { $image.Dispose() } catch {} }
        }
        $Control.Dispose()
    }

    $selectCard = {
        param([System.Windows.Forms.Panel]$Card)
        if (-not $Card) { return }
        foreach ($existingCard in @($state.Cards)) {
            $selected = [object]::ReferenceEquals($existingCard, $Card)
            $existingCard.BackColor = $(if ($selected) { $cardSelectedBack } else { $cardNormalBack })
            foreach ($child in @($existingCard.Controls)) {
                if ($child.Name -eq "selectedBadge") {
                    $child.Visible = $selected
                }
            }
        }
        $state.SelectedCard = $Card
        $state.SelectedPet = $Card.Tag
        $deletePetButton.Enabled = $true
    }

    $wireCardClick = {
        param([System.Windows.Forms.Control]$Control, [System.Windows.Forms.Panel]$Card)
        if ([object]::ReferenceEquals($Control, $Card)) {
            $Control.Add_Click({
                param($sender, $eventArgs)
                & $selectCard ([System.Windows.Forms.Panel]$sender)
            })
        } else {
            $Control.Tag = $Card
            $Control.Add_Click({
                param($sender, $eventArgs)
                & $selectCard ([System.Windows.Forms.Panel]$sender.Tag)
            })
        }
    }

    $createPetCard = {
        param($Pet)

        $bitmap = Get-PetPreviewBitmap -Pet $Pet -Log $appendLog
        if (-not $bitmap -or $bitmap.Width -le 0 -or $bitmap.Height -le 0) {
            if ($bitmap) { try { $bitmap.Dispose() } catch {} }
            $bitmap = New-PetPlaceholderBitmap -Text "Preview"
            & $appendLog "预览异常，已使用占位图：$($Pet.FolderName)"
        }
        & $appendLog ("预览载入：{0}  {1}x{2}  {3}" -f $Pet.FolderName, $bitmap.Width, $bitmap.Height, $bitmap.PixelFormat)

        $card = New-Object System.Windows.Forms.Panel
        $card.Width = $cardWidth
        $card.Height = $cardHeight
        $card.Margin = New-Object System.Windows.Forms.Padding($cardMargin)
        $card.BackColor = $cardNormalBack
        $card.BorderStyle = [System.Windows.Forms.BorderStyle]::FixedSingle
        $card.Tag = $Pet
        $card.Cursor = [System.Windows.Forms.Cursors]::Hand

        $picture = New-Object System.Windows.Forms.PictureBox
        $picture.Width = 76
        $picture.Height = 86
        $picture.Left = [int](($cardWidth - $picture.Width) / 2)
        $picture.Top = 12
        $picture.SizeMode = [System.Windows.Forms.PictureBoxSizeMode]::CenterImage
        $picture.Image = $bitmap
        $picture.BackColor = [System.Drawing.Color]::Transparent
        $picture.Cursor = [System.Windows.Forms.Cursors]::Hand
        $card.Controls.Add($picture)

        $nameLabel = New-Object System.Windows.Forms.Label
        $nameLabel.Left = 10
        $nameLabel.Top = 103
        $nameLabel.Width = $cardWidth - 20
        $nameLabel.Height = 36
        $nameLabel.TextAlign = [System.Drawing.ContentAlignment]::MiddleCenter
        $nameLabel.Font = New-Object System.Drawing.Font("Microsoft YaHei UI", 9, [System.Drawing.FontStyle]::Bold)
        $nameLabel.ForeColor = $cardText
        $nameLabel.BackColor = [System.Drawing.Color]::Transparent
        $nameLabel.AutoEllipsis = $true
        $nameLabel.Text = (& $trimText ([string]$Pet.DisplayName) 30)
        $nameLabel.Cursor = [System.Windows.Forms.Cursors]::Hand
        $card.Controls.Add($nameLabel)

        $metaLabel = New-Object System.Windows.Forms.Label
        $metaLabel.Left = 10
        $metaLabel.Top = 140
        $metaLabel.Width = $cardWidth - 20
        $metaLabel.Height = 18
        $metaLabel.TextAlign = [System.Drawing.ContentAlignment]::MiddleCenter
        $metaLabel.Font = New-Object System.Drawing.Font("Microsoft YaHei UI", 8)
        $metaLabel.ForeColor = $cardMuted
        $metaLabel.BackColor = [System.Drawing.Color]::Transparent
        $metaLabel.AutoEllipsis = $true
        $petMeta = if ($Pet.Id) { [string]$Pet.Id } else { [string]$Pet.FolderName }
        $metaLabel.Text = (& $trimText $petMeta 26)
        $metaLabel.Cursor = [System.Windows.Forms.Cursors]::Hand
        $card.Controls.Add($metaLabel)

        $badge = New-Object System.Windows.Forms.Label
        $badge.Name = "selectedBadge"
        $badge.Text = "✓"
        $badge.Left = $cardWidth - 28
        $badge.Top = 8
        $badge.Width = 18
        $badge.Height = 18
        $badge.Font = New-Object System.Drawing.Font("Microsoft YaHei UI", 10, [System.Drawing.FontStyle]::Bold)
        $badge.ForeColor = [System.Drawing.Color]::FromArgb(0, 120, 215)
        $badge.BackColor = [System.Drawing.Color]::Transparent
        $badge.Visible = $false
        $badge.Cursor = [System.Windows.Forms.Cursors]::Hand
        $card.Controls.Add($badge)

        $tip = "名称：$($Pet.DisplayName)`r`nID：$($Pet.Id)`r`n文件夹：$($Pet.FolderName)`r`n状态：$($Pet.Status)"
        $toolTip.SetToolTip($card, $tip)
        $toolTip.SetToolTip($picture, $tip)
        $toolTip.SetToolTip($nameLabel, $tip)
        $toolTip.SetToolTip($metaLabel, $tip)

        & $wireCardClick $card $card
        & $wireCardClick $picture $card
        & $wireCardClick $nameLabel $card
        & $wireCardClick $metaLabel $card
        & $wireCardClick $badge $card

        $card.Add_MouseEnter({
            param($sender, $eventArgs)
            if (-not [object]::ReferenceEquals($sender, $state.SelectedCard)) {
                $sender.BackColor = $cardHoverBack
            }
        })
        $card.Add_MouseLeave({
            param($sender, $eventArgs)
            if (-not [object]::ReferenceEquals($sender, $state.SelectedCard)) {
                $sender.BackColor = $cardNormalBack
            }
        })

        return $card
    }

    $refreshPetList = {
        $petCardsPanel.SuspendLayout()
        try {
            foreach ($control in @($petCardsPanel.Controls)) {
                $petCardsPanel.Controls.Remove($control)
                & $disposeCard $control
            }
            $state.Cards.Clear()
            $state.SelectedPet = $null
            $state.SelectedCard = $null
            $deletePetButton.Enabled = $false

            $pets = @(Get-InstalledCodexPets)
            if ($pets.Count -eq 0) {
                $empty = New-Object System.Windows.Forms.Label
                $empty.Text = "还没有自定义宠物。粘贴 codex-pet.org 宠物网址或 npx 命令后点击安装。"
                $empty.Width = 740
                $empty.Height = 48
                $empty.Margin = New-Object System.Windows.Forms.Padding(18)
                $empty.TextAlign = [System.Drawing.ContentAlignment]::MiddleCenter
                $empty.ForeColor = $cardMuted
                $petCardsPanel.Controls.Add($empty)
                return
            }

            foreach ($pet in $pets) {
                $card = & $createPetCard $pet
                [void]$state.Cards.Add($card)
                $petCardsPanel.Controls.Add($card)
            }
        } finally {
            $petCardsPanel.ResumeLayout($true)
        }
    }

    $form.Add_FormClosed({
        foreach ($control in @($petCardsPanel.Controls)) {
            try {
                $petCardsPanel.Controls.Remove($control)
                & $disposeCard $control
            } catch {}
        }
        $toolTip.Dispose()
    })

    $form.Add_Resize({
        if ($form.WindowState -eq [System.Windows.Forms.FormWindowState]::Normal) {
            $state.LastNormalClientSize = $form.ClientSize
        }
        $petCardsPanel.PerformLayout()
    })

    $form.Add_FormClosing({
        try {
            Save-InstallerWindowSettings -Form $form -State $state
        } catch {}
    })

    $installButton.Add_Click({
        $installButton.Enabled = $false
        $form.Cursor = [System.Windows.Forms.Cursors]::WaitCursor
        try {
            $logBox.Clear()
            $result = Install-CodexPet -InputText $urlBox.Text -Progress $appendLog
            [System.Windows.Forms.MessageBox]::Show(
                "安装完成：$($result.DisplayName)`r`n`r`n路径：$($result.InstallPath)`r`n`r`n如果设置里暂时看不到，请重启 Codex。",
                "Codex Pet 安装器",
                [System.Windows.Forms.MessageBoxButtons]::OK,
                [System.Windows.Forms.MessageBoxIcon]::Information
            ) | Out-Null
            & $refreshPetList
        } catch {
            $logBox.AppendText("[失败] " + $_.Exception.Message + [Environment]::NewLine)
            [System.Windows.Forms.MessageBox]::Show(
                $_.Exception.Message,
                "安装失败",
                [System.Windows.Forms.MessageBoxButtons]::OK,
                [System.Windows.Forms.MessageBoxIcon]::Error
            ) | Out-Null
        } finally {
            $form.Cursor = [System.Windows.Forms.Cursors]::Default
            $installButton.Enabled = $true
        }
    })

    $openPetsButton.Add_Click({
        $pets = Join-Path (Get-CodexHome) "pets"
        New-Item -ItemType Directory -Force -Path $pets | Out-Null
        Start-Process explorer.exe -ArgumentList $pets
    })

    $refreshPetsButton.Add_Click({
        try {
            & $refreshPetList
        } catch {
            [System.Windows.Forms.MessageBox]::Show(
                $_.Exception.Message,
                "刷新失败",
                [System.Windows.Forms.MessageBoxButtons]::OK,
                [System.Windows.Forms.MessageBoxIcon]::Error
            ) | Out-Null
        }
    })

    $deletePetButton.Add_Click({
        if (-not $state.SelectedPet) {
            [System.Windows.Forms.MessageBox]::Show(
                "请先点击一个宠物卡片。",
                "Codex Pet 安装器",
                [System.Windows.Forms.MessageBoxButtons]::OK,
                [System.Windows.Forms.MessageBoxIcon]::Information
            ) | Out-Null
            return
        }

        $pet = $state.SelectedPet
        $message = "将把这个宠物从 Codex 自定义宠物目录移到备份，不会永久删除。`r`n`r`n名称：$($pet.DisplayName)`r`n文件夹：$($pet.FolderName)`r`n状态：$($pet.Status)`r`n`r`n删除后请关闭重开 Codex 设置页，必要时重启 Codex。"
        $confirm = [System.Windows.Forms.MessageBox]::Show(
            $message,
            "确认移到备份？",
            [System.Windows.Forms.MessageBoxButtons]::YesNo,
            [System.Windows.Forms.MessageBoxIcon]::Warning
        )
        if ($confirm -ne [System.Windows.Forms.DialogResult]::Yes) { return }

        $deletePetButton.Enabled = $false
        $form.Cursor = [System.Windows.Forms.Cursors]::WaitCursor
        try {
            $result = Move-CodexPetToBackup -FolderName $pet.FolderName -Progress $appendLog
            & $refreshPetList
            [System.Windows.Forms.MessageBox]::Show(
                "已移到备份：$($result.BackupPath)`r`n`r`n关闭重开 Codex 设置页或重启 Codex 后会同步。",
                "已删除",
                [System.Windows.Forms.MessageBoxButtons]::OK,
                [System.Windows.Forms.MessageBoxIcon]::Information
            ) | Out-Null
        } catch {
            $logBox.AppendText("[删除失败] " + $_.Exception.Message + [Environment]::NewLine)
            [System.Windows.Forms.MessageBox]::Show(
                $_.Exception.Message,
                "删除失败",
                [System.Windows.Forms.MessageBoxButtons]::OK,
                [System.Windows.Forms.MessageBoxIcon]::Error
            ) | Out-Null
        } finally {
            $form.Cursor = [System.Windows.Forms.Cursors]::Default
            $deletePetButton.Enabled = ($null -ne $state.SelectedPet)
        }
    })

    $openBackupButton.Add_Click({
        $backup = Get-BackupRoot
        New-Item -ItemType Directory -Force -Path $backup | Out-Null
        Start-Process explorer.exe -ArgumentList $backup
    })

    & $refreshPetList

    if ($windowSettings.WindowState -eq "Maximized") {
        $form.WindowState = [System.Windows.Forms.FormWindowState]::Maximized
    }

    [void]$form.ShowDialog()
}

function Test-PetPreviewImageList {
    Add-Type -AssemblyName System.Windows.Forms
    Add-Type -AssemblyName System.Drawing

    $cardWidth = 176
    $cardHeight = 168
    $cardMargin = 6
    $minimumClientSize = New-Object System.Drawing.Size(852, 520)
    $form = New-Object System.Windows.Forms.Form
    $form.AutoScaleMode = [System.Windows.Forms.AutoScaleMode]::Dpi
    $form.ClientSize = $minimumClientSize
    $outerWidth = $form.Width - $form.ClientSize.Width
    $outerHeight = $form.Height - $form.ClientSize.Height
    $form.MinimumSize = New-Object System.Drawing.Size(($minimumClientSize.Width + $outerWidth), ($minimumClientSize.Height + $outerHeight))
    $form.FormBorderStyle = "Sizable"
    $form.ShowInTaskbar = $false
    $form.StartPosition = [System.Windows.Forms.FormStartPosition]::Manual
    $form.Location = New-Object System.Drawing.Point(-2000, -2000)
    $form.Opacity = 0

    $cardsPanel = New-Object System.Windows.Forms.FlowLayoutPanel
    $cardsPanel.Left = 26
    $cardsPanel.Top = 24
    $cardsPanel.Width = $form.ClientSize.Width - 52
    $cardsPanel.Height = 346
    $cardsPanel.Padding = New-Object System.Windows.Forms.Padding(8)
    $cardsPanel.AutoScroll = $true
    $cardsPanel.WrapContents = $true
    $cardsPanel.FlowDirection = [System.Windows.Forms.FlowDirection]::LeftToRight
    $cardsPanel.Anchor = [System.Windows.Forms.AnchorStyles]::Top -bor [System.Windows.Forms.AnchorStyles]::Bottom -bor [System.Windows.Forms.AnchorStyles]::Left -bor [System.Windows.Forms.AnchorStyles]::Right
    $form.Controls.Add($cardsPanel)

    $rowsList = New-Object System.Collections.ArrayList
    $testState = [pscustomobject]@{ SelectedPet = $null; SelectedCard = $null }

    $disposeControlTree = {
        param([System.Windows.Forms.Control]$Control)
        foreach ($child in @($Control.Controls)) {
            & $disposeControlTree $child
        }
        if ($Control -is [System.Windows.Forms.PictureBox]) {
            $image = $Control.Image
            $Control.Image = $null
            if ($image) { try { $image.Dispose() } catch {} }
        }
        $Control.Dispose()
    }

    $makeCard = {
        param($Pet)

        $bitmap = Get-PetPreviewBitmap -Pet $Pet -Log { param($line) Write-Host $line }
        if (-not $bitmap -or $bitmap.Width -le 0 -or $bitmap.Height -le 0) {
            if ($bitmap) { try { $bitmap.Dispose() } catch {} }
            $bitmap = New-PetPlaceholderBitmap -Text "Preview"
        }

        $card = New-Object System.Windows.Forms.Panel
        $card.Width = $cardWidth
        $card.Height = $cardHeight
        $card.Margin = New-Object System.Windows.Forms.Padding($cardMargin)
        $card.Tag = $Pet
        $card.BorderStyle = [System.Windows.Forms.BorderStyle]::FixedSingle

        $picture = New-Object System.Windows.Forms.PictureBox
        $picture.Width = 76
        $picture.Height = 86
        $picture.Left = [int](($cardWidth - $picture.Width) / 2)
        $picture.Top = 12
        $picture.SizeMode = [System.Windows.Forms.PictureBoxSizeMode]::CenterImage
        $picture.Image = $bitmap
        $picture.Tag = $card
        $card.Controls.Add($picture)

        $label = New-Object System.Windows.Forms.Label
        $label.Left = 10
        $label.Top = 103
        $label.Width = $cardWidth - 20
        $label.Height = 36
        $label.Text = [string]$Pet.DisplayName
        $label.TextAlign = [System.Drawing.ContentAlignment]::MiddleCenter
        $label.Tag = $card
        $card.Controls.Add($label)

        [void]$rowsList.Add([pscustomobject]@{
            FolderName = $Pet.FolderName
            DisplayName = $Pet.DisplayName
            Width = $bitmap.Width
            Height = $bitmap.Height
            PixelFormat = [string]$bitmap.PixelFormat
        })

        return $card
    }

    $getMaxColumns = {
        $cards = @($cardsPanel.Controls | Where-Object { $_ -is [System.Windows.Forms.Panel] })
        $rowGroups = @($cards | Group-Object -Property Top)
        $maxColumns = 0
        foreach ($group in $rowGroups) {
            if ($group.Count -gt $maxColumns) { $maxColumns = $group.Count }
        }
        return $maxColumns
    }

    try {
        $sourcePets = @(Get-InstalledCodexPets)
        $layoutPets = @($sourcePets)
        if ($sourcePets.Count -gt 0) {
            while ($layoutPets.Count -lt 5) {
                $layoutPets += $sourcePets[$layoutPets.Count % $sourcePets.Count]
            }
        }

        foreach ($pet in $layoutPets) {
            try {
                $card = & $makeCard $pet
                $cardsPanel.Controls.Add($card)
            } catch {
                throw "卡片预览测试失败：$($pet.FolderName)：$($_.Exception.Message)"
            }
        }

        [void]$form.Handle
        [void]$cardsPanel.Handle
        $form.Show()
        [System.Windows.Forms.Application]::DoEvents()
        $cardsPanel.PerformLayout()
        [System.Windows.Forms.Application]::DoEvents()

        $cards = @($cardsPanel.Controls | Where-Object { $_ -is [System.Windows.Forms.Panel] })
        if ($cards.Count -gt 0) {
            $firstCard = [System.Windows.Forms.Panel]$cards[0]
            $testState.SelectedCard = $firstCard
            $testState.SelectedPet = $firstCard.Tag
        }

        $minColumns = & $getMaxColumns
        if ($cards.Count -ge 5 -and $minColumns -ne 4) {
            throw "最小窗口卡片列数异常：当前最大列数 $minColumns，预期 4。"
        }

        $form.ClientSize = New-Object System.Drawing.Size(1100, $minimumClientSize.Height)
        [System.Windows.Forms.Application]::DoEvents()
        $cardsPanel.PerformLayout()
        [System.Windows.Forms.Application]::DoEvents()
        $wideColumns = & $getMaxColumns
        if ($cards.Count -ge 5 -and $wideColumns -lt 5) {
            throw "拖宽窗口卡片列数异常：当前最大列数 $wideColumns，预期至少 5。"
        }

        foreach ($control in @($cardsPanel.Controls)) {
            $cardsPanel.Controls.Remove($control)
            & $disposeControlTree $control
        }
        [System.Windows.Forms.Application]::DoEvents()

        return [pscustomobject]@{
            Status = "ok"
            SourcePetCount = $sourcePets.Count
            LayoutPetCount = $layoutPets.Count
            CardCount = $cards.Count
            MinColumns = $minColumns
            WideColumns = $wideColumns
            CardSize = "${cardWidth}x${cardHeight}"
            PanelWidth = $cardsPanel.Width
            SelectedName = $(if ($testState.SelectedPet) { $testState.SelectedPet.DisplayName } else { $null })
            Rows = @($rowsList)
        }
    } finally {
        foreach ($control in @($cardsPanel.Controls)) {
            try {
                $cardsPanel.Controls.Remove($control)
                & $disposeControlTree $control
            } catch {}
        }
        $form.Hide()
        $cardsPanel.Dispose()
        $form.Dispose()
    }
}

if ($PreviewSmokeTest) {
    Test-PetPreviewImageList | ConvertTo-Json -Depth 5
} elseif ($BuildThumbnails) {
    Add-Type -AssemblyName System.Windows.Forms
    Add-Type -AssemblyName System.Drawing
    $rows = @()
    foreach ($pet in Get-InstalledCodexPets) {
        $bitmap = Get-PetPreviewBitmap -Pet $pet -Log { param($line) Write-Host $line }
        $bitmap.Dispose()
        $thumbPath = Join-Path (Get-ThumbnailRoot) "$($pet.FolderName).png"
        $rows += [pscustomobject]@{
            FolderName = $pet.FolderName
            DisplayName = $pet.DisplayName
            Thumbnail = $thumbPath
            Exists = Test-Path -LiteralPath $thumbPath
        }
    }
    $rows | ConvertTo-Json -Depth 5
} elseif ($ListPets) {
    Get-InstalledCodexPets | ConvertTo-Json -Depth 5
} elseif ($RemovePetId) {
    $folderName = Resolve-CodexPetFolderName -Value $RemovePetId
    $result = Move-CodexPetToBackup -FolderName $folderName -Progress { param($line) Write-Host $line }
    $result | ConvertTo-Json -Depth 5
} elseif ($NoGui) {
    if (-not $Url) { throw "-NoGui 模式必须提供 -Url。" }
    $result = Install-CodexPet -InputText $Url -Progress { param($line) Write-Host $line }
    $result | ConvertTo-Json -Depth 5
} else {
    Show-InstallerGui
}
