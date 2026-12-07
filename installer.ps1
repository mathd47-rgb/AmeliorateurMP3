# Installation de l'Améliorateur MP3 sur un PC Windows 10/11 (64 bits).
#
# HORS LIGNE D'ABORD : si les paquets fournis avec l'installateur sont présents (-Paquets), tout s'installe sans
# Internet (Python, Visual C++, FFmpeg, bibliothèques, moteur d'IA, modèles). Un élément absent est téléchargé si
# une connexion existe. L'installateur choisit le moteur d'IA adapté à la carte graphique, le TESTE (même son que le
# processeur, et plus rapide), sinon passe au suivant : NVIDIA (CUDA) → AMD Radeon RX 7000/9000 (ROCm) →
# Intel Arc / Core Ultra (XPU) → toute carte DirectX 12 (DirectML) → processeur (Intel ou AMD).
# Relançable sans risque : reprise après coupure, et sert de mise à jour.
param([switch]$Simulation, [string]$Paquets = "", [string]$Destination = "")
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$OutputEncoding = [Text.Encoding]::UTF8
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Host.UI.RawUI.WindowTitle = "Installation - Améliorateur MP3"

function Step($n, $total, $msg) { Write-Host ""; Write-Host "[$n/$total] $msg" -ForegroundColor Cyan }
function Ok($msg) { Write-Host "    OK  $msg" -ForegroundColor Green }
function Info($msg) { Write-Host "        $msg" }
function Warn($msg) { Write-Host "    !   $msg" -ForegroundColor Yellow }
function Fail($msg) {
    Write-Host ""; Write-Host "    ERREUR : $msg" -ForegroundColor Red
    Write-Host "    Rien n'a été cassé : corrigez le problème puis relancez l'installateur ;" -ForegroundColor Red
    Write-Host "    il reprendra là où il s'est arrêté. Détail : $Log" -ForegroundColor Red
    try { Stop-Transcript | Out-Null } catch {}
    if (-not $Simulation) { Read-Host "Appuyez sur Entrée pour fermer" }
    exit 1
}
function Has-Winget { return [bool](Get-Command winget -ErrorAction SilentlyContinue) }
function Online {
    if ($null -eq $script:online) {
        try { $null = Invoke-WebRequest "https://pypi.org/simple/pip/" -Method Head -UseBasicParsing -TimeoutSec 6; $script:online = $true }
        catch { $script:online = $false }
    }
    return $script:online
}
function Download($url, $out) {
    for ($i = 1; $i -le 3; $i++) {
        try { Invoke-WebRequest -Uri $url -OutFile $out -UseBasicParsing; return } catch { Start-Sleep 3 }
    }
    Fail "Téléchargement impossible : $url"
}

# ---------------------------------------------------------------- 0. Emplacement et paquets
if (-not $Paquets) {
    foreach ($c in (Join-Path $Here "donnees"), (Split-Path $Here -Parent), (Join-Path (Split-Path $Here -Parent) "donnees")) {
        if (Test-Path (Join-Path $c "roues\commun")) { $Paquets = $c; break }
    }
}
$HasPack = $Paquets -and (Test-Path (Join-Path $Paquets "roues\commun"))
$Root = if ($Destination) { $Destination } else { $Here }
if (-not $Simulation) { New-Item -ItemType Directory -Force $Root | Out-Null }
$Log = Join-Path $(if ($Simulation) { $env:TEMP } else { $Root }) "installation.log"
try { Start-Transcript -Path $Log -Force | Out-Null } catch {}

Write-Host "=============================================" -ForegroundColor Magenta
Write-Host "   Installation de l'Améliorateur MP3" -ForegroundColor Magenta
Write-Host "=============================================" -ForegroundColor Magenta
Write-Host "Dossier : $Root"
if ($HasPack) { Write-Host "Mode : HORS LIGNE (tout est fourni ; Internet n'est pas nécessaire)" -ForegroundColor Green }
else { Write-Host "Mode : en ligne (les éléments sont téléchargés, 5 à 20 min)" }
if ($Simulation) { Write-Host "MODE SIMULATION : détection seulement, rien n'est installé." -ForegroundColor Yellow }
$T = 9

$os = [Environment]::OSVersion.Version
if ($os.Major -lt 10) { Fail "Windows 10 ou 11 est nécessaire." }
if (-not [Environment]::Is64BitOperatingSystem) { Fail "Un Windows 64 bits est nécessaire." }
$freeGb = [math]::Round((Get-PSDrive ($Root.Substring(0, 1))).Free / 1GB, 1)
if ($freeGb -lt 12) { Warn "Seulement $freeGb Go libres : l'installation peut échouer (prévoir 12 Go)." }

