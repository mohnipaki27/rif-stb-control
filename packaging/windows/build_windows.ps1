# ==============================================================================
#  RIF STB Control — Automated Windows Build & Modern Installer Script
#  Bundles: PySide6 App + ADB + Scrcpy -> Standalone .exe + Inno Setup Installer
# ==============================================================================
$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $RepoRoot

$Version = "8.2.1"
$BuildTools = Join-Path $RepoRoot "build_tools"
$ScrcpyDir = Join-Path $BuildTools "scrcpy"
$ReleaseOut = Join-Path $RepoRoot "release_out"

Write-Host "=== [1/6] Installing Python build dependencies ===" -ForegroundColor Cyan
python -m pip install --upgrade pip
python -m pip install -r (Join-Path $RepoRoot "packaging\windows\requirements-windows.txt")

Write-Host "=== [2/6] Compiling Python sources & running headless Qt6 smoke test ===" -ForegroundColor Cyan
python -m py_compile main.py main_windows.py rif_stb_control\__init__.py rif_stb_control\core\adb_engine.py rif_stb_control\core\apk_inspector.py rif_stb_control\core\app_icons.py rif_stb_control\core\billing.py rif_stb_control\core\config.py rif_stb_control\core\fleet.py rif_stb_control\core\locker.py rif_stb_control\core\provisioner.py rif_stb_control\core\stb_tools.py rif_stb_control\ui_qt\app.py rif_stb_control\ui_qt\dialogs.py rif_stb_control\ui_qt\style.py rif_stb_control\ui_qt\widgets.py

$env:QT_QPA_PLATFORM = "offscreen"
python main_windows.py --smoke-test
if ($LASTEXITCODE -ne 0) { throw "Source smoke test failed!" }

Write-Host "=== [3/6] Downloading official Scrcpy + ADB bundle (Windows x64) ===" -ForegroundColor Cyan
if (Test-Path $BuildTools) { Remove-Item -Recurse -Force $BuildTools }
New-Item -ItemType Directory -Force -Path $ScrcpyDir | Out-Null

$headers = @{ "User-Agent" = "RIF-STB-Control-Builder" }
if ($env:GITHUB_TOKEN) { $headers["Authorization"] = "Bearer $($env:GITHUB_TOKEN)" }
$rel = Invoke-RestMethod -Uri "https://api.github.com/repos/Genymobile/scrcpy/releases/latest" -Headers $headers
$asset = $rel.assets | Where-Object { $_.name -match "scrcpy-win64-.*\.zip$" } | Select-Object -First 1
if (-not $asset) { throw "Could not locate official scrcpy-win64 zip asset!" }

$zipPath = Join-Path $BuildTools $asset.name
Write-Host "Downloading $($asset.name)..." -ForegroundColor Gray
Invoke-WebRequest -Uri $asset.browser_download_url -OutFile $zipPath -UseBasicParsing

$extractTmp = Join-Path $BuildTools "extract"
Expand-Archive -Path $zipPath -DestinationPath $extractTmp -Force
$innerDir = Get-ChildItem -Path $extractTmp -Directory | Select-Object -First 1
if ($innerDir) {
    Copy-Item -Path (Join-Path $innerDir.FullName "*") -Destination $ScrcpyDir -Recurse -Force
} else {
    Copy-Item -Path (Join-Path $extractTmp "*") -Destination $ScrcpyDir -Recurse -Force
}
if (-not (Test-Path (Join-Path $ScrcpyDir "scrcpy.exe"))) { throw "scrcpy.exe missing after extract!" }
if (-not (Test-Path (Join-Path $ScrcpyDir "adb.exe"))) { throw "adb.exe missing after extract!" }
Write-Host "Bundled scrcpy.exe + adb.exe ready!" -ForegroundColor Green

Write-Host "Downloading official Tailscale Windows installer (~1.1 MB)..." -ForegroundColor Gray
$tsInstaller = Join-Path $BuildTools "tailscale-setup-latest.exe"
Invoke-WebRequest -Uri "https://pkgs.tailscale.com/stable/tailscale-setup-latest.exe" -OutFile $tsInstaller -UseBasicParsing
if (-not (Test-Path $tsInstaller)) { throw "Failed to download official tailscale-setup-latest.exe!" }
Write-Host "Bundled official tailscale-setup-latest.exe ready!" -ForegroundColor Green

