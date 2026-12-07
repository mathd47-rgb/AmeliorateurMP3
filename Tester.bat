@echo off
rem Lance le programme de test de l'Ameliorateur MP3 (136 controles, rapport HTML a la fin).
rem  - Double-clic : test rapide (~2 min) avec un morceau de synthese
rem  - Glisser un MP3 sur ce fichier : test avec ce morceau
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set MODE=
set /p MODE="Test rapide (Entree) ou complet (tapez C) ? "
set ARGS=
if /i "%MODE%"=="C" set ARGS=--complet
if not "%~1"=="" set ARGS=%ARGS% --fichier "%~1"
echo.
".venv\Scripts\python.exe" tests\run_tests.py %ARGS%
echo.
pause
