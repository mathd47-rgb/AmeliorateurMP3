@echo off
rem Lance l'Ameliorateur MP3.
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    powershell -NoProfile -Command "Add-Type -AssemblyName PresentationFramework; [void][System.Windows.MessageBox]::Show('L''application n''est pas encore installee sur ce PC. Lancez Installer.bat (ou l''installateur recu).', 'Ameliorateur MP3', 'OK', 'Warning')"
    exit /b 1
)
rem Verification complete des bibliotheques seulement apres une installation ou une mise a jour
rem (elle prend ~5 s ; l'installateur efface le temoin) ; ensuite le demarrage est direct.
set STAMP=.venv\verifie.txt
if not exist "%STAMP%" (
    ".venv\Scripts\python.exe" -c "import PySide6, torch, demucs, pedalboard, sounddevice, soundfile, pyloudnorm, scipy, safetensors" 2>nul
    if errorlevel 1 goto :manque
    echo ok> "%STAMP%"
)
start "" ".venv\Scripts\pythonw.exe" -m app.main %*
exit /b 0

:manque
powershell -NoProfile -Command "Add-Type -AssemblyName PresentationFramework; [void][System.Windows.MessageBox]::Show('Des bibliotheques manquent ou leur installation n''est pas terminee. Relancez l''installateur : il reprend la ou il s''est arrete.', 'Ameliorateur MP3', 'OK', 'Warning')"
echo.
echo  L'application ne peut pas demarrer : des bibliotheques manquent.
echo  Detail :
".venv\Scripts\python.exe" -c "import PySide6, torch, demucs, pedalboard, sounddevice, soundfile, pyloudnorm, scipy, safetensors"
echo.
pause
exit /b 1
