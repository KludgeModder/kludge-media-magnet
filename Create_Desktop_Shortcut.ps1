<#
.SYNOPSIS
Creates a Desktop shortcut for Media Magnet using the custom AIMP-styled Magnet icon.
#>
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$desktop = [Environment]::GetFolderPath("Desktop")
if (-not $desktop) {
    $desktop = Join-Path $env:USERPROFILE "Desktop"
}

# Remove legacy Music Magnet shortcut if present
$legacyShortcut = Join-Path $desktop "Music Magnet.lnk"
if (Test-Path -LiteralPath $legacyShortcut) {
    Remove-Item -LiteralPath $legacyShortcut -Force
}

$shortcutPath = Join-Path $desktop "Media Magnet.lnk"
$targetBat = Join-Path $root "Launch_Media_Magnet.bat"
$iconPath = Join-Path $root "media_magnet\assets\media_magnet.ico"

$wsh = New-Object -ComObject WScript.Shell
$sc = $wsh.CreateShortcut($shortcutPath)
$sc.TargetPath = $targetBat
$sc.WorkingDirectory = $root
$sc.IconLocation = $iconPath
$sc.Description = "Launch Media Magnet (YouTube Audio & Video Archiver + AIMP/VLC Bridge)"
$sc.Save()

Write-Host "Created shortcut: $shortcutPath"
