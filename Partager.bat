@echo off
rem Fabrique l'installateur a partager.
rem  1 (par defaut) : EDITION HORS LIGNE - dossier "AmeliorateurMP3_HorsLigne" sur le Bureau (~8,5 Go) :
rem                   tout est inclus, aucune connexion necessaire chez la personne. Elle lance Installer.exe.
rem  2              : edition legere en ligne - "Installer_AmeliorateurMP3.exe" (~360 Ko), telecharge tout.
chcp 65001 >nul
cd /d "%~dp0"
echo.
echo  1 = Edition HORS LIGNE (tout inclus, ~8,5 Go, recommande)
echo  2 = Edition legere EN LIGNE (~360 Ko, Internet necessaire a l'installation)
set CHOIX=1
set /p CHOIX="Votre choix (Entree = 1) : "
if "%CHOIX%"=="2" (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0outils\creer_installateur.ps1"
) else (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0outils\creer_hors_ligne.ps1"
    echo.
    echo  A partager : le dossier "AmeliorateurMP3_HorsLigne" ENTIER ^(cle USB, disque, Google Drive...^).
    echo  La personne double-clique sur Installer.exe.
)
echo.
echo  Windows peut afficher "Windows a protege votre ordinateur" (programme non signe) :
echo  cliquer sur "Informations complementaires" puis "Executer quand meme".
pause
