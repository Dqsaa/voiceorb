# Builds dist\VoiceOrb\VoiceOrb.exe with PyInstaller and adds a desktop shortcut.
#
#   .\scripts\build.ps1
#
# Quit VoiceOrb first if it's running (Windows locks the files of a running exe).
# The PyInstaller settings live in VoiceOrb.spec in the project root.

$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot
Push-Location $root
try {
    $py = ".\.venv\Scripts\python.exe"

    Write-Host "1/4 Generating icon..." -ForegroundColor Cyan
    & $py scripts\make_icon.py
    if ($LASTEXITCODE -ne 0) { throw "make_icon.py failed" }

    Write-Host "2/4 Running PyInstaller (takes a few minutes)..." -ForegroundColor Cyan
    & $py -m PyInstaller VoiceOrb.spec --noconfirm --clean
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

    Write-Host "3/4 Copying .env next to the exe..." -ForegroundColor Cyan
    if (Test-Path .env) {
        Copy-Item .env dist\VoiceOrb\.env -Force
    } else {
        Write-Warning "No .env found - copy one into dist\VoiceOrb\ before running the exe."
    }

    Write-Host "4/4 Creating desktop shortcut..." -ForegroundColor Cyan
    & "$PSScriptRoot\shortcut.ps1"

    Write-Host "Done! Double-click VoiceOrb on your desktop." -ForegroundColor Green
} finally {
    Pop-Location
}
