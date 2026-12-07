"""Qualification d'un moteur de calcul IA sur ce PC (lancée dans un processus séparé : une carte défaillante
ne peut pas faire planter l'application).

Pour chaque tâche (séparation Demucs, restauration Apollo), calcule un extrait sur le processeur (référence) puis
sur le moteur testé. La tâche est confiée au moteur seulement si :
  1. le son est le même (écart ≥ 60 dB sous le signal : simples arrondis de calcul, inaudible) ;
  2. le moteur est réellement plus rapide que le processeur.
Lignes produites :  RESULTAT <moteur> <tache> <ok|echec|lent> <snr_dB> <t_moteur_s> <t_processeur_s> <détail>

Usage : python -m app.ia_qualif <cuda|xpu|dml>
"""
import os
import sys
import time
import traceback

import numpy as np

SR = 44100
SEUIL_DB = 60.0


def extrait(seconds):
    rng = np.random.default_rng(1)
    t = np.arange(int(seconds * SR)) / SR
    x = 0.3 * np.sin(2 * np.pi * 110 * t) * (1 + 0.5 * np.sin(2 * np.pi * 0.5 * t))
    x += 0.2 * np.sign(np.sin(2 * np.pi * 440 * t)) * np.exp(-(t % 0.5) * 8)
    x += 0.05 * rng.standard_normal(t.size) * np.exp(-(t % 0.25) * 30)
    return np.stack([x, np.roll(x, 50)]).astype(np.float32)


def snr(ref, y):
    n = min(ref.shape[-1], y.shape[-1])
    err = np.sum((ref[..., :n] - y[..., :n]) ** 2)
    return float(10 * np.log10(np.sum(ref[..., :n] ** 2) / max(err, 1e-30)))


def run_demucs(model, dev, x):
    import torch
    from demucs.apply import apply_model
    wav = torch.from_numpy(x)
    mean, std = wav.mean(), wav.std() + 1e-8
    with torch.no_grad():
        s = apply_model(model, ((wav - mean) / std)[None], device=dev, shifts=0, split=True, overlap=0.25,
                        progress=False)[0]
    return (s * std + mean).cpu().numpy()


def run_apollo(model, dev, x):
    import torch
    with torch.no_grad():
        return model(torch.from_numpy(x)[None].to(dev)).float().cpu().numpy()[0]


def timed(fn, *a):
    t = time.perf_counter()
    out = fn(*a)
    return out, time.perf_counter() - t


def tache(cle, nom, load, run, x):
    """Compare processeur et moteur pour une tâche ; écrit une ligne RESULTAT."""
    import torch

    from . import ia
    try:
        cpu = torch.device("cpu")
        m_cpu = load().to(cpu).eval()
        ref, t_cpu = timed(run, m_cpu, cpu, x)
        del m_cpu
        dev = ia.torch_device(cle)
        m_dev = load().to(dev).eval()
        run(m_dev, dev, x[:, : SR])                      # mise en route (compilation des calculs) non chronométrée
        y, t_dev = timed(run, m_dev, dev, x)
        s = snr(ref, y)
        if not (np.isfinite(y).all() and s >= SEUIL_DB):
            verdict = "echec"
        elif t_dev >= t_cpu * 0.9:
            verdict = "lent"
        else:
            verdict = "ok"
        print(f"RESULTAT {cle} {nom} {verdict} {s:.1f} {t_dev:.2f} {t_cpu:.2f} torch {torch.__version__}", flush=True)
    except Exception as exc:
        traceback.print_exc()
        msg = str(exc).splitlines()[0][:120] if str(exc) else ""
        print(f"RESULTAT {cle} {nom} echec 0 0 0 {type(exc).__name__}: {msg}", flush=True)


def main(cle):
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    import torch
    from demucs.pretrained import get_model
    from safetensors.torch import load_file

    from . import ia
    from .restore import ensure_weights
    from .restore.apollo_model import Apollo
    ia.prepare_demucs()
    torch.set_num_threads(max(1, (os.cpu_count() or 2) // 2))

    def load_apollo():
        m = Apollo()
        m.load_state_dict(load_file(str(ensure_weights())))
        return m

    tache(cle, "separation", lambda: get_model("htdemucs_6s"), run_demucs, extrait(6))
    # même taille de tranche que celle utilisée ensuite par la restauration sur ce moteur (marges comprises)
    from .restore import chunk_for
    c, _, p = chunk_for(cle)
    tache(cle, "restauration", load_apollo, run_apollo, extrait(c + 2 * p))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "cpu")
