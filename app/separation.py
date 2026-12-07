"""Décodage audio (FFmpeg) et séparation des instruments (Demucs), avec cache disque."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

SR = 44100
MODEL_NAME = "htdemucs_6s"
ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / "cache"
CACHE_KEEP = 5

# Noms affichés, dans l'ordre d'affichage voulu
STEM_LABELS = {
    "vocals": "Voix",
    "drums": "Batterie",
    "bass": "Basse",
    "guitar": "Guitare",
    "piano": "Piano",
    "other": "Autres",
}

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")


def find_ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    local = ROOT / "ffmpeg" / "bin" / "ffmpeg.exe"          # copie privée posée par l'installateur (sans winget)
    if local.exists():
        return str(local)
    link = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links" / "ffmpeg.exe"
    if link.exists():
        return str(link)
    pkgs = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
    for cand in pkgs.glob("Gyan.FFmpeg*/**/bin/ffmpeg.exe"):
        return str(cand)
    raise RuntimeError("FFmpeg introuvable. Installez-le avec : winget install Gyan.FFmpeg")


def native_rate(path) -> int:
    """Fréquence d'échantillonnage d'origine du fichier (0 si inconnue)."""
    import json
    probe = str(Path(find_ffmpeg()).with_name("ffprobe.exe"))
    try:
        out = subprocess.run([probe, "-v", "error", "-select_streams", "a:0", "-show_entries",
                              "stream=sample_rate", "-print_format", "json", str(path)],
                             capture_output=True, text=True, creationflags=_NO_WINDOW).stdout
        return int(json.loads(out)["streams"][0]["sample_rate"])
    except Exception:
        return 0


LOSSY_CODECS = {"mp3", "mp2", "aac", "vorbis", "opus", "wmav1", "wmav2", "ac3", "eac3", "amr_nb", "amr_wb",
                "speex", "gsm", "adpcm_ima_wav", "atrac3"}


def codec_name(path) -> str:
    probe = str(Path(find_ffmpeg()).with_name("ffprobe.exe"))
    try:
        out = subprocess.run([probe, "-v", "error", "-select_streams", "a:0", "-show_entries",
                              "stream=codec_name", "-print_format", "json", str(path)],
                             capture_output=True, text=True, creationflags=_NO_WINDOW).stdout
        return json.loads(out)["streams"][0]["codec_name"]
    except Exception:
        return ""


def is_lossy(path) -> bool:
    """Vrai si le fichier est compressé avec perte (MP3, AAC, OGG…) : seul cas où la restauration IA aide."""
    c = codec_name(path)
    if c:
        return c in LOSSY_CODECS
    return Path(path).suffix.lower() in {".mp3", ".aac", ".ogg", ".opus", ".wma", ".m4a"}


def restore_enabled() -> bool:
    from .hardware import get
    return bool(get("restauration_ia", False))


def decode(path: str | Path, sr: int = SR) -> np.ndarray:
    """Retourne l'audio en float32, forme (2, n), à la fréquence demandée (44,1 kHz par défaut)."""
    # Conversion de fréquence faite par SoX lui-même (qualité studio), pas par le convertisseur par défaut
    cmd = [find_ffmpeg(), "-v", "error", "-i", str(path), "-af", f"aresample={sr}:resampler=soxr:precision=28",
           "-f", "f32le", "-ac", "2", "-ar", str(sr), "-"]
    res = subprocess.run(cmd, capture_output=True, creationflags=_NO_WINDOW)
    if res.returncode != 0:
        raise RuntimeError("Lecture du fichier impossible :\n" + res.stderr.decode(errors="replace"))
    audio = np.frombuffer(res.stdout, dtype=np.float32).reshape(-1, 2).T
    return np.ascontiguousarray(audio)


def _file_key(path: Path, quality: str = "standard") -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    h.update(MODEL_NAME.encode())
    if quality != "standard":
        h.update(quality.encode())          # une séparation « maximale » est mise en cache à part
    return h.hexdigest()[:20]


def memory_needed_gb(n_samples: int) -> float:
    """Mémoire nécessaire pour séparer un morceau : original + 6 pistes + travail du modèle."""
    return n_samples * 2 * 4 * (1 + 6 + 4) / 1e9 + 0.8


def check_memory(n_samples: int):
    """Refuse proprement un morceau trop long pour la mémoire disponible (au lieu de planter)."""
    from .hardware import available_ram_gb
    need = memory_needed_gb(n_samples)
    free = available_ram_gb()
    if free and need > free * 0.8:
        minutes = n_samples / SR / 60
        raise RuntimeError(
            f"Ce morceau dure {minutes:.0f} minutes : sa séparation demande environ {need:.1f} Go de mémoire, "
            f"et seulement {free:.1f} Go sont libres.\n\n"
            "Solutions : fermez d'autres applications, ou coupez le morceau en parties plus courtes "
            "(onglet Studio : « Retirer la plage », puis Exporter).")


def _load_cache(folder: Path):
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    stems = {}
    for name in meta["stems"]:
        data, _ = sf.read(folder / f"{name}.flac", dtype="float32", always_2d=True)
        stems[name] = np.ascontiguousarray(data.T) * meta["scale"]
    return stems


