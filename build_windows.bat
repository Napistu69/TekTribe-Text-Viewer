@echo off
rem Double-click wrapper for build_windows.ps1. Extra arguments are passed through.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build_windows.ps1" %*
echo.
pause
