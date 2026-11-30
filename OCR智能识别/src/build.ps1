$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

dotnet publish OcrMiniApp.csproj -c Release -r win-x64 --self-contained true -o publish
if ($LASTEXITCODE -ne 0) { throw "dotnet publish failed" }
