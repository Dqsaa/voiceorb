# Creates a "VoiceOrb" shortcut on your desktop.
#
#   .\scripts\shortcut.ps1        -> points to the packaged dist\VoiceOrb\VoiceOrb.exe
#   .\scripts\shortcut.ps1 -Dev   -> runs the code from this folder with pythonw (no build needed)

param([switch]$Dev)

$root = Split-Path $PSScriptRoot
$desktop = [Environment]::GetFolderPath("Desktop")   # works with OneDrive desktops too
$lnkPath = Join-Path $desktop "VoiceOrb.lnk"

$shell = New-Object -ComObject WScript.Shell
$lnk = $shell.CreateShortcut($lnkPath)

if ($Dev) {
    $lnk.TargetPath = "$root\.venv\Scripts\pythonw.exe"   # pythonw = no console window
    $lnk.Arguments = "`"$root\voice_orb\main.py`""
    $lnk.WorkingDirectory = $root
    $lnk.IconLocation = "$root\assets\orb.ico,0"
} else {
    $exe = "$root\dist\VoiceOrb\VoiceOrb.exe"
    if (-not (Test-Path $exe)) { throw "Not built yet - run .\scripts\build.ps1 first (or use -Dev)." }
    $lnk.TargetPath = $exe
    $lnk.WorkingDirectory = Split-Path $exe
    $lnk.IconLocation = "$exe,0"
}
$lnk.Description = "VoiceOrb - Claude voice assistant"
$lnk.Save()
Write-Host "Created shortcut: $lnkPath -> $($lnk.TargetPath)"
