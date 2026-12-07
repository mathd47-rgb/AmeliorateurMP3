@echo off
rem Desinstalle l'Ameliorateur MP3 : raccourcis, entree Windows, dossier de l'application et modeles d'IA.
rem Python et FFmpeg, qui peuvent servir a d'autres logiciels, sont conserves.
rem Vos morceaux exportes et vos projets (.amp) ne sont jamais touches.
chcp 65001 >nul
set "APPDIR=%~dp0"
if "%APPDIR:~-1%"=="\" set "APPDIR=%APPDIR:~0,-1%"
if not exist "%APPDIR%\.installe" (
    echo.
    echo  Ce dossier n'a pas ete cree par l'installateur : par securite, rien n'est supprime.
    echo  Supprimez-le vous-meme si vous le souhaitez.
    pause
    exit /b 1
)
echo.
echo  Desinstaller l'Ameliorateur MP3 de ce PC ?
echo  Dossier supprime : %APPDIR%
echo  (vos fichiers audio exportes et vos projets .amp sont conserves)
echo.
set /p OK="Tapez O puis Entree pour confirmer : "
if /i not "%OK%"=="O" exit /b 0
taskkill /f /fi "WINDOWTITLE eq Améliorateur MP3*" >nul 2>&1
del "%USERPROFILE%\Desktop\Améliorateur MP3.lnk" >nul 2>&1
powershell -NoProfile -Command "Remove-Item (Join-Path ([Environment]::GetFolderPath('Desktop')) 'Améliorateur MP3.lnk') -ErrorAction SilentlyContinue; Remove-Item (Join-Path ([Environment]::GetFolderPath('Programs')) 'Améliorateur MP3.lnk') -ErrorAction SilentlyContinue; Remove-Item 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\AmeliorateurMP3' -Recurse -ErrorAction SilentlyContinue; Remove-Item 'HKCU:\Software\AmeliorateurMP3' -Recurse -ErrorAction SilentlyContinue; Remove-Item (Join-Path $env:LOCALAPPDATA 'AmeliorateurMP3') -Recurse -Force -ErrorAction SilentlyContinue"
echo  Suppression du dossier de l'application...
cd /d "%TEMP%"
start "" /min cmd /c "timeout /t 2 >nul & rd /s /q "%APPDIR%""
echo  Desinstallation terminee.
timeout /t 3 >nul
