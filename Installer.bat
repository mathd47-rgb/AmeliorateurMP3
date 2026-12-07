@echo off
rem Installe l'Ameliorateur MP3 sur ce PC (Python, FFmpeg, IA, raccourci).
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer.ps1"
echo.
pause
