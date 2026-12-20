<#
.SYNOPSIS
Creates a Desktop shortcut for Music Magnet using the custom AIMP-styled Magnet icon.
#>
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$desktop = [Environment]::GetFolderPath("Desktop")
if (-not $desktop) {
    $desktop = Join-Path $env:USERPROFILE "Desktop"
}
$shortcutPath = Join-Path $desktop "Music Magnet.lnk"
$targetBat = Join-Path $root "Launch_Music_Magnet.bat"
$iconPath = Join-Path $root "music_magnet\assets\music_magnet.ico"

$wsh = New-Object -ComObject WScript.Shell
$sc = $wsh.CreateShortcut($shortcutPath)
$sc.TargetPath = $targetBat
$sc.WorkingDirectory = $root
$sc.IconLocation = $iconPath
$sc.Description = "Launch Music Magnet (YouTube Archiver & AIMP Bridge)"
$sc.Save()

Write-Host "Created shortcut: $shortcutPath"
