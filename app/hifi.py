"""Qualité Hi-Fi : mesures normalisées et conformité.

Normes appliquées :
- ITU-R BS.1770-5 : volume perçu intégré (LUFS) et crête réelle (dBTP, suréchantillonnage ×4) ;
- EBU R128 / Tech 3341-3342 : crête réelle ≤ −1 dBTP, plage dynamique (LRA), −23 LUFS en diffusion ;
- EBU R128 s2 / Tech 3344 : plafond plus bas pour les formats compressés (l'encodage fait monter les crêtes) ;
- AES TD1004 et cibles publiées par les plateformes de streaming (−14 / −16 / −18 LUFS) ;
- Japan Audio Society « Hi-Res Audio » : fichiers 24 bits / 96 kHz ou plus (FLAC, WAV).
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

SR = 44100

# Cibles de volume (nom affiché -> LUFS intégré ; None = garder le volume d'origine)
LOUDNESS_TARGETS = {
    "Même volume que l'original": None,
    "Streaming −14 LUFS (Spotify, YouTube, Tidal)": -14.0,
    "Apple Music −16 LUFS": -16.0,
    "Streaming AES −18 LUFS (AES TD1004)": -18.0,
    "Radio / TV −23 LUFS (EBU R128)": -23.0,
}

LOSSLESS_TP = -1.0       # dBTP, EBU R128
LOSSY_TP = -1.5          # formats compressés haut débit (marge pour l'encodage)
LOW_BITRATE_TP = -2.0    # formats compressés bas débit


def true_peak_db(y: np.ndarray, oversample: int = 4) -> float:
    """Crête réelle (ITU-R BS.1770-5, annexe 2) : crête après suréchantillonnage ×4."""
    from scipy.signal import resample_poly
    if y.size == 0:
        return float("-inf")
    up = resample_poly(np.asarray(y, dtype=np.float32), oversample, 1, axis=-1)
    pk = float(np.max(np.abs(up)))
    return 20 * np.log10(pk) if pk > 0 else float("-inf")


def ensure_true_peak(y: np.ndarray, ceiling_db: float = LOSSLESS_TP, margin: float = 0.05) -> np.ndarray:
    """Garantit une crête réelle ≤ plafond (réduction de gain minimale, sans distorsion)."""
    tp = true_peak_db(y)
    if np.isfinite(tp) and tp > ceiling_db - margin:
        y = y * np.float32(10 ** ((ceiling_db - margin - tp) / 20))
    return y.astype(np.float32)


def lookahead_limiter(y: np.ndarray, ceiling_db: float = LOSSLESS_TP, sr: int = SR, lookahead_ms: float = 1.5,
                      release_ms: float = 80.0, oversample: int = 4) -> np.ndarray:
    """Limiteur « true-peak » à anticipation (rendu hors temps réel, qualité mastering).

    1. Les crêtes sont détectées sur le signal suréchantillonné ×4 (crêtes inter-échantillons, BS.1770-5).
    2. Le gain nécessaire est calculé pour chaque échantillon, puis appliqué EN AVANCE (anticipation de
       1,5 ms) avec une rampe douce : la pointe est absorbée sans être écrêtée.
    3. Le retour du gain est progressif (80 ms) : pas de « pompage » audible.
    Contrairement à un écrêteur, la forme d'onde n'est jamais coupée : très peu de distorsion.
    """
    from scipy.ndimage import minimum_filter1d, uniform_filter1d
    from scipy.signal import lfilter, resample_poly
    y = np.asarray(y, dtype=np.float32)
    n = y.shape[-1]
    if n == 0:
        return y
    ceil_lin = 10 ** (ceiling_db / 20)
    up = resample_poly(y.astype(np.float32), oversample, 1, axis=-1)
    env = np.max(np.abs(up), axis=0).astype(np.float64)
    env = env[: n * oversample].reshape(-1, oversample).max(axis=1) if env.size >= n * oversample else \
        np.pad(env, (0, n * oversample - env.size)).reshape(-1, oversample).max(axis=1)
    need = np.minimum(1.0, ceil_lin / np.maximum(env, 1e-12))
    la = max(2, int(lookahead_ms * 1e-3 * sr))
    # anticipation : le minimum sur la fenêtre à venir, puis une rampe (moyenne glissante) vers ce minimum
    g = minimum_filter1d(need, size=2 * la + 1, origin=0, mode="nearest")
    g = np.minimum(uniform_filter1d(g, size=la, mode="nearest"), g)
    # relâchement progressif : lissage exponentiel, mais jamais au-dessus du gain nécessaire
    a = np.exp(-1.0 / (release_ms * 1e-3 * sr))
    smooth = lfilter([1 - a], [1, -a], g, zi=[g[0] * a])[0]
    g = np.minimum(smooth, g)
    return (y * g[None, :].astype(np.float32)).astype(np.float32)


def tp_limit(y: np.ndarray, ceiling_db: float = LOSSLESS_TP, max_iter: int = 4, sr: int = SR) -> np.ndarray:
    """Garantit une crête réelle ≤ plafond en conservant le volume perçu :
    limiteur à anticipation (propre), puis vérification par la mesure BS.1770-5."""
    y = np.asarray(y, dtype=np.float32)
    tp = true_peak_db(y)
    if not np.isfinite(tp) or tp <= ceiling_db:
        return y
    c = ceiling_db
    out = y
    for _ in range(max_iter):
        out = lookahead_limiter(y, c, sr=sr)
        tp = true_peak_db(out)
        if tp <= ceiling_db:
            break
        c -= (tp - ceiling_db) + 0.02
    return ensure_true_peak(out, ceiling_db, margin=0.0)


HIRES_SPLIT = 20000.0     # fréquence de raccordement entre le traitement (44,1 kHz) et la bande Hi-Res


def _hp_sos(sr: int):
    from scipy.signal import butter
    return butter(8, HIRES_SPLIT, btype="highpass", fs=sr, output="sos")


def preserve_hires(processed: np.ndarray, src_path, out_rate: int, gain: float = 1.0):
    """Préservation Hi-Res : le traitement se fait à 44,1 kHz (fréquence du modèle d'IA) ; on réinjecte
    la bande au-dessus de 20 kHz du fichier ORIGINAL, à sa résolution d'origine.

    Raccord complémentaire et sans déphasage (filtrage aller-retour) : sous 20 kHz le son traité,
    au-dessus l'original, alignés à l'échantillon près. Retourne None si la source n'est pas Hi-Res.
    """
    from fractions import Fraction

    from scipy.signal import resample_poly, sosfiltfilt

    from .separation import decode, native_rate
    nat = native_rate(src_path)
    if not out_rate or out_rate < 88200 or nat <= 48000:
        return None
    fr = Fraction(out_rate, SR).limit_denominator(1000)
    base = resample_poly(processed.astype(np.float64), fr.numerator, fr.denominator, axis=-1)
    orig = decode(src_path, sr=out_rate).astype(np.float64)
    n = min(base.shape[1], orig.shape[1])
    base, orig = base[:, :n], orig[:, :n]
    sos = _hp_sos(out_rate)
    base_low = base - sosfiltfilt(sos, base, axis=-1)
    high = sosfiltfilt(sos, orig, axis=-1) * gain
    return (base_low + high).astype(np.float32)


def remove_dc(y: np.ndarray, threshold: float = 1e-3) -> np.ndarray:
    """Supprime une composante continue (décalage du zéro) si elle dépasse −60 dB : en dessous, elle est
    inaudible et conforme ; on ne modifie alors pas le signal (fidélité bit à bit des exports sans perte)."""
    m = y.mean(axis=1, keepdims=True)
    if np.max(np.abs(m)) > threshold:
        return (y - m).astype(np.float32)
    return y


def _k_weighted(y: np.ndarray, sr: int) -> np.ndarray:
    """Pondération K de BS.1770 (filtres de pyloudnorm, appliqués par scipy)."""
    import pyloudnorm as pyln
    from scipy.signal import lfilter
    meter = pyln.Meter(sr)
    out = np.asarray(y, dtype=np.float64)
    for f in meter._filters.values():
        out = lfilter(f.b, f.a, out, axis=-1)
    return out


def loudness_range(y: np.ndarray, sr: int = SR) -> float:
    """Plage de volume LRA (EBU Tech 3342) : écart entre les percentiles 10 et 95 du volume court terme."""
    if y.shape[-1] < 3 * sr:
        return float("nan")
    k = _k_weighted(y, sr)
    win, hop = 3 * sr, sr // 10
    power = np.sum(k ** 2, axis=0)
    c = np.concatenate([[0.0], np.cumsum(power)])
    starts = np.arange(0, len(power) - win + 1, hop)
    ms = (c[starts + win] - c[starts]) / win
    st = -0.691 + 10 * np.log10(ms + 1e-20)
    st = st[st > -70]                                   # porte absolue
    if len(st) < 2:
        return 0.0
    rel = 10 * np.log10(np.mean(10 ** (st / 10))) - 20  # porte relative −20 LU
    st = st[st > rel]
    return float(np.percentile(st, 95) - np.percentile(st, 10)) if len(st) > 1 else 0.0


def analyze(y: np.ndarray, sr: int = SR) -> dict:
    """Mesures Hi-Fi d'un signal (2, n)."""
    import pyloudnorm as pyln
    y = np.asarray(y, dtype=np.float64)
    lu = float(pyln.Meter(sr).integrated_loudness(y.T)) if y.shape[-1] >= sr // 2 else float("-inf")
    peak = float(np.max(np.abs(y))) if y.size else 0.0
    # écrêtage : au moins 3 échantillons consécutifs collés au maximum
    clipped = 0
    if peak > 0.999:
        hot = np.abs(y) >= 0.999
        run = hot[:, 2:] & hot[:, 1:-1] & hot[:, :-2]
        clipped = int(run.sum())
    dc = float(np.max(np.abs(y.mean(axis=1)))) if y.size else 0.0
    # bande passante : plus haute fréquence à moins de 60 dB sous le maximum du spectre moyen
    n = 8192
    mono = y.mean(axis=0)
    segs = [mono[i:i + n] * np.hanning(n) for i in range(0, max(1, len(mono) - n), max(n, len(mono) // 40))]
    if segs and len(segs[0]) == n:
        spec = np.mean([np.abs(np.fft.rfft(s)) ** 2 for s in segs], axis=0)
        f = np.fft.rfftfreq(n, 1 / sr)
        sdb = 10 * np.log10(spec / spec.max() + 1e-20)
        above = np.nonzero(sdb > -60)[0]
        bw = float(f[above[-1]]) if len(above) else 0.0
    else:
        bw = 0.0
    return {
        "lufs": lu,
        "lra": loudness_range(y, sr),
        "true_peak": true_peak_db(y),
        "sample_peak": 20 * np.log10(peak) if peak > 0 else float("-inf"),
        "clipped": clipped,
        "dc_db": 20 * np.log10(dc) if dc > 0 else float("-inf"),
        "bandwidth": bw,
        "duration": y.shape[-1] / sr,
    }


def analyze_file(path) -> dict:
    """Mesure le fichier réellement écrit (après encodage) + ses caractéristiques techniques."""
    import json
    import subprocess

    from .separation import _NO_WINDOW, decode, find_ffmpeg
    probe = str(Path(find_ffmpeg()).with_name("ffprobe.exe"))
    info = json.loads(subprocess.run([probe, "-v", "error", "-print_format", "json", "-show_streams", str(path)],
                                     capture_output=True, text=True, creationflags=_NO_WINDOW).stdout or "{}")
    st = (info.get("streams") or [{}])[0]
    file_sr = int(st.get("sample_rate", 0) or 0)
    sr = file_sr if file_sr > SR else SR          # mesure à la résolution réelle du fichier (Hi-Res inclus)
    rep = analyze(decode(path, sr=sr), sr=sr)
    bits = st.get("bits_per_raw_sample") or st.get("bits_per_sample") or 0
    rep.update(codec=st.get("codec_name", "?"), sample_rate=int(st.get("sample_rate", 0) or 0),
               bits=int(bits) if str(bits).isdigit() else 0, sample_fmt=st.get("sample_fmt", ""),
               bitrate=int(st.get("bit_rate", 0) or 0), lossless=st.get("codec_name", "") in LOSSLESS_CODECS)
    return rep


LOSSLESS_CODECS = {"flac", "alac", "wavpack", "tta", "pcm_s16le", "pcm_s24le", "pcm_s32le", "pcm_f32le",
                   "pcm_s16be", "pcm_s24be", "pcm_u8"}


def compliance(rep: dict, target_lufs: float | None = None, tp_ceiling: float = LOSSLESS_TP) -> list:
    """Liste (critère, valeur mesurée, exigence, conforme ?)."""
    rows = []
    if target_lufs is not None:
        ok = abs(rep["lufs"] - target_lufs) <= 1.0
        rows.append(("Volume intégré (BS.1770-5)", f"{rep['lufs']:.1f} LUFS", f"{target_lufs:.0f} ± 1 LUFS", ok))
    else:
        rows.append(("Volume intégré (BS.1770-5)", f"{rep['lufs']:.1f} LUFS", "volume d'origine conservé", True))
    rows.append(("Crête réelle (EBU R128)", f"{rep['true_peak']:.2f} dBTP", f"≤ {tp_ceiling:.1f} dBTP",
                 rep["true_peak"] <= tp_ceiling + 0.1))
    rows.append(("Saturation numérique", f"{rep['clipped']} échantillon(s)", "aucune", rep["clipped"] == 0))
    rows.append(("Composante continue", f"{rep['dc_db']:.0f} dB" if np.isfinite(rep["dc_db"]) else "nulle",
                 "< −60 dB", not np.isfinite(rep["dc_db"]) or rep["dc_db"] < -60))
    if np.isfinite(rep.get("lra", float("nan"))):
        rows.append(("Plage dynamique LRA (Tech 3342)", f"{rep['lra']:.1f} LU", "information (musique : 4 à 15 LU)",
                     True))
    if "sample_rate" in rep:
        hires = rep["lossless"] and rep["sample_rate"] >= 96000 and rep["bits"] >= 24
        rows.append(("Format", f"{rep['codec']} · {rep['sample_rate'] / 1000:g} kHz"
                     + (f" · {rep['bits']} bits" if rep["bits"] else ""),
                     "Hi-Res : sans perte, ≥ 24 bits / 96 kHz (JAS)", hires if rep["lossless"] else None))
    return rows
