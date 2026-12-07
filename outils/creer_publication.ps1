# Fabrique les fichiers à publier (GitHub Releases : 2 Go au plus par fichier) dans « AmeliorateurMP3_Publication » :
#   Installer_AmeliorateurMP3.exe            édition en ligne (télécharge le moteur adapté à la carte)
#   AmeliorateurMP3_HorsLigne.zip            édition hors ligne de base : DirectML (toute carte DirectX 12) + processeur
#   AmeliorateurMP3_Pack_NVIDIA.zip.001/002  packs facultatifs par marque de carte graphique, réassemblés
#   AmeliorateurMP3_Pack_AMD.zip.001/002     automatiquement par Installer.exe (à côté de lui, dans le dossier
#   AmeliorateurMP3_Pack_Intel.zip           parent ou dans Téléchargements)
#   SHA256SUMS.txt                           empreintes pour vérifier les téléchargements
param([string]$HorsLigne = (Join-Path ([Environment]::GetFolderPath("Desktop")) "AmeliorateurMP3_HorsLigne"),
      [string]$Sortie = (Join-Path ([Environment]::GetFolderPath("Desktop")) "AmeliorateurMP3_Publication"),
      [long]$Taille = 1900000000,
      [switch]$CodeSeulement)   # ne refait pas les packs de carte graphique (inchangés quand seul le code change)
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.IO.Compression, System.IO.Compression.FileSystem
$Src = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Packs = [ordered]@{ "NVIDIA" = "nvidia"; "AMD" = "amd"; "Intel" = "intel" }
New-Item -ItemType Directory -Force $Sortie | Out-Null

function New-Zip($zipPath, $files, $niveau) {
    # $files : liste de @(cheminComplet, nomDansLeZip)
    if (Test-Path $zipPath) { Remove-Item $zipPath -Force }
    $fs = [IO.File]::Open($zipPath, "CreateNew")
    $za = New-Object IO.Compression.ZipArchive($fs, [IO.Compression.ZipArchiveMode]::Create)
    try {
        foreach ($f in $files) {
            [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile($za, $f[0], $f[1], $niveau)
        }
    } finally { $za.Dispose(); $fs.Dispose() }
}

function Split-File($path) {
    # Découpe en parties .001, .002… si le fichier dépasse la limite ; sinon le laisse tel quel.
    $len = (Get-Item $path).Length
    if ($len -le $Taille) { return }
    $buf = New-Object byte[] (16MB)
    $in = [IO.File]::OpenRead($path); $n = 0
    try {
        while ($in.Position -lt $len) {
            $n++; $out = [IO.File]::Create("$path.{0:000}" -f $n); $written = 0L
            try {
                while ($written -lt $Taille) {
                    $r = $in.Read($buf, 0, [int][Math]::Min($buf.Length, $Taille - $written))
                    if ($r -le 0) { break }
                    $out.Write($buf, 0, $r); $written += $r
                }
            } finally { $out.Dispose() }
        }
    } finally { $in.Dispose() }
    Remove-Item $path -Force
}

Write-Host "1/4 Installateur en ligne..."
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Src "outils\creer_installateur.ps1")
if ($LASTEXITCODE) { throw "fabrication de l'installateur en ligne impossible" }
Copy-Item (Join-Path ([Environment]::GetFolderPath("Desktop")) "Installer_AmeliorateurMP3.exe") $Sortie -Force

Write-Host "2/4 Édition hors ligne de base (sans les packs NVIDIA, AMD, Intel)..."
$exclus = @($Packs.Values | ForEach-Object { Join-Path $HorsLigne "donnees\roues\$_\" })
$base = Join-Path $HorsLigne ""
$files = @(Get-ChildItem $HorsLigne -Recurse -File | Where-Object {
        $p = $_.FullName; -not ($exclus | Where-Object { $p.StartsWith($_, [StringComparison]::OrdinalIgnoreCase) }) } |
    ForEach-Object { , @($_.FullName, ("AmeliorateurMP3_HorsLigne/" + $_.FullName.Substring($base.Length).Replace("\", "/"))) })
New-Zip (Join-Path $Sortie "AmeliorateurMP3_HorsLigne.zip") $files ([IO.Compression.CompressionLevel]::Optimal)
if ((Get-Item (Join-Path $Sortie "AmeliorateurMP3_HorsLigne.zip")).Length -gt $Taille) { throw "base trop grosse pour GitHub" }

Write-Host "3/4 Packs de carte graphique..."
foreach ($k in $(if ($CodeSeulement) { @() } else { $Packs.Keys })) {
    $dir = Join-Path $HorsLigne "donnees\roues\$($Packs[$k])"
    Get-ChildItem $Sortie -Filter "AmeliorateurMP3_Pack_$k.zip*" | Remove-Item -Force
    $files = @(Get-ChildItem $dir -Recurse -File | Where-Object { $_.Name -ne "pack_complet.txt" } |
        ForEach-Object { , @($_.FullName, ("roues/$($Packs[$k])/" + $_.FullName.Substring($dir.Length + 1).Replace("\", "/"))) })
    $zip = Join-Path $Sortie "AmeliorateurMP3_Pack_$k.zip"
    New-Zip $zip $files ([IO.Compression.CompressionLevel]::NoCompression)   # roues déjà compressées
    Split-File $zip
    Write-Host ("    {0} : {1}" -f $k, ((Get-ChildItem $Sortie -Filter "AmeliorateurMP3_Pack_$k.zip*" | ForEach-Object Name) -join ", "))
}

Write-Host "4/4 Empreintes SHA-256..."
$sums = Get-ChildItem $Sortie -File | Where-Object Name -ne "SHA256SUMS.txt" | Sort-Object Name |
    ForEach-Object { "{0}  {1}" -f (Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLower(), $_.Name }
[IO.File]::WriteAllLines((Join-Path $Sortie "SHA256SUMS.txt"), $sums)
Get-ChildItem $Sortie -File | ForEach-Object { "{0,-42} {1,8:N0} Mo" -f $_.Name, ($_.Length / 1MB) }
Write-Host "Fichiers à publier prêts : $Sortie" -ForegroundColor Green