Write-Host "=== [4/6] Building RIF-STB-Control.exe with PyInstaller ===" -ForegroundColor Cyan
if (Test-Path "dist") { Remove-Item -Recurse -Force "dist" }
if (Test-Path "build") { Remove-Item -Recurse -Force "build" }

python -m PyInstaller `
    --noconfirm `
    --onedir `
    --windowed `
    --name "RIF-STB-Control" `
    --icon "assets\rif-stb-control.ico" `
    --add-data "assets;assets" `
    --add-data "rif_stb_control\scripts\stb-shell.ps1;rif_stb_control\scripts" `
    --exclude-module "gi" `
    --exclude-module "cairo" `
    --exclude-module "rif_stb_control.ui" `
    main_windows.py

# Place bundled scrcpy + adb + official Tailscale installer right next to RIF-STB-Control.exe under tools\
$bundleTools = Join-Path $RepoRoot "dist\RIF-STB-Control\tools\scrcpy"
New-Item -ItemType Directory -Force -Path $bundleTools | Out-Null
Copy-Item -Path (Join-Path $ScrcpyDir "*") -Destination $bundleTools -Recurse -Force
Copy-Item -Path $tsInstaller -Destination (Join-Path $RepoRoot "dist\RIF-STB-Control\tools\tailscale-setup-latest.exe") -Force
# Also copy assets beside exe for direct icon references in Inno Setup
$bundleAssets = Join-Path $RepoRoot "dist\RIF-STB-Control\assets"
New-Item -ItemType Directory -Force -Path $bundleAssets | Out-Null
Copy-Item -Path (Join-Path $RepoRoot "assets\*") -Destination $bundleAssets -Force

Write-Host "=== [5/6] Smoke-testing compiled RIF-STB-Control.exe ===" -ForegroundColor Cyan
$builtExe = Join-Path $RepoRoot "dist\RIF-STB-Control\RIF-STB-Control.exe"
$env:QT_QPA_PLATFORM = "offscreen"
$p = Start-Process -FilePath $builtExe -ArgumentList "--smoke-test" -NoNewWindow -PassThru -Wait
if ($p.ExitCode -ne 0) { throw "Compiled RIF-STB-Control.exe smoke test failed with exit code $($p.ExitCode)!" }
Write-Host "Compiled .exe smoke test PASSED!" -ForegroundColor Green

Write-Host "=== [6/6] Packaging Modern Setup Installer (.exe) & Portable ZIP ===" -ForegroundColor Cyan
if (Test-Path $ReleaseOut) { Remove-Item -Recurse -Force $ReleaseOut }
New-Item -ItemType Directory -Force -Path $ReleaseOut | Out-Null

$portableZip = Join-Path $ReleaseOut "RIF-STB-Control-v$Version-Windows-Portable.zip"
Compress-Archive -Path (Join-Path $RepoRoot "dist\RIF-STB-Control\*") -DestinationPath $portableZip -Force
Write-Host "Created: $portableZip" -ForegroundColor Green

$isccCmd = Get-Command "ISCC.exe" -ErrorAction SilentlyContinue
$isccPath = $null
if ($isccCmd) {
    $isccPath = $isccCmd.Source
} elseif (Test-Path "C:\Program Files (x86)\Inno Setup 6\ISCC.exe") {
    $isccPath = "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
}
if (-not $isccPath) { throw "Inno Setup 6 (ISCC.exe) not found!" }

& $isccPath (Join-Path $RepoRoot "packaging\windows\installer.iss")
if ($LASTEXITCODE -ne 0) { throw "Inno Setup compilation failed!" }

# Generate SHA256SUMS.txt for community integrity verification
$sumFile = Join-Path $ReleaseOut "SHA256SUMS.txt"
$lines = @()
foreach ($f in (Get-ChildItem $ReleaseOut -File | Sort-Object Name)) {
    $hash = (Get-FileHash -Path $f.FullName -Algorithm SHA256).Hash.ToLower()
    $lines += "$hash  $($f.Name)"
}
[System.IO.File]::WriteAllText($sumFile, ($lines -join "`n") + "`n", [System.Text.UTF8Encoding]::new($false))
Write-Host "Generated SHA256SUMS.txt:" -ForegroundColor Cyan
Get-Content $sumFile

Get-ChildItem $ReleaseOut | Format-Table Name, @{Label="SizeMB";Expression={[math]::Round($_.Length/1MB, 2)}}
Write-Host "=== BUILD COMPLETED 100% CLEAN ===" -ForegroundColor Green
