@echo off
setlocal
title Music Magnet - Local Engine
cd /d "%~dp0"

set "PORT=8766"
set "URL=http://127.0.0.1:%PORT%"

echo ============================================================
echo   Music Magnet - Starting Local Engine on %URL%
echo   Closing either this window or the Music Magnet window closes both cleanly.
echo ============================================================
echo.

:: Launch browser in a dedicated app window once the local server comes up
start "" powershell -NoProfile -WindowStyle Hidden -Command "Start-Sleep -Seconds 2; $chrome = 'C:\Program Files\Google\Chrome\Application\chrome.exe'; $edge = 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'; if (Test-Path $chrome) { Start-Process $chrome ('--app=' + '%URL%') } elseif (Test-Path $edge) { Start-Process $edge ('--app=' + '%URL%') } else { Start-Process '%URL%' }"

"%~dp0.venv\Scripts\python.exe" -m music_magnet.web.server --host 127.0.0.1 --port %PORT%
if errorlevel 1 pause
