"""Formats d'export audio (via FFmpeg) : standards, sans perte et atypiques."""
from __future__ import annotations

import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import soundfile as sf

from .engine import SR
from .separation import _NO_WINDOW, find_ffmpeg


@dataclass
class Format:
    key: str
    group: str
    label: str
    ext: str
    args: list
    kbps: float                     # débit approximatif (pour estimer la taille)
    desc: str
    tags: bool = True               # copie titre/artiste/album…
    cover: bool = False             # copie la pochette
    pre: list = field(default_factory=list)   # options d'entrée (ex. rééchantillonnage)
    tp: float | None = None         # plafond de crête réelle (dBTP) ; None = selon la famille du format


_S16 = 44.1 * 16 * 2
FORMATS: list[Format] = [
    # ---------------------------------------------------------------- standards
    Format("mp3_320", "Standards", "MP3 · 320 kbps", ".mp3",
           ["-c:a", "libmp3lame", "-b:a", "320k", "-id3v2_version", "3"], 320,
           "Le format universel, qualité maximale. Lu partout.", cover=True),
    Format("mp3_v0", "Standards", "MP3 · VBR haute qualité (V0)", ".mp3",
           ["-c:a", "libmp3lame", "-q:a", "0", "-id3v2_version", "3"], 245,
           "Qualité proche du 320 kbps, fichier un peu plus léger.", cover=True),
    Format("mp3_192", "Standards", "MP3 · 192 kbps", ".mp3",
           ["-c:a", "libmp3lame", "-b:a", "192k", "-id3v2_version", "3"], 192,
           "Bon compromis taille / qualité.", cover=True),
    Format("aac", "Standards", "AAC / M4A · 256 kbps", ".m4a",
           ["-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart"], 256,
           "Format d'Apple Music et iTunes, très bonne qualité à débit égal."),
    Format("ogg", "Standards", "OGG Vorbis · qualité 8", ".ogg",
           ["-c:a", "libvorbis", "-q:a", "8"], 256,
           "Format libre, utilisé dans les jeux vidéo et Spotify (anciennement)."),
    Format("opus", "Standards", "Opus · 192 kbps", ".opus",
           ["-c:a", "libopus", "-b:a", "192k", "-ar", "48000"], 192,
           "Le codec le plus efficace actuel (Discord, WhatsApp, YouTube)."),
    Format("wma", "Standards", "WMA · 192 kbps", ".wma",
           ["-c:a", "wmav2", "-b:a", "192k"], 192,
           "Windows Media Audio, pour d'anciens lecteurs Windows."),
    # ---------------------------------------------------------------- sans perte
    Format("wav16", "Sans perte", "WAV · 16 bits (qualité CD)", ".wav",
           ["-c:a", "pcm_s16le"], _S16, "Non compressé, compatible avec tous les logiciels.", tags=False),
    Format("wav24", "Sans perte", "WAV · 24 bits (studio)", ".wav",
           ["-c:a", "pcm_s24le"], _S16 * 1.5, "Non compressé, précision studio.", tags=False),
    Format("wav32", "Sans perte", "WAV · 32 bits flottant", ".wav",
           ["-c:a", "pcm_f32le"], _S16 * 2, "Précision maximale, idéal pour retravailler ailleurs.", tags=False),
    Format("flac", "Sans perte", "FLAC · 24 bits", ".flac",
           ["-c:a", "flac", "-compression_level", "8", "-sample_fmt", "s32", "-bits_per_raw_sample", "24"],
           _S16 * 0.9, "Sans perte et ~40 % plus léger que le WAV. Le standard audiophile.", cover=True),
    Format("alac", "Sans perte", "ALAC · Apple Lossless", ".m4a",
           ["-c:a", "alac"], _S16 * 0.6, "L'équivalent du FLAC chez Apple (iPhone, iTunes)."),
    Format("aiff", "Sans perte", "AIFF · 16 bits", ".aiff",
           ["-c:a", "pcm_s16be"], _S16, "Le WAV d'Apple, utilisé sur Mac et en studio."),
    Format("wavpack", "Sans perte", "WavPack", ".wv",
           ["-c:a", "wavpack"], _S16 * 0.62, "Compression sans perte libre, très efficace."),
    Format("tta", "Sans perte", "TTA · True Audio", ".tta",
           ["-c:a", "tta"], _S16 * 0.65, "Format sans perte rapide et simple.", tags=False),
    # ---------------------------------------------------------------- Hi-Res
    Format("flac96", "Hi-Res", "FLAC · 24 bits / 96 kHz (Hi-Res)", ".flac",
           ["-c:a", "flac", "-compression_level", "8", "-sample_fmt", "s32", "-bits_per_raw_sample", "24",
            "-ar", "96000"], 96 * 24 * 2 * 0.6,
           "Format Hi-Res Audio (Japan Audio Society : 24 bits / 96 kHz, sans perte). Pour les plateformes et "
           "lecteurs Hi-Res.", cover=True),
    Format("wav96", "Hi-Res", "WAV · 24 bits / 96 kHz (Hi-Res)", ".wav",
           ["-c:a", "pcm_s24le", "-ar", "96000"], 96 * 24 * 2,
           "Master Hi-Res non compressé, pour la distribution ou un studio.", tags=False),
    Format("flac192", "Hi-Res", "FLAC · 24 bits / 192 kHz (studio)", ".flac",
           ["-c:a", "flac", "-compression_level", "8", "-sample_fmt", "s32", "-bits_per_raw_sample", "24",
            "-ar", "192000"], 192 * 24 * 2 * 0.55,
           "Résolution maximale. Fichiers très lourds ; utile surtout en studio.", cover=True),
    # ---------------------------------------------------------------- atypiques
    Format("ac3", "Atypiques", "Dolby Digital AC-3 · 640 kbps", ".ac3",
           ["-c:a", "ac3", "-b:a", "640k"], 640, "Le son des DVD et de la télévision."),
    Format("eac3", "Atypiques", "Dolby Digital Plus (E-AC-3)", ".eac3",
           ["-c:a", "eac3", "-b:a", "384k"], 384, "Son des plateformes de streaming vidéo."),
    Format("dts", "Atypiques", "DTS", ".dts",
           ["-c:a", "dca", "-strict", "-2", "-b:a", "1509k"], 1509, "Son cinéma des Blu-ray et home-cinémas.",
           tags=False),
    Format("mp2", "Atypiques", "MP2 · 384 kbps (radio)", ".mp2",
           ["-c:a", "mp2", "-b:a", "384k"], 384, "L'ancêtre du MP3, encore utilisé en radio numérique (DAB)."),
    Format("au", "Atypiques", "AU · Sun / NeXT", ".au",
           ["-c:a", "pcm_s16be"], _S16, "Vieux format Unix des années 90.", tags=False),
    Format("caf", "Atypiques", "CAF · Core Audio (Apple)", ".caf",
           ["-c:a", "pcm_s24le"], _S16 * 1.5, "Conteneur professionnel d'Apple (Logic, GarageBand).", tags=False),
    Format("w64", "Atypiques", "Wave64 · Sony", ".w64",
           ["-c:a", "pcm_s24le"], _S16 * 1.5, "WAV étendu sans limite de taille de 4 Go.", tags=False),
    Format("lofi", "Atypiques", "WAV 8 bits · lo-fi rétro (11 kHz)", ".wav",
           ["-c:a", "pcm_u8", "-ar", "11025"], 11 * 8 * 2, "Son de vieux jeu vidéo ou de console des années 90.",
           tags=False),
    Format("phone", "Atypiques", "Téléphone · μ-law 8 kHz mono", ".wav",
           ["-c:a", "pcm_mulaw", "-ar", "8000", "-ac", "1"], 64, "La qualité d'un appel téléphonique classique.",
           tags=False),
    Format("amr", "Atypiques", "AMR-WB · mémo vocal mobile", ".amr",
           ["-c:a", "libvo_amrwbenc", "-ar", "16000", "-ac", "1", "-b:a", "23.85k"], 24,
           "Format des messages vocaux des téléphones.", tags=False),
    Format("speex", "Atypiques", "Speex · voix", ".spx",
           ["-c:a", "libspeex", "-ar", "32000", "-ac", "1"], 40, "Codec spécialisé pour la voix (VoIP)."),
    Format("real", "Atypiques", "RealAudio 1.0 · 1995", ".ra",
           ["-c:a", "real_144", "-ar", "8000", "-ac", "1", "-f", "rm"], 8,
           "Le streaming audio des débuts d'Internet. Très nostalgique.", tags=False),
]

