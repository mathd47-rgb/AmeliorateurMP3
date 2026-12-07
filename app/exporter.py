"""Égalisation de volume (LUFS) et export MP3 / FLAC."""
from __future__ import annotations

import copy
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import pyloudnorm as pyln
import soundfile as sf
from .engine import SR, db, peak_limiter, render
from .separation import _NO_WINDOW, find_ffmpeg


def lufs(x: np.ndarray) -> float:
    if x.shape[1] < SR // 2:
        return float("-inf")
    return float(pyln.Meter(SR).integrated_loudness(x.T.astype(np.float64)))


def compute_match_gain(original, stems, params, excerpt_s=30) -> tuple[float, float]:
    """Retourne (gain du rendu B, gain de l'original A) pour un A/B au même volume perçu.

    Le gain de A est < 1 seulement quand l'original est masterisé si fort que B,
    plafonné à -1 dBFS, ne peut pas l'égaler : on baisse alors A d'autant.
    """
    n = original.shape[1]
    length = min(n, excerpt_s * SR)
    start = (n - length) // 2
    orig = original[:, start:start + length]
    p = copy.deepcopy(params)
    p["match_gain"] = 1.0
    y = render(stems, p, start, start + length, final=False)
    lo, ly = lufs(orig), lufs(y)
    if not (np.isfinite(lo) and np.isfinite(ly)):
        return 1.0, 1.0
    gain = db(lo - ly)
    p["match_gain"] = gain
    lf = lufs(render(stems, p, start, start + length, final=True))
    a_gain = db(min(0.0, lf - lo)) if np.isfinite(lf) else 1.0
    return gain, a_gain


def batch(paths, folder, params_template, preset=None, intensity=1.0, fmt="mp3_320", rate=None,
          target_lufs=None, status=lambda m: None):
    """Améliore et exporte plusieurs fichiers avec les mêmes réglages.

    params_template : réglages personnalisés à copier (ou None pour utiliser `preset` + `intensity`).
    Retourne (fichiers créés, [(fichier, erreur)]). Une erreur sur un fichier n'arrête pas les autres.
    """
    from .engine import blend_preset, make_params
    from .formats import BY_KEY
    from .hardware import executor
    from .separation import separate
    done, failed = [], []
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    ext = BY_KEY[fmt].ext
    pending = []                 # exports en cours sur le processeur pendant la séparation du suivant
    reserved = set()
    for i, p in enumerate(paths, 1):
        name = Path(p).stem
        try:
            status(f"{i}/{len(paths)} · {name} : séparation des instruments…")
            original, stems = separate(p, status=lambda m, i=i, name=name: status(f"{i}/{len(paths)} · {name} : {m}"))
            params = make_params(list(stems), "Neutre", ref_lufs=lufs(original))
            if params_template is not None:
                for k, sp in params["stems"].items():
                    sp.update(params_template["stems"].get(k, {}))
                params["master"].update(params_template["master"])
            else:
                blend_preset(params, preset or "Naturel", intensity)
            out = folder / f"{name} (amélioré){ext}"
            k = 2
            while out.exists() or out in reserved:
                out = folder / f"{name} (amélioré {k}){ext}"
                k += 1
            reserved.add(out)
            status(f"{i}/{len(paths)} · {name} : export (en parallèle)…")
            pending.append((p, executor().submit(export, p, out, original, stems, params, target_lufs, fmt, rate)))
            del original, stems          # la tâche d'export garde ses propres références
            while len(pending) >= 2:     # mémoire maîtrisée : au plus 2 morceaux en attente d'export
                q, fut = pending.pop(0)
                try:
                    done.append(fut.result())
                except Exception as exc:
                    failed.append((str(q), str(exc).splitlines()[0]))
        except Exception as exc:
            failed.append((str(p), str(exc).splitlines()[0]))
    for p, fut in pending:
        try:
            done.append(fut.result())
        except Exception as exc:
            failed.append((str(p), str(exc).splitlines()[0]))
    return done, failed


def export(src_path, out_path, original, stems, params, target_lufs=None, fmt=None, rate=None,
           status=lambda m: None):
    """target_lufs=None : même volume que l'original ; sinon valeur cible (ex. -14).
    fmt : clé de app.formats (par défaut déduite de l'extension : .flac → FLAC, sinon MP3 320)."""
    from .formats import write_audio
    out_path = Path(out_path)
    if fmt is None:
        fmt = "flac" if out_path.suffix.lower() == ".flac" else "mp3_320"
    status("Rendu du morceau complet…")
    p = copy.deepcopy(params)
    p["match_gain"] = 1.0
    y = render(stems, p, final=False)

    status("Ajustement du volume…")
    target = lufs(original) if target_lufs is None else target_lufs
    ly = lufs(y)
    gain = 1.0
    if np.isfinite(target) and np.isfinite(ly):
        gain = db(target - ly)
        y = y * gain
    from .formats import BY_KEY
    from .hifi import preserve_hires, tp_limit
    f = BY_KEY[fmt]
    out_rate = int(f.args[f.args.index("-ar") + 1]) if "-ar" in f.args else (rate or 0)
    hires = preserve_hires(y, src_path, out_rate, gain) if src_path else None
    if hires is not None:
        # source Hi-Res exportée en Hi-Res : rien n'est perdu au-dessus de 20 kHz
        status("Préservation Hi-Res : réinjection des fréquences au-delà de 20 kHz de l'original…")
        z = tp_limit(hires, sr=out_rate)
        status("Écriture du fichier…")
        return write_audio(z, out_path, fmt, tags_from=src_path, rate=out_rate, sr_in=out_rate)
    y = tp_limit(y.astype(np.float32))          # crête réelle ≤ −1 dBTP (EBU R128), volume conservé

    status("Écriture du fichier…")
    return write_audio(y, out_path, fmt, tags_from=src_path, rate=rate)
