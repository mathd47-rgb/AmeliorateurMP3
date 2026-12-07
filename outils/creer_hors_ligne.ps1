# Fabrique l'ÉDITION HORS LIGNE : un dossier « AmeliorateurMP3_HorsLigne » sur le Bureau, à copier tel quel
# (clé USB, disque, Google Drive / OneDrive…). La personne double-clique sur Installer.exe : tout s'installe
# sans Internet, pour une carte NVIDIA, AMD, Intel, toute carte DirectX 12, ou le processeur seul.
param([string]$Construction = "$env:USERPROFILE\AmeliorateurMP3_construction",
      [string]$Sortie = (Join-Path ([Environment]::GetFolderPath("Desktop")) "AmeliorateurMP3_HorsLigne"))
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$Src = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)

Write-Host "1/4 Paquets hors ligne (téléchargés une fois, puis réutilisés)..."
if (-not (Test-Path (Join-Path $Construction "donnees\modeles\apollo.safetensors"))) {
    & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Src "outils\preparer_paquets.ps1") -Destination $Construction
    if ($LASTEXITCODE) { throw "préparation des paquets impossible" }
}

Write-Host "2/4 Copie des paquets vers $Sortie ..."
New-Item -ItemType Directory -Force $Sortie | Out-Null
robocopy (Join-Path $Construction "donnees") (Join-Path $Sortie "donnees") /MIR /XD app /NFL /NDL /NJH /NJS | Out-Null
if ($LASTEXITCODE -ge 8) { throw "copie des paquets impossible ($LASTEXITCODE)" }

Write-Host "3/4 Copie du code de l'application..."
robocopy $Src (Join-Path $Sortie "donnees\app") /MIR /XD .venv cache __pycache__ data .git .claude ffmpeg modeles roues maj_sauvegarde `
    /XF journal.txt rapport_tests.html installation.log .installe maj_plan.json *.pyc /NFL /NDL /NJH /NJS | Out-Null
if ($LASTEXITCODE -ge 8) { throw "copie du code impossible ($LASTEXITCODE)" }

Write-Host "4/4 Lanceur Installer.exe..."
$csc = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
$exeOut = Join-Path $Sortie "Installer.exe"
$csSrc = Join-Path $Src "outils\lanceur\Installer.cs"
& $csc /nologo /target:exe /platform:anycpu /optimize /r:System.Windows.Forms.dll /r:System.IO.Compression.dll /r:System.IO.Compression.FileSystem.dll "/out:$exeOut" "$csSrc"
if ($LASTEXITCODE) { throw "compilation du lanceur impossible" }
$lisez = @"
AMÉLIORATEUR MP3 — ÉDITION HORS LIGNE
=====================================

Installer : double-cliquez sur « Installer.exe ». Internet n'est PAS nécessaire.
Gardez « Installer.exe » et le dossier « donnees » ensemble (copiez le dossier entier).

L'installateur choisit et TESTE le moteur d'IA adapté à votre carte graphique :
  NVIDIA (CUDA) · AMD Radeon RX 7000/9000 (ROCm) · Intel Arc / Core Ultra (XPU)
  · toute carte DirectX 12 (DirectML) · sinon le processeur (Intel ou AMD).
Une carte n'est utilisée que si elle produit le même son que le processeur, et plus vite.

Si Windows affiche « Windows a protégé votre ordinateur » (programme non signé) :
« Informations complémentaires » puis « Exécuter quand même ».

Espace disque nécessaire : environ 12 Go. Durée : 5 à 15 minutes.
Désinstaller : Paramètres Windows › Applications › Applications installées › Améliorateur MP3.

Mises à jour : si le PC a Internet, l'application recherche (au plus une fois par semaine) des mises à jour des
outils qu'elle emploie et vous les propose ; rien n'est installé sans votre accord, et une mise à jour qui
changerait le son produit est automatiquement annulée.

Licences des composants fournis : dossier donnees\app (LICENSE-APOLLO.txt : CC BY-SA 4.0),
donnees\ffmpeg (FFmpeg, GPL), Python (PSF), PyTorch (BSD), Qt/PySide6 (LGPL), Demucs (MIT).
"@
[IO.File]::WriteAllText((Join-Path $Sortie "LISEZ-MOI.txt"), $lisez, (New-Object Text.UTF8Encoding $true))
$tot = (Get-ChildItem $Sortie -Recurse -File | Measure-Object Length -Sum).Sum / 1GB
Write-Host ""
Write-Host ("Édition hors ligne prête : $Sortie ({0:N2} Go)" -f $tot) -ForegroundColor Green