def _save_cache(folder: Path, stems: dict[str, np.ndarray]):
    folder.mkdir(parents=True, exist_ok=True)
    peak = max(float(np.max(np.abs(s))) for s in stems.values())
    scale = max(peak, 1.0) * 1.001
    for name, s in stems.items():
        sf.write(folder / f"{name}.flac", (s / scale).T, SR, subtype="PCM_24")
    (folder / "meta.json").write_text(json.dumps({"stems": list(stems), "scale": scale}), encoding="utf-8")
    # Ne garder que les derniers morceaux
    olds = sorted((p for p in CACHE_DIR.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in olds[CACHE_KEEP:]:
        shutil.rmtree(old, ignore_errors=True)


def device_name() -> str:
    from .hardware import device_label
    return device_label()


def restored_audio(path: Path, original: np.ndarray, status=lambda msg: None) -> np.ndarray:
    """Version restaurée par Apollo (mise en cache : calculée une seule fois par fichier)."""
    folder = CACHE_DIR / ("apollo-" + _file_key(path, "apollo"))
    f = folder / "restored.flac"
    if f.exists():
        status("Restauration IA trouvée dans le cache.")
        os.utime(folder)
        data, _ = sf.read(f, dtype="float32", always_2d=True)
        meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
        return np.ascontiguousarray(data.T) * meta["scale"]
    from .restore import restore
    y = restore(original, status)[:, : original.shape[1]]
    folder.mkdir(parents=True, exist_ok=True)
    scale = max(float(np.max(np.abs(y))), 1.0) * 1.001
    sf.write(f, (y / scale).T, SR, subtype="PCM_24")
    (folder / "meta.json").write_text(json.dumps({"scale": scale}), encoding="utf-8")
    return y


def separate(path: str | Path, status=lambda msg: None, restore: bool | None = None):
    """Retourne (original (2,n), {instrument: (2,n)}) en float32.

    Si la restauration IA est active et que la source est compressée avec perte, les instruments sont
    extraits de la version restaurée ; « original » reste le fichier d'origine pour la comparaison A/B.
    """
    path = Path(path)
    status("Décodage du fichier…")
    original = decode(path)
    if restore is None:
        restore = restore_enabled()
    source = original
    tag = ""
    if restore and is_lossy(path):
        try:
            source = restored_audio(path, original, status)
            tag = "+apollo"
        except Exception as exc:
            # Pas de connexion pour le 1er téléchargement, mémoire… : on continue sans restauration
            import traceback
            traceback.print_exc()
            status(f"Restauration IA impossible ({str(exc).splitlines()[0][:80]}) : morceau ouvert sans elle.")
            source = original

    from .hardware import ai_device, configure_torch, separation_quality
    quality = separation_quality()
    folder = CACHE_DIR / _file_key(path, quality + tag)
    if (folder / "meta.json").exists():
        status("Instruments trouvés dans le cache.")
        os.utime(folder)
        stems = _load_cache(folder)
        return original, _ordered(stems, source)

    check_memory(original.shape[1])
    original_in = original
    original = source
    # Le modèle est chargé avec les protections de PyTorch actives (fichiers « safetensors »).
    import torch
    from demucs.apply import apply_model
    from demucs.pretrained import get_model

    from . import ia
    configure_torch()
    ia.prepare_demucs()
    device = ai_device("separation")
    tdev = ia.torch_device(device)
    status(f"Chargement du modèle IA ({MODEL_NAME})…")
    model = get_model(MODEL_NAME)
    model.to(tdev).eval()

    minutes = original.shape[1] / SR / 60
    hint = "" if device in ("cuda", "xpu") else f" (compter ~{max(1, round(minutes * 1.5))} min)"
    status(f"Séparation des instruments sur {device_name()}…{hint}")
    wav = torch.from_numpy(original)
    ref = wav.mean(0)
    mean, std = ref.mean(), ref.std() + 1e-8
    wav = (wav - mean) / std
    # Qualité maximale : 2 passages décalés moyennés + plus de recouvrement (moins d'artefacts).
    # Standard sur processeur : moins de recouvrement, ~20 % plus rapide, qualité quasi identique.
    if quality == "max":
        shifts, overlap = 2, 0.5
        status(f"Séparation des instruments en qualité maximale sur {device_name()}…{hint}")
    else:
        shifts, overlap = 1, (0.25 if ia.is_gpu(device) else 0.1)
    with torch.no_grad():
        try:
            out = apply_model(model, wav[None], device=tdev, shifts=shifts, split=True, overlap=overlap,
                              progress=False)[0]
        except Exception:
            if device == "cpu":
                raise
            # Mémoire graphique insuffisante ou erreur de la carte : on termine sur le processeur (même réglages)
            import traceback
            traceback.print_exc()
            _free_gpu(device)
            status("La carte graphique n'a pas pu terminer : séparation sur le processeur…")
            device = "cpu"
            model.to("cpu")
            out = apply_model(model, wav[None], device="cpu", shifts=shifts, split=True, overlap=overlap,
                              progress=False)[0]
    out = (out * std + mean).cpu().numpy().astype(np.float32)
    stems = {name: np.ascontiguousarray(out[i]) for i, name in enumerate(model.sources)}

    del model
    _free_gpu(device)

    status("Mise en cache…")
    CACHE_DIR.mkdir(exist_ok=True)
    _save_cache(folder, stems)
    return original_in, _ordered(stems, source)


def _free_gpu(cle):
    from .restore import _free
    _free(cle)


def _ordered(stems: dict[str, np.ndarray], original: np.ndarray) -> dict[str, np.ndarray]:
    order = [k for k in STEM_LABELS if k in stems] + [k for k in stems if k not in STEM_LABELS]
    n = min(min(s.shape[1] for s in stems.values()), original.shape[1])
    out = {k: np.ascontiguousarray(stems[k][:, :n]) for k in order}
    # Ce que l'IA n'a attribué à aucun instrument est ajouté à « Autres » :
    # la somme des pistes redonne alors exactement l'original (rien ne se perd).
    residual = original[:, :n] - sum(out.values())
    out["other" if "other" in out else order[-1]] += residual
    return out
