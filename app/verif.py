"""Contrôle rapide du fonctionnement et du SON de l'application, sans fenêtre (≈ 30 s, sur le processeur).

Sert de juge aux mises à jour : on mesure avant, on met à jour, on remesure ; si le son produit change ou si un
contrôle échoue, la mise à jour est annulée. Calculs sur le processeur (déterministes, comparables d'une fois à l'autre).

Usage : python -m app.verif mesurer <fichier.npz>
        python -m app.verif comparer <avant.npz> <après.npz>     → dernière ligne « VERDICT ok » ou « VERDICT echec … »
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

SR = 44100
SEUIL_DB = 60.0


def _signal(seconds=4.0):
    rng = np.random.default_rng(3)
    t = np.arange(int(seconds * SR)) / SR
    x = 0.25 * np.sin(2 * np.pi * 110 * t) + 0.12 * np.sign(np.sin(2 * np.pi * 330 * t)) * np.exp(-(t % 0.5) * 6)
    x += 0.04 * rng.standard_normal(t.size) * np.exp(-(t % 0.25) * 25)
    return np.stack([x, np.roll(x, 40)]).astype(np.float32)


def mesurer() -> dict:
    import os
    os.environ["AMP3_CALCUL_FORCE"] = "cpu"
    import soundfile as sf
    import torch

    from . import hifi
    from .separation import decode, find_ffmpeg
    torch.manual_seed(0)
    x = _signal()
    r = {}
    tmp = Path(tempfile.mkdtemp(prefix="amp3_verif_"))
    # 1. FFmpeg : encodage MP3 et FLAC puis relecture
    wav = tmp / "s.wav"
    sf.write(wav, x.T, SR, subtype="FLOAT")
    for ext, args in (("mp3", ["-c:a", "libmp3lame", "-b:a", "192k"]), ("flac", ["-c:a", "flac"])):
        out = tmp / f"s.{ext}"
        subprocess.run([find_ffmpeg(), "-y", "-v", "error", "-i", str(wav), *args, str(out)], check=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        y = decode(out)
        r[f"ffmpeg_{ext}"] = y[:, : x.shape[1]]
    # 2. Volume (BS.1770) et limiteur de crête réelle
    r["lufs"] = np.array([hifi.analyze(x)["lufs"]])
    lim = hifi.tp_limit(x * 4.0, -1.0, sr=SR)
    r["true_peak"] = np.array([hifi.true_peak_db(lim)])
    r["limiteur"] = lim
    # 3. Séparation des instruments (Demucs) et restauration (Apollo), sur le processeur
    from demucs.apply import apply_model
    from demucs.pretrained import get_model
    model = get_model("htdemucs_6s").eval()
    wavt = torch.from_numpy(x)
    with torch.no_grad():
        r["separation"] = apply_model(model, wavt[None], device="cpu", shifts=0, split=True, overlap=0.25,
                                      progress=False)[0].numpy()
    from .restore import restore
    r["restauration"] = restore(x[:, : 2 * SR], device="cpu", chunk_s=2.0, overlap_s=0.5, pad_s=0.0)
    return r


def comparer(a: dict, b: dict) -> list[str]:
    """Liste des différences inacceptables (vide = même comportement et même son)."""
    pb = []

    def snr(u, v):
        n = min(u.shape[-1], v.shape[-1])
        err = np.sum((u[..., :n] - v[..., :n]) ** 2)
        return 10 * np.log10(np.sum(u[..., :n] ** 2) / max(err, 1e-30))
    for k in ("ffmpeg_flac", "separation", "restauration", "limiteur"):
        s = snr(a[k], b[k])
        if not np.isfinite(b[k]).all() or s < SEUIL_DB:
            pb.append(f"{k} : le son a changé (écart {s:.0f} dB, exigé ≥ {SEUIL_DB:.0f} dB)")
    s = snr(a["ffmpeg_mp3"], b["ffmpeg_mp3"])
    if s < 30:       # un nouvel encodeur MP3 peut légèrement différer, mais pas dégrader
        pb.append(f"encodage MP3 : différence anormale ({s:.0f} dB)")
    if abs(float(a["lufs"][0]) - float(b["lufs"][0])) > 0.1:
        pb.append(f"mesure du volume : {float(a['lufs'][0]):.2f} → {float(b['lufs'][0]):.2f} LUFS")
    if float(b["true_peak"][0]) > -0.95:
        pb.append(f"limiteur : crête réelle {float(b['true_peak'][0]):.2f} dBTP (plafond −1)")
    return pb


if __name__ == "__main__":
    cmd = sys.argv[1]
    try:
        if cmd == "mesurer":
            np.savez(sys.argv[2], **mesurer())
            print("VERDICT ok mesure enregistrée")
        else:
            a, b = dict(np.load(sys.argv[2])), dict(np.load(sys.argv[3]))
            pb = comparer(a, b)
            print(json.dumps(pb, ensure_ascii=False))
            print("VERDICT ok" if not pb else "VERDICT echec " + " ; ".join(pb))
    except Exception as exc:
        import traceback
        traceback.print_exc()
        print(f"VERDICT echec {type(exc).__name__}: {exc}")