BY_KEY = {f.key: f for f in FORMATS}
GROUPS = ["Standards", "Sans perte", "Hi-Res", "Atypiques"]

_LOSSLESS_KEYS = {"wav16", "wav24", "wav32", "flac", "alac", "aiff", "wavpack", "tta", "au", "caf", "w64",
                  "flac96", "wav96", "flac192"}
_LOW_BITRATE = {"mp3_192", "amr", "speex", "real", "phone", "lofi", "mp2", "wma"}


def true_peak_ceiling(fmt: Format) -> float:
    """Plafond de crête réelle selon EBU R128 / Tech 3344 : plus bas pour les formats compressés."""
    from .hifi import LOSSLESS_TP, LOSSY_TP, LOW_BITRATE_TP
    if fmt.tp is not None:
        return fmt.tp
    if fmt.key in _LOSSLESS_KEYS:
        return LOSSLESS_TP
    return LOW_BITRATE_TP if fmt.key in _LOW_BITRATE else LOSSY_TP


def estimate_size_mb(fmt: Format, seconds: float) -> float:
    return fmt.kbps * 1000 / 8 * seconds / 1e6


# Rééchantillonnage de qualité studio (SoX, précision 28 bits) et dither triangulaire : le dither
# masque les erreurs d'arrondi lors du passage en 16 / 8 bits (sinon distorsion dans les fondus).
_RESAMPLE = "aresample=resampler=soxr:precision=28:dither_method=triangular"


