# Rassemble tout ce qu'il faut pour installer l'application SANS Internet (fait une fois sur le PC qui partage).
# Résultat : <Destination>\donnees\  (Python, Visual C++, FFmpeg, bibliothèques, moteurs d'IA par constructeur, modèles)
# Reprend là où il s'est arrêté : un fichier déjà présent n'est pas retéléchargé.
param([string]$Destination = "$env:USERPROFILE\AmeliorateurMP3_construction",
      [string[]]$Packs = @("cpu", "nvidia", "intel", "amd", "directml"))
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$Src = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Py = Join-Path $Src ".venv\Scripts\python.exe"
$D = Join-Path $Destination "donnees"
$R = Join-Path $D "roues"
New-Item -ItemType Directory -Force $D, $R | Out-Null

function Get-File($url, $out) {
    if (Test-Path $out) { return }
    Write-Host "  téléchargement : $url"
    & curl.exe -L --fail --retry 10 --retry-delay 5 -C - -o "$out.part" $url
    if ($LASTEXITCODE) { throw "échec du téléchargement : $url" }
    Move-Item "$out.part" $out -Force
}
function Pip-Download($dir, [string[]]$pipArgs) {
    New-Item -ItemType Directory -Force $dir | Out-Null
    & $Py -m pip download --disable-pip-version-check --only-binary=:all: --python-version 3.12 --platform win_amd64 -d $dir @pipArgs
    if ($LASTEXITCODE) { throw "pip download a échoué ($dir)" }
}

Write-Host "1. Python, Visual C++, FFmpeg"
Get-File "https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe" (Join-Path $D "python-3.12.10-amd64.exe")
Get-File "https://aka.ms/vs/17/release/vc_redist.x64.exe" (Join-Path $D "vc_redist.x64.exe")
$ffzip = Join-Path $Destination "ffmpeg-release-essentials.zip"
Get-File "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip" $ffzip
if (-not (Test-Path (Join-Path $D "ffmpeg\bin\ffmpeg.exe"))) {
    $tmp = Join-Path $Destination "ffx"; Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
    Expand-Archive $ffzip $tmp -Force
    $bin = (Get-ChildItem $tmp -Recurse -Filter ffmpeg.exe | Select-Object -First 1).DirectoryName
    New-Item -ItemType Directory -Force (Join-Path $D "ffmpeg\bin") | Out-Null
    Copy-Item (Join-Path $bin "ffmpeg.exe"), (Join-Path $bin "ffprobe.exe") (Join-Path $D "ffmpeg\bin")
    $lic = Get-ChildItem $tmp -Recurse -Include LICENSE*, README* | Select-Object -First 2
    $lic | ForEach-Object { Copy-Item $_.FullName (Join-Path $D "ffmpeg") }
    Remove-Item $tmp -Recurse -Force
}

Write-Host "2. Bibliothèques communes + moteur processeur (PyTorch 2.8 CPU, Intel et AMD)"
Pip-Download (Join-Path $R "commun") @("-r", (Join-Path $Src "requirements.txt"), "torch==2.8.0+cpu", "torchaudio==2.8.0+cpu",
    "--index-url", "https://download.pytorch.org/whl/cpu", "--extra-index-url", "https://pypi.org/simple")

if ($Packs -contains "nvidia") {
    Write-Host "3. Pack NVIDIA (PyTorch 2.8 CUDA 12.8)"
    $nv = Join-Path $R "nvidia"; New-Item -ItemType Directory -Force $nv | Out-Null
    $local = Get-ChildItem "$env:LOCALAPPDATA\AmeliorateurMP3-telechargements" -Filter "torch-2.8.0+cu128-cp312-cp312-win_amd64.whl" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($local -and -not (Test-Path (Join-Path $nv $local.Name))) { Copy-Item $local.FullName $nv }
    Pip-Download $nv @("torch==2.8.0+cu128", "torchaudio==2.8.0+cu128", "--no-deps", "--index-url", "https://download.pytorch.org/whl/cu128")
}
if ($Packs -contains "intel") {
    Write-Host "4. Pack Intel Arc / Core Ultra (PyTorch 2.8 XPU)"
    Pip-Download (Join-Path $R "intel") @("torch==2.8.0+xpu", "torchaudio==2.8.0+xpu", "--index-url", "https://download.pytorch.org/whl/xpu",
        "--extra-index-url", "https://pypi.org/simple")
}
if ($Packs -contains "amd") {
    Write-Host "5. Pack AMD Radeon RX 7000 / 9000 (PyTorch 2.9.1 ROCm 7.2.1)"
    $amd = Join-Path $R "amd"; New-Item -ItemType Directory -Force $amd | Out-Null
    $base = "https://repo.radeon.com/rocm/windows/rocm-rel-7.2.1/"
    foreach ($f in "rocm_sdk_core-7.2.1-py3-none-win_amd64.whl", "rocm_sdk_devel-7.2.1-py3-none-win_amd64.whl",
                   "rocm_sdk_libraries_custom-7.2.1-py3-none-win_amd64.whl", "torch-2.9.1+rocm7.2.1-cp312-cp312-win_amd64.whl",
                   "torchaudio-2.9.1+rocm7.2.1-cp312-cp312-win_amd64.whl") {
        Get-File ($base + ($f -replace "\+", "%2B")) (Join-Path $amd $f)
    }
    # le méta-paquet « rocm » n'est publié qu'en sources : on le transforme une fois en roue installable hors ligne
    if (-not (Get-ChildItem $amd -Filter "rocm-7.2.1-*.whl" -ErrorAction SilentlyContinue)) {
        $tgz = Join-Path $Destination "rocm-7.2.1.tar.gz"
        Get-File ($base + "rocm-7.2.1.tar.gz") $tgz
        & $Py -m pip wheel --no-deps -w $amd $tgz
        if ($LASTEXITCODE) { throw "construction de la roue rocm impossible" }
    }
}
if ($Packs -contains "directml") {
    Write-Host "6. Pack DirectML (toute carte DirectX 12 : AMD, Intel, NVIDIA anciennes)"
    Pip-Download (Join-Path $R "directml") @("torch-directml", "torchaudio==2.4.1", "--extra-index-url", "https://download.pytorch.org/whl/cpu")
}

Write-Host "7. Modèles d'IA (séparation Demucs, restauration Apollo)"
$mod = Join-Path $D "modeles"; New-Item -ItemType Directory -Force (Join-Path $mod "hf") | Out-Null
$env:HF_HOME = Join-Path $mod "hf"
$env:HF_HUB_DISABLE_SYMLINKS = "1"
& $Py -c "import sys; sys.path.insert(0, r'$Src'); from demucs.pretrained import get_model; get_model('htdemucs_6s'); print('  demucs : ok')"
if ($LASTEXITCODE) { throw "modèle Demucs" }
Remove-Item Env:HF_HOME
$ap = & $Py -c "import sys; sys.path.insert(0, r'$Src'); from app.restore import ensure_weights; print(ensure_weights())"
Copy-Item $ap.Trim() (Join-Path $mod "apollo.safetensors") -Force

$tot = (Get-ChildItem $D -Recurse -File | Measure-Object Length -Sum).Sum / 1GB
Write-Host ("Paquets prêts dans $D : {0:N2} Go" -f $tot) -ForegroundColor Green
Get-ChildItem $R -Directory | ForEach-Object { "{0,-10} {1,8:N2} Go" -f $_.Name, ((Get-ChildItem $_.FullName -File | Measure-Object Length -Sum).Sum / 1GB) }
