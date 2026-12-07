# Fabrique « Installer_AmeliorateurMP3.exe » : un seul fichier à envoyer.
# La personne double-clique dessus : les fichiers sont copiés dans %LOCALAPPDATA%\Programs\AmeliorateurMP3,
# puis installer.ps1 installe tout le reste (Python, FFmpeg, IA…) et ouvre l'application.
# Outil intégré à Windows utilisé : IExpress (aucun logiciel tiers).
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$Src = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Desk = [Environment]::GetFolderPath("Desktop")
$Out = Join-Path $Desk "Installer_AmeliorateurMP3.exe"
$Work = Join-Path $env:TEMP "AmeliorateurMP3_build"
Remove-Item $Work -Recurse -Force -ErrorAction SilentlyContinue
$Stage = Join-Path $Work "app"
New-Item -ItemType Directory -Force $Stage | Out-Null

Write-Host "1/3 Copie du code de l'application (sans environnement, cache ni données personnelles)..."
robocopy $Src $Stage /E /XD .venv cache __pycache__ data .git .claude ffmpeg modeles roues maj_sauvegarde /XF journal.txt rapport_tests.html installation.log .installe *.pyc /NFL /NDL /NJH /NJS | Out-Null
if ($LASTEXITCODE -ge 8) { throw "copie impossible ($LASTEXITCODE)" }
$zip = Join-Path $Work "app.zip"
Compress-Archive -Path (Join-Path $Stage "*") -DestinationPath $zip -CompressionLevel Optimal

Write-Host "2/3 Préparation du lanceur d'installation..."
$setup = @'
@echo off
chcp 65001 >nul
title Installation - Ameliorateur MP3
set "DEST=%LOCALAPPDATA%\Programs\AmeliorateurMP3"
rem L'extracteur est 32 bits : on utilise le PowerShell 64 bits de Windows (registre et chemins exacts)
set "PS=%WINDIR%\System32\WindowsPowerShell\v1.0\powershell.exe"
if exist "%WINDIR%\Sysnative\WindowsPowerShell\v1.0\powershell.exe" set "PS=%WINDIR%\Sysnative\WindowsPowerShell\v1.0\powershell.exe"
echo.
echo  Copie de l'application dans %DEST% ...
"%PS%" -NoProfile -ExecutionPolicy Bypass -Command "New-Item -ItemType Directory -Force $env:DEST | Out-Null; Expand-Archive -Force -LiteralPath '%~dp0app.zip' -DestinationPath $env:DEST"
if errorlevel 1 (
    echo  Copie impossible.
    pause
    exit /b 1
)
echo ok> "%DEST%\.installe"
"%PS%" -NoProfile -ExecutionPolicy Bypass -File "%DEST%\installer.ps1"
'@
[IO.File]::WriteAllText((Join-Path $Work "setup.cmd"), $setup, (New-Object Text.UTF8Encoding $false))

$sed = @"
[Version]
Class=IEXPRESS
SEDVersion=3
[Options]
PackagePurpose=InstallApp
ShowInstallProgramWindow=0
HideExtractAnimation=1
UseLongFileName=1
InsideCompressed=0
CAB_FixedSize=0
CAB_ResvCodeSigning=0
RebootMode=N
InstallPrompt=%InstallPrompt%
DisplayLicense=%DisplayLicense%
FinishMessage=%FinishMessage%
TargetName=%TargetName%
FriendlyName=%FriendlyName%
AppLaunched=%AppLaunched%
PostInstallCmd=%PostInstallCmd%
AdminQuietInstCmd=%AdminQuietInstCmd%
UserQuietInstCmd=%UserQuietInstCmd%
SourceFiles=SourceFiles
[Strings]
InstallPrompt=Installer l'Ameliorateur MP3 sur ce PC ? (5 a 20 minutes, connexion Internet necessaire)
DisplayLicense=
FinishMessage=
TargetName=$Out
FriendlyName=Ameliorateur MP3 - Installation
AppLaunched=cmd /c setup.cmd
PostInstallCmd=<None>
AdminQuietInstCmd=
UserQuietInstCmd=
FILE0="setup.cmd"
FILE1="app.zip"
[SourceFiles]
SourceFiles0=$Work\
[SourceFiles0]
%FILE0%=
%FILE1%=
"@
$sedPath = Join-Path $Work "installateur.sed"
[IO.File]::WriteAllText($sedPath, $sed, [Text.Encoding]::Default)

Write-Host "3/3 Création de l'exécutable (IExpress)..."
Remove-Item $Out -Force -ErrorAction SilentlyContinue
# La version 32 bits d'IExpress (SysWOW64) : la version 64 bits échoue sans message sur Windows 11
$iex = "$env:WINDIR\SysWOW64\iexpress.exe"
if (-not (Test-Path $iex)) { $iex = "$env:WINDIR\System32\iexpress.exe" }
$p = Start-Process $iex -ArgumentList "/N", "/Q", "/M", $sedPath -Wait -PassThru     # chemin sans espace (%TEMP%) : pas de guillemets, IExpress les refuse
if (-not (Test-Path $Out)) { throw "IExpress n'a pas produit l'installateur (code $($p.ExitCode))." }

# Variante .zip (pour qui préfère, ou si l'.exe est bloqué par un filtre de messagerie)
$zipOut = Join-Path $Desk "AmeliorateurMP3_partage.zip"
Copy-Item $zip $zipOut -Force
Remove-Item $Work -Recurse -Force -ErrorAction SilentlyContinue
Write-Host ""
Write-Host ("Créé : " + $Out + " (" + [math]::Round((Get-Item $Out).Length / 1KB) + " Ko)") -ForegroundColor Green
Write-Host ("Variante : " + $zipOut + " (décompresser puis lancer Installer.bat)") -ForegroundColor Green
