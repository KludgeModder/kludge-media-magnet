<#
.SYNOPSIS
Creates a Desktop shortcut for VLC using the custom Media Magnet / AIMP skin and themed cone icon.
#>
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$desktop = [Environment]::GetFolderPath("Desktop")
if (-not $desktop) {
    $desktop = Join-Path $env:USERPROFILE "Desktop"
}

$vlcCandidates = @(
    "C:\Program Files\VideoLAN\VLC\vlc.exe",
    "C:\Program Files (x86)\VideoLAN\VLC\vlc.exe"
)
$vlcExe = $vlcCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $vlcExe) {
    throw "vlc.exe was not found in standard Program Files locations."
}

# Remove legacy VLC (Music Magnet) shortcut if present
$legacyShortcut = Join-Path $desktop "VLC (Music Magnet).lnk"
if (Test-Path -LiteralPath $legacyShortcut) {
    Remove-Item -LiteralPath $legacyShortcut -Force
}

$skinPath = Join-Path $root "media_magnet\assets\vlc_skin\media_magnet_aimp.vlt"
$iconPath = Join-Path $root "media_magnet\assets\vlc_aimp.ico"
$shortcutPath = Join-Path $desktop "VLC (Media Magnet).lnk"

$wsh = New-Object -ComObject WScript.Shell
$sc = $wsh.CreateShortcut($shortcutPath)
$sc.TargetPath = $vlcExe
$sc.Arguments = "--intf skins2 --skins2-last `"$skinPath`""
$sc.WorkingDirectory = Split-Path -Parent $vlcExe
$sc.IconLocation = $iconPath
$sc.Description = "VLC Media Player (Media Magnet & AIMP Theme)"
$sc.Save()

Write-Host "Created shortcut: $shortcutPath"
