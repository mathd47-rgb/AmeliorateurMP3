"""Restauration IA des fichiers compressés (MP3…) avec Apollo.

Apollo recrée de façon plausible ce que la compression a enlevé (aigus coupés, artefacts « métalliques »).
Il ne retrouve pas l'original exact : c'est pourquoi la restauration est une OPTION, écoutable en A/B.

Sécurité : le fichier de poids officiel est un « pickle » qui référence une classe tierce (omegaconf).
Il n'est jamais chargé tel quel : on vérifie son empreinte SHA-256, on en extrait uniquement les tenseurs
avec un lecteur restreint (aucun code exécuté), puis on les enregistre au format safetensors, qui ne peut
contenir que des nombres. Seul ce fichier converti est ensuite utilisé.
"""
from __future__ import annotations

import hashlib
import os
import pickle
from pathlib import Path

import numpy as np

SR = 44100
REPO, FILENAME = "JusperLee/Apollo", "pytorch_model.bin"
WEIGHTS_SHA256 = "99d9af7f1ff20e63c393035513a655392818d66b4d7fc23d658175c1f15e8d76"
CREDIT = ("Restauration : Apollo (K. Li, Y. Luo — Tsinghua University / Tencent AI Lab), "
          "licence CC BY-SA 4.0 — github.com/JusperLee/Apollo")

_MODEL = {}


def model_path() -> Path:
    embarque = Path(__file__).resolve().parent.parent.parent / "modeles" / "apollo.safetensors"
    if embarque.exists():               # modèle fourni par l'installateur hors ligne
        return embarque
    base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "AmeliorateurMP3" / "modeles"
    base.mkdir(parents=True, exist_ok=True)
    return base / "apollo.safetensors"


def available() -> bool:
    return model_path().exists()


# ---------------------------------------------------------------- lecture restreinte du pickle
class _Inert:
    """Remplace tout objet non autorisé (ex. configuration omegaconf) : n'exécute rien."""

    def __init__(self, *args, **kwargs):
        pass

    def __setstate__(self, state):
        self._state = state


_ALLOWED = {
    ("collections", "OrderedDict"),
    ("torch._utils", "_rebuild_tensor_v2"),
    ("torch._utils", "_rebuild_parameter"),
    ("torch", "Size"),
    ("builtins", "dict"), ("builtins", "list"), ("builtins", "tuple"), ("builtins", "set"),
}
_STORAGES = {"FloatStorage", "HalfStorage", "BFloat16Storage", "DoubleStorage", "LongStorage", "IntStorage",
             "ShortStorage", "CharStorage", "ByteStorage", "BoolStorage"}


class _RestrictedUnpickler(pickle.Unpickler):
    def find_class(self, module, name):
        if (module, name) in _ALLOWED or (module == "torch" and name in _STORAGES):
            return super().find_class(module, name)
        return _Inert


class _SafePickle:
    Unpickler = _RestrictedUnpickler
    __name__ = "pickle_restreint"

    @staticmethod
    def load(f, **kw):
        return _RestrictedUnpickler(f, **kw).load()