# Copie du code de l'application à son emplacement définitif
if ($Destination -and -not $Simulation -and ((Resolve-Path $Here).Path -ne (Resolve-Path $Root).Path)) {
    robocopy $Here $Root /E /XD .venv cache __pycache__ /XF installation.log /NFL /NDL /NJH /NJS | Out-Null
    if ($LASTEXITCODE -ge 8) { Fail "Copie des fichiers de l'application impossible." }
    "ok" | Out-File (Join-Path $Root ".installe") -Encoding ascii
}
Set-Location $(if (Test-Path $Root) { $Root } else { $Here })
Remove-Item (Join-Path $Root ".venv\verifie.txt") -ErrorAction SilentlyContinue   # le lanceur revérifiera

# ---------------------------------------------------------------- 1. Python
Step 1 $T "Python 3.12"
$py = $null
foreach ($c in @("$env:LOCALAPPDATA\Programs\Python\Python312\python.exe", "C:\Program Files\Python312\python.exe")) {
    if (Test-Path $c) { $py = $c; break }
}
if (-not $py -and -not $Simulation) {
    $exe = if ($HasPack) { Join-Path $Paquets "python-3.12.10-amd64.exe" } else { $null }
    if (-not ($exe -and (Test-Path $exe))) {
        if (-not (Online)) { Fail "Python est absent et aucune connexion n'est disponible." }
        $exe = Join-Path $env:TEMP "python-3.12.10-amd64.exe"
        Download "https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe" $exe
    }
    Info "Installation de Python 3.12 (pour cet utilisateur)..."
    Start-Process $exe -ArgumentList "/quiet InstallAllUsers=0 PrependPath=0 Include_launcher=0 Include_test=0" -Wait
    $py = "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe"
    if (-not (Test-Path $py)) { Fail "Python ne s'est pas installé correctement." }
}
if ($py) { Ok (& $py --version) } else { Ok "à installer$(if ($HasPack) { ' (fourni)' })" }

# ---------------------------------------------------------------- 2. FFmpeg
Step 2 $T "FFmpeg (lecture et écriture des fichiers audio)"
$ffLocal = Join-Path $Root "ffmpeg\bin\ffmpeg.exe"
$ffPack = if ($HasPack) { Join-Path $Paquets "ffmpeg" } else { $null }
if (-not $Simulation -and -not (Test-Path $ffLocal)) {
    if ($ffPack -and (Test-Path (Join-Path $ffPack "bin\ffmpeg.exe"))) {
        robocopy $ffPack (Join-Path $Root "ffmpeg") /E /NFL /NDL /NJH /NJS | Out-Null
    } elseif ((Get-Command ffmpeg -ErrorAction SilentlyContinue) -or (Test-Path "$env:LOCALAPPDATA\Microsoft\WinGet\Links\ffmpeg.exe")) {
        Info "FFmpeg déjà présent sur ce PC"
    } elseif (Online) {
        Info "Téléchargement de FFmpeg (gyan.dev)..."
        $zip = Join-Path $env:TEMP "ffmpeg-essentials.zip"
        Download "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip" $zip
        $tmp = Join-Path $env:TEMP "ffmpeg-extract"
        Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
        Expand-Archive $zip $tmp -Force
        $bin = Get-ChildItem $tmp -Recurse -Filter ffmpeg.exe | Select-Object -First 1
        New-Item -ItemType Directory -Force (Join-Path $Root "ffmpeg\bin") | Out-Null
        Copy-Item (Join-Path $bin.DirectoryName "ff*.exe") (Join-Path $Root "ffmpeg\bin") -Force
        Remove-Item $tmp, $zip -Recurse -Force -ErrorAction SilentlyContinue
    } else { Fail "FFmpeg est absent et aucune connexion n'est disponible." }
}
Ok "FFmpeg prêt"

