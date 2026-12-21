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

"%~dp0.venv\Scripts\python.exe" -m music_magnet.web.server --host 127.0.0.1 --port %PORT% --open-browser
if errorlevel 1 pause