def ensure_weights(status=lambda m: None) -> Path:
    """Télécharge (une fois) et convertit les poids en safetensors. Retourne le chemin du fichier sûr."""
    out = model_path()
    if out.exists():
        return out
    import torch
    from huggingface_hub import hf_hub_download
    from safetensors.torch import save_file
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    status("Téléchargement du modèle de restauration Apollo (66 Mo, une seule fois)…")
    try:
        src = hf_hub_download(repo_id=REPO, filename=FILENAME)
    except Exception as exc:
        raise RuntimeError("téléchargement du modèle impossible (connexion Internet ?)") from exc
    h = hashlib.sha256()
    with open(src, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    if h.hexdigest() != WEIGHTS_SHA256:
        raise RuntimeError("Le fichier du modèle Apollo ne correspond pas à la version vérifiée : "
                           "il a pu être modifié. Restauration désactivée par sécurité.")
    status("Vérification et conversion sécurisée du modèle…")
    conf = torch.load(src, map_location="cpu", weights_only=False, pickle_module=_SafePickle)
    sd = conf["state_dict"] if isinstance(conf, dict) and "state_dict" in conf else conf
    tensors = {k: v.detach().contiguous().clone() for k, v in sd.items() if isinstance(v, torch.Tensor)}
    if len(tensors) < 100:
        raise RuntimeError("Poids Apollo inattendus.")
    tmp = out.with_suffix(".tmp")
    save_file(tensors, str(tmp))
    os.replace(tmp, out)
    return out


def chunk_for(cle: str) -> tuple[float, float, float]:
    """(tranche, fondu, marge) en secondes selon le moteur : les cartes à peu de mémoire (intégrées, DirectML)
    travaillent par petites tranches ; la marge d'1 s de chaque côté garde des raccords propres."""
    return {"dml": (2.0, 0.5, 1.0), "xpu": (4.0, 1.0, 1.0)}.get(cle, (10.0, 1.0, 1.0))


def load_model(cle=None):
    """Modèle Apollo chargé sur le moteur demandé (clé : cuda, xpu, dml, cpu)."""
    from safetensors.torch import load_file

    from .. import ia
    from ..hardware import ai_device, configure_torch
    from .apollo_model import Apollo
    configure_torch()
    cle = cle or ai_device("restauration")
    if cle in _MODEL:
        return _MODEL[cle], cle
    model = Apollo(sr=SR, win=20, feature_dim=256, layer=6)
    model.load_state_dict(load_file(str(ensure_weights())), strict=True)
    model = model.to(ia.torch_device(cle)).eval()
    _MODEL.clear()
    _MODEL[cle] = model
    return model, cle


def restore(audio: np.ndarray, status=lambda m: None, chunk_s=None, overlap_s=None, pad_s=None,
            device=None) -> np.ndarray:
    """Restaure un signal (2, n) à 44,1 kHz. Traitement par tranches avec marges et fondus (méthode des auteurs)."""
    import torch

    from .. import ia
    ensure_weights(status)
    model, device = load_model(device)
    dc, do, dp = chunk_for(device)
    chunk_s = chunk_s or dc
    overlap_s = do if overlap_s is None else overlap_s
    pad_s = dp if pad_s is None else pad_s
    tdev = ia.torch_device(device)
    n = audio.shape[1]
    x = torch.from_numpy(np.ascontiguousarray(audio, dtype=np.float32)).unsqueeze(0)
    C, O, P = int(chunk_s * SR), int(overlap_s * SR), int(pad_s * SR)
    starts = [0]
    while starts[-1] + C < n:
        starts.append(starts[-1] + C - O)
    out = torch.zeros_like(x)
    wsum = torch.zeros((1, 1, n))
    status_every = max(1, len(starts) // 20)
    where = "carte graphique" if ia.is_gpu(device) else "processeur"
    hint = "" if device == "cuda" else f" — environ {max(1, round(n / SR * 2.2 / 60))} min au total"
    try:
        with torch.inference_mode():
            for k, s in enumerate(starts):
                if k % status_every == 0:
                    status(f"Restauration IA (Apollo) sur {where} : {100 * k // len(starts)} %{hint}")
                e = min(s + C, n)
                ps = max(0, s - P)
                if e == n:
                    ps = max(0, n - (C + 2 * P))
                seg = x[..., ps:ps + C + 2 * P]
                y = model(seg.to(tdev)).float().cpu()
                vs = s - ps
                piece = y[..., vs:vs + (e - s)]
                w = torch.ones(e - s)
                f = min(O, e - s)
                if f and k > 0:
                    w[:f] = torch.linspace(0, 1, f)
                if f and k < len(starts) - 1:
                    w[-f:] = torch.minimum(w[-f:], torch.linspace(1, 0, f))
                out[..., s:e] += piece * w
                wsum[..., s:e] += w
    except Exception as exc:
        if device == "cpu":
            raise
        # mémoire graphique insuffisante ou erreur de la carte : on termine sur le processeur (même résultat)
        import traceback
        traceback.print_exc()
        _free(device)
        _MODEL.clear()
        status(f"La carte graphique n'a pas pu terminer ({type(exc).__name__}) : restauration sur le processeur…")
        return restore(audio, status, device="cpu")
    _free(device)                         # libère la mémoire graphique pour la séparation qui suit
    y = (out / wsum.clamp_min(1e-6)).squeeze(0).numpy().astype(np.float32)
    return y


def _free(cle):
    try:
        import torch
        if cle == "cuda":
            torch.cuda.empty_cache()
        elif cle == "xpu":
            torch.xpu.empty_cache()
    except Exception:
        pass