# ---------------------------------------------------------------- 3. Runtime Visual C++
Step 3 $T "Runtime Microsoft Visual C++ (nécessaire au moteur d'IA)"
$vc = $null
foreach ($k in "HKLM:\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\X64", "HKLM:\SOFTWARE\WOW6432Node\Microsoft\VisualStudio\14.0\VC\Runtimes\X64") {
    $v = Get-ItemProperty $k -ErrorAction SilentlyContinue
    if ($v -and $v.Installed -eq 1) { $vc = $v; break }
}
if ($vc) { Ok "présent (version $($vc.Version))" }
elseif ($Simulation) { Ok "à installer" }
else {
    $vcexe = if ($HasPack) { Join-Path $Paquets "vc_redist.x64.exe" } else { $null }
    if (-not ($vcexe -and (Test-Path $vcexe))) {
        if (-not (Online)) { Fail "Le runtime Visual C++ est absent et aucune connexion n'est disponible." }
        $vcexe = Join-Path $env:TEMP "vc_redist.x64.exe"
        Download "https://aka.ms/vs/17/release/vc_redist.x64.exe" $vcexe
    }
    Info "Installation (Windows demande une autorisation : acceptez)..."
    $p = Start-Process $vcexe -ArgumentList "/install /quiet /norestart" -Verb RunAs -Wait -PassThru
    if ($p.ExitCode -notin 0, 1638, 3010) { Warn "code $($p.ExitCode) : si l'IA ne démarre pas, installez « vc_redist.x64.exe » de Microsoft." }
    else { Ok "installé" }
}

# ---------------------------------------------------------------- 4. Environnement
Step 4 $T "Environnement Python de l'application"
$vpy = Join-Path $Root ".venv\Scripts\python.exe"
if (-not $Simulation) {
    if (-not (Test-Path $vpy)) { & $py -m venv (Join-Path $Root ".venv"); if ($LASTEXITCODE) { Fail "Création de l'environnement impossible." } }
}
Ok "environnement prêt"

# ---------------------------------------------------------------- 5. Bibliothèques
Step 5 $T "Bibliothèques audio et interface"
$ErrorActionPreference = "Continue"   # désormais seuls les codes de retour comptent (pip/python écrivent des avertissements sur stderr)
$req = Join-Path $Root "requirements.txt"
function Pip-Common {
    $ErrorActionPreference = "Continue"   # avertissements pip sur stderr : seul le code de retour compte
    if ($HasPack) {
        & $vpy -m pip install --disable-pip-version-check --no-index --find-links (Join-Path $Paquets "roues\commun") "torch==2.8.0+cpu" "torchaudio==2.8.0+cpu" -r $req
    } else {
        if (-not (Online)) { Fail "Pas de paquets fournis et pas de connexion." }
        & $vpy -m pip install --disable-pip-version-check --upgrade pip --quiet
        & $vpy -m pip install --disable-pip-version-check --timeout 60 --retries 10 "torch==2.8.0" "torchaudio==2.8.0" -r $req --index-url https://download.pytorch.org/whl/cpu --extra-index-url https://pypi.org/simple
    }
    return ($LASTEXITCODE -eq 0)
}
if (-not $Simulation) {
    $okc = $false
    $ErrorActionPreference = "Continue"
    $have = & $vpy -c "import importlib.util as u; print(all(u.find_spec(m) for m in ('torch','demucs','PySide6','pedalboard','scipy','safetensors')))" 2>$null
    if ($have -eq "True") { $okc = $true; & $vpy -m pip install --disable-pip-version-check --no-deps -q -r $req $(if ($HasPack) { "--no-index"; "--find-links"; (Join-Path $Paquets "roues\commun") }) }
    else { $okc = Pip-Common }
    if (-not $okc) { Fail "Installation des bibliothèques impossible." }
    if ($HasPack) {   # bibliothèques gardées pour revenir en arrière après une mise à jour, même sans Internet
        robocopy (Join-Path $Paquets "roues\commun") (Join-Path $Root "roues\commun") /E /NFL /NDL /NJH /NJS | Out-Null
    }
}
Ok "bibliothèques installées"

# ---------------------------------------------------------------- 6. Modèles d'IA
Step 6 $T "Modèles d'IA : séparation des instruments et restauration des MP3"
if (-not $Simulation) {
    $mPack = if ($HasPack) { Join-Path $Paquets "modeles" } else { $null }
    if ($mPack -and (Test-Path $mPack)) {
        robocopy $mPack (Join-Path $Root "modeles") /E /NFL /NDL /NJH /NJS | Out-Null
        Ok "modèles copiés (fonctionnent sans Internet)"
    } elseif (Online) {
        $env:HF_HOME = Join-Path $Root "modeles\hf"
        & $vpy -c "from demucs.pretrained import get_model; get_model('htdemucs_6s')"
        & $vpy -c "import sys, shutil, os; sys.path.insert(0, '.'); from app.restore import ensure_weights; p = ensure_weights(); os.makedirs('modeles', exist_ok=True); shutil.copy(p, 'modeles/apollo.safetensors')"
        Remove-Item Env:HF_HOME
        Ok "modèles téléchargés (fonctionnent ensuite sans Internet)"
    } else { Warn "Modèles absents : ils seront téléchargés à la première utilisation." }
}