def _out_args(fmt: Format, rate: int | None) -> list:
    """Options d'encodage : fréquence choisie (si le format n'impose pas la sienne) + filtre qualité."""
    args = list(fmt.args)
    if rate and "-ar" not in args:
        args += ["-ar", str(rate)]
    target = args[args.index("-ar") + 1] if "-ar" in args else None
    # la conversion de fréquence est faite par SoX dans le filtre (et non par le convertisseur par défaut)
    flt = f"aresample={target}:" + _RESAMPLE.split("=", 1)[1] if target else _RESAMPLE
    return ["-af", flt] + args


def write_audio(y: np.ndarray, out_path, fmt_key: str, tags_from=None, rate: int | None = None,
                sr_in: int = SR) -> Path:
    """Encode l'audio (2, n) float32 à 44,1 kHz dans le format demandé.

    tags_from : fichier dont copier les métadonnées (titre, artiste…) et la pochette.
    rate : fréquence de sortie (ex. 48000 pour la vidéo) ; par défaut 44 100 Hz.
    """
    from .hifi import remove_dc, tp_limit, true_peak_db
    fmt = BY_KEY[fmt_key]
    out_path = Path(out_path)
    if out_path.suffix.lower() != fmt.ext:
        out_path = out_path.with_suffix(fmt.ext)
    ceiling = true_peak_ceiling(fmt)
    y = np.nan_to_num(np.asarray(y, dtype=np.float32))
    # Hi-Fi : pas de composante continue, crête réelle (inter-échantillons) sous le plafond normalisé
    y = tp_limit(remove_dc(y), ceiling, sr=sr_in)   # n'agit que si la crête réelle dépasse le plafond
    y = np.clip(y, -1.0, 1.0).astype(np.float32)
    # L'encodage (MP3, AAC…) et le rééchantillonnage font remonter les crêtes : on mesure le fichier
    # réellement produit et on corrige si besoin (boucle fermée, EBU R128 s2 / Tech 3344).
    changes_signal = fmt.key not in _LOSSLESS_KEYS or "-ar" in fmt.args or rate
    for _ in range(3):
        _encode(y, out_path, fmt, tags_from, rate, sr_in)
        if not changes_signal:
            break
        from .separation import decode
        tp = true_peak_db(decode(out_path))
        if not np.isfinite(tp) or tp <= ceiling + 0.02:
            break
        y = (y * np.float32(10 ** ((ceiling - 0.1 - tp) / 20))).astype(np.float32)
    return out_path


def _encode(y, out_path, fmt, tags_from, rate, sr_in=SR):
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "rendu.wav"
        sf.write(wav, y.T, sr_in, subtype="FLOAT")
        cmd = [find_ffmpeg(), "-y", "-v", "error", "-i", str(wav)]
        use_tags = bool(tags_from) and fmt.tags
        if use_tags:
            cmd += ["-i", str(tags_from), "-map", "0:a", "-map_metadata", "1"]
            if fmt.cover:
                cmd += ["-map", "1:v?", "-c:v", "copy", "-disposition:v", "attached_pic"]
        else:
            cmd += ["-map", "0:a", "-map_metadata", "-1"]
        cmd += _out_args(fmt, rate) + [str(out_path)]
        res = subprocess.run(cmd, capture_output=True, creationflags=_NO_WINDOW)
        if res.returncode != 0 and use_tags:
            # Certains conteneurs refusent la pochette ou des tags : on réessaie sans
            cmd = [find_ffmpeg(), "-y", "-v", "error", "-i", str(wav), "-map", "0:a"] + _out_args(fmt, rate) \
                + [str(out_path)]
            res = subprocess.run(cmd, capture_output=True, creationflags=_NO_WINDOW)
        if res.returncode != 0:
            raise RuntimeError(f"Encodage {fmt.label} impossible :\n" + res.stderr.decode(errors="replace")[-800:])