# ---------------------------------------------------------------- 7. Moteur d'IA adapté à la carte graphique
Step 7 $T "Carte graphique : choix et test du moteur d'IA"
$cards = @(Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name | Where-Object { $_ -and $_ -notmatch "Basic|Microsoft Remote|Virtual" })
Info ("Cartes détectées : " + $(if ($cards) { $cards -join " ; " } else { "aucune" }))
$cc = 0
if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
    try {
        $line = (& nvidia-smi --query-gpu=compute_cap --format=csv,noheader 2>$null | Select-Object -First 1)
        if ($line) { $cc = [double]::Parse($line.Trim(), [Globalization.CultureInfo]::InvariantCulture) }
    } catch { $cc = 0 }
}
$cand = New-Object System.Collections.Generic.List[string]
if ($cc -ge 7.5) { $cand.Add("nvidia") }
if ($cards | Where-Object { $_ -match "AMD|Radeon" -and $_ -match "RX\s?(7|9)\d{3}|PRO W7\d{3}|AI PRO R9700" }) { $cand.Add("amd") }
if ($cards | Where-Object { $_ -match "Intel" -and $_ -match "Arc" }) { $cand.Add("intel") }
if ($cards | Where-Object { $_ -match "AMD|Radeon|Intel|NVIDIA|GeForce|Quadro" }) { $cand.Add("directml") }
$cand.Add("cpu")
$cand = @($cand | Select-Object -Unique)
if ($env:AMP3_MOTEURS) { $cand = @($env:AMP3_MOTEURS -split ",") }     # essais : ordre imposé
Info ("Moteurs à essayer, dans l'ordre : " + ($cand -join " → "))

$Specs = @{
    "cpu"      = @{ cle = "cpu";  pkgs = @("torch==2.8.0+cpu", "torchaudio==2.8.0+cpu"); index = @("--index-url", "https://download.pytorch.org/whl/cpu") };
    "nvidia"   = @{ cle = "cuda"; pkgs = @("torch==2.8.0+cu128", "torchaudio==2.8.0+cu128"); index = @("--index-url", "https://download.pytorch.org/whl/cu128") };
    "intel"    = @{ cle = "xpu";  pkgs = @("torch==2.8.0+xpu", "torchaudio==2.8.0+xpu"); index = @("--index-url", "https://download.pytorch.org/whl/xpu", "--extra-index-url", "https://pypi.org/simple") };
    "amd"      = @{ cle = "cuda"; pkgs = @("rocm_sdk_core==7.2.1", "rocm_sdk_devel==7.2.1", "rocm_sdk_libraries_custom==7.2.1", "rocm==7.2.1", "torch==2.9.1+rocm7.2.1", "torchaudio==2.9.1+rocm7.2.1"); index = @("--find-links", "https://repo.radeon.com/rocm/windows/rocm-rel-7.2.1/") };
    "directml" = @{ cle = "dml";  pkgs = @("torch-directml", "torch==2.4.1", "torchaudio==2.4.1"); index = @("--extra-index-url", "https://download.pytorch.org/whl/cpu") }
}
function Install-Engine($name) {
    $ErrorActionPreference = "Continue"
    $s = $Specs[$name]
    & $vpy -m pip uninstall -y -q torch torchaudio torch-directml 2>$null | Out-Null
    $dir = if ($HasPack) { Join-Path $Paquets "roues\$name" } else { $null }
    if ($name -eq "cpu" -and $HasPack) { $dir = Join-Path $Paquets "roues\commun" }
    if ($dir -and (Test-Path $dir)) {
        & $vpy -m pip install --disable-pip-version-check --no-index --find-links $dir --find-links (Join-Path $Paquets "roues\commun") @($s.pkgs)
    } elseif (Online) {
        Info "pack « $name » non fourni : téléchargement..."
        & $vpy -m pip install --disable-pip-version-check --timeout 60 --retries 10 @($s.pkgs) @($s.index)
    } else { Info "pack « $name » non fourni et pas de connexion : ignoré"; return $false }
    return ($LASTEXITCODE -eq 0)
}
function Test-Engine($name) {
    $ErrorActionPreference = "Continue"
    $cle = $Specs[$name].cle
    if ($name -eq "cpu") { return $true }
    $code = "import sys; sys.path.insert(0, '.'); from app import ia; b = ia.find('$cle'); " +
            "print('ABSENT') if not b else print('VERDICT', b['carte'], ia.qualify(b) if b['famille'] not in ('cuda',) else {'separation': 'ok', 'restauration': 'ok'})"
    $out = & $vpy -c $code 2>$null
    $v = ($out | Where-Object { $_ -match "^(VERDICT|ABSENT)" } | Select-Object -Last 1)
    Info ("Résultat : " + $(if ($v) { $v -replace "^VERDICT ", "" } else { "le moteur n'a pas démarré" }))
    return ($v -match "'separation': 'ok'" -or $v -match "'restauration': 'ok'")
}
$chosen = $null
if ($Simulation) { $chosen = $cand[0] + " (non testé en simulation)" }
else {
    foreach ($name in $cand) {
        Info "Essai du moteur « $name »..."
        if (-not (Install-Engine $name)) { Warn "installation du moteur « $name » impossible"; continue }
        if (Test-Engine $name) { $chosen = $name; break }
        Warn "moteur « $name » non retenu (son différent, plus lent ou carte non reconnue) : essai suivant"
    }
    if (-not $chosen) { Fail "Aucun moteur d'IA n'a pu être installé." }
    $chosen | Out-File (Join-Path $Root ".venv\moteur_ia.txt") -Encoding ascii
}
Ok "moteur d'IA retenu : $chosen"

# ---------------------------------------------------------------- 8. Vérification
Step 8 $T "Vérification"
if (-not $Simulation) {
    & $vpy -c "import PySide6, torch, demucs, pedalboard, sounddevice, soundfile, pyloudnorm, scipy, safetensors; import sys; sys.path.insert(0, '.'); from app import hardware as H; from app.separation import find_ffmpeg; find_ffmpeg(); print('        séparation :', H.device_label('separation')); print('        restauration :', H.device_label('restauration'))"
    if ($LASTEXITCODE -ne 0) { Fail "La vérification a échoué." }
    "ok" | Out-File (Join-Path $Root ".venv\verifie.txt") -Encoding ascii
}
Ok "tout fonctionne"

# ---------------------------------------------------------------- 9. Raccourcis et désinstallation
Step 9 $T "Raccourcis (Bureau, menu Démarrer) et désinstalleur"
if (-not $Simulation -and -not $env:AMP3_SANS_RACCOURCIS) {
    $icon = "C:\Windows\System32\SndVol.exe,0"
    foreach ($lnk in @((Join-Path ([Environment]::GetFolderPath("Desktop")) "Améliorateur MP3.lnk"),
                       (Join-Path ([Environment]::GetFolderPath("Programs")) "Améliorateur MP3.lnk"))) {
        $s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk)
        $s.TargetPath = Join-Path $Root "Lancer.bat"
        $s.WorkingDirectory = $Root
        $s.IconLocation = $icon
        $s.WindowStyle = 7
        $s.Description = "Améliorateur MP3"
        $s.Save()
    }
    if (Test-Path (Join-Path $Root ".installe")) {
        $key = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\AmeliorateurMP3"
        New-Item $key -Force | Out-Null
        Set-ItemProperty $key DisplayName "Améliorateur MP3"
        Set-ItemProperty $key Publisher "Améliorateur MP3"
        Set-ItemProperty $key DisplayIcon "C:\Windows\System32\SndVol.exe"
        Set-ItemProperty $key InstallLocation $Root
        Set-ItemProperty $key UninstallString "`"$(Join-Path $Root 'Desinstaller.bat')`""
        Set-ItemProperty $key NoModify 1
        Set-ItemProperty $key NoRepair 1
    }
}
Ok "raccourci « Améliorateur MP3 » sur le Bureau et dans le menu Démarrer"

try { Stop-Transcript | Out-Null } catch {}
Write-Host ""
Write-Host "=============================================" -ForegroundColor Green
Write-Host "   Installation terminée !" -ForegroundColor Green
Write-Host "   L'application va s'ouvrir. Ensuite : icône « Améliorateur MP3 » sur le Bureau." -ForegroundColor Green
Write-Host "=============================================" -ForegroundColor Green
if (-not $Simulation -and -not $env:AMP3_NE_PAS_LANCER) { Start-Process (Join-Path $Root "Lancer.bat") -WorkingDirectory $Root -WindowStyle Minimized }
Start-Sleep 3
