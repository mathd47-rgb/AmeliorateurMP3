"""Passerelles de calcul pour l'IA : NVIDIA, AMD, Intel, toute carte DirectX 12, ou processeur.

Moteurs possibles (selon la version de PyTorch installée par l'installateur pour ce PC) :
  cuda : carte NVIDIA (CUDA) — ou carte AMD Radeon récente avec PyTorch-ROCm (même interface « cuda »)
  xpu  : carte Intel Arc / Core Ultra (PyTorch XPU)
  dml  : n'importe quelle carte DirectX 12 (AMD, Intel, NVIDIA) via DirectML — passerelle universelle
  cpu  : processeur (Intel ou AMD), toujours disponible

Principe de sûreté : une carte n'est utilisée que si elle a été QUALIFIÉE sur ce PC, c'est-à-dire si elle
produit le même son que le processeur (écart ≥ 60 dB, voir ia_qualif.py). Les cartes NVIDIA avec CUDA,
mesurées et éprouvées, sont acceptées d'office. En cas d'erreur pendant un calcul, on termine sur le processeur.
"""
from __future__ import annotations

from functools import lru_cache

LABELS = {"cuda": "NVIDIA (CUDA)", "rocm": "AMD (ROCm)", "xpu": "Intel (XPU)", "dml": "DirectML", "cpu": "processeur"}


@lru_cache(maxsize=1)
def backends() -> list[dict]:
    """Moteurs disponibles sur ce PC, du plus rapide au plus lent : [{cle, nom, carte, vram_go, famille}]."""
    out = []
    try:
        import torch
    except Exception:
        return [{"cle": "cpu", "famille": "cpu", "carte": "processeur", "vram_go": 0.0}]
    try:
        if torch.cuda.is_available():
            p = torch.cuda.get_device_properties(0)
            fam = "rocm" if getattr(torch.version, "hip", None) else "cuda"
            out.append({"cle": "cuda", "famille": fam, "carte": p.name, "vram_go": p.total_memory / 1024 ** 3})
    except Exception:
        pass
    try:
        if hasattr(torch, "xpu") and torch.xpu.is_available():
            p = torch.xpu.get_device_properties(0)
            out.append({"cle": "xpu", "famille": "xpu", "carte": p.name,
                        "vram_go": getattr(p, "total_memory", 0) / 1024 ** 3})
    except Exception:
        pass
    try:
        import torch_directml as dml
        names = [dml.device_name(i).strip("\x00 ") for i in range(dml.device_count())]
        best = _best_dml(names)
        if best is not None:
            out.append({"cle": "dml", "famille": "dml", "carte": names[best], "vram_go": 0.0, "index": best})
    except Exception:
        pass
    out.append({"cle": "cpu", "famille": "cpu", "carte": "processeur", "vram_go": 0.0})
    return out


def _best_dml(names):
    """Carte DirectML préférée : dédiée plutôt qu'intégrée, jamais le pilote d'affichage de base."""
    import os
    forced = os.environ.get("AMP3_DML_INDEX")          # pour les essais : imposer une carte précise
    if forced is not None and forced.isdigit() and int(forced) < len(names):
        return int(forced)
    scored = []
    for i, n in enumerate(names):
        low = n.lower()
        if "basic" in low or "microsoft" in low:
            continue
        integrated = any(k in low for k in ("graphics", "iris", "uhd", "780m", "760m", "680m", "vega"))
        scored.append((1 if integrated else 0, i))
    return min(scored)[1] if scored else None


def find(cle: str) -> dict | None:
    return next((b for b in backends() if b["cle"] == cle), None)


def torch_device(cle: str):
    """Objet « device » PyTorch pour un moteur."""
    import torch
    if cle == "dml":
        import torch_directml
        prepare_demucs()
        return torch_directml.device(find("dml")["index"])
    if cle in ("cuda", "xpu"):
        return torch.device(cle)
    return torch.device("cpu")


def is_gpu(cle) -> bool:
    return str(cle) not in ("cpu", "")


def label(b: dict) -> str:
    if b["cle"] == "cpu":
        return "processeur"
    return f"{b['carte']} — {LABELS[b['famille']]}"


# ---------------------------------------------------------------- qualification (mémorisée, par tâche)
TACHES = ("separation", "restauration")
VERDICTS = {"ok": "validée (même son, plus rapide)", "lent": "même son mais plus lente que le processeur",
            "echec": "résultat différent ou erreur", "": "pas encore testée"}


def _qual_key(b: dict, tache: str) -> str:
    import torch
    return f"ia/qualif/{b['famille']}/{b['carte']}/{torch.__version__}/{tache}"


def qualification(b: dict, tache: str) -> str:
    """'ok', 'lent', 'echec' ou '' (jamais testée). NVIDIA CUDA et processeur : acceptés d'office
    (mesurés par le programme de test : écart 67 à 71 dB, 5 à 10× plus rapide)."""
    if b["famille"] in ("cuda", "cpu"):
        return "ok"
    from .hardware import settings
    return str(settings().value(_qual_key(b, tache), ""))


def qualification_detail(b: dict, tache: str) -> str:
    from .hardware import settings
    return str(settings().value(_qual_key(b, tache) + "/detail", ""))


def qualify(b: dict, timeout=1200, status=lambda m: None) -> dict:
    """Qualifie un moteur (processus séparé) ; mémorise et retourne {tâche: verdict}."""
    import subprocess
    import sys
    from pathlib import Path

    from .hardware import settings
    root = Path(__file__).resolve().parent.parent
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        exe = exe.with_name("python.exe")
    status(f"Test de la carte {b['carte']} : même son que le processeur ? plus rapide ? (1 à 3 min)…")
    lines = []
    try:
        r = subprocess.run([str(exe), "-m", "app.ia_qualif", b["cle"]], cwd=str(root), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        lines = [ln for ln in r.stdout.splitlines() if ln.startswith("RESULTAT")]
    except subprocess.TimeoutExpired:
        pass
    out = {}
    s = settings()
    for tache in TACHES:
        line = next((ln for ln in lines if ln.split()[2:3] == [tache]), "")
        parts = line.split(maxsplit=7)
        verdict = parts[3] if len(parts) > 3 else "echec"
        if len(parts) >= 7 and parts[4] != "0":
            detail = f"écart {parts[4]} dB · carte {parts[5]} s · processeur {parts[6]} s"
        else:
            detail = parts[7] if len(parts) > 7 else "arrêt brutal du moteur pendant le test"
        s.setValue(_qual_key(b, tache), verdict)
        s.setValue(_qual_key(b, tache) + "/detail", detail)
        out[tache] = verdict
    return out


def best(tache: str = "separation") -> dict:
    """Moteur choisi automatiquement pour une tâche : le plus rapide parmi ceux validés, sinon le processeur."""
    for b in backends():
        if b["cle"] == "cpu":
            return b
        if b["famille"] in ("cuda", "rocm") and 0 < b["vram_go"] < 1.8:
            continue
        if qualification(b, tache) == "ok":
            return b
    return backends()[-1]


def pending() -> list[dict]:
    """Cartes présentes mais jamais testées (à qualifier une fois)."""
    return [b for b in backends() if b["famille"] not in ("cuda", "cpu")
            and any(qualification(b, t) == "" for t in TACHES)]


# ---------------------------------------------------------------- adaptation de Demucs aux cartes DirectML
_PATCHED = False


def prepare_demucs():
    """Demucs fait ses transformées de Fourier (nombres complexes) sur le processeur pour les Mac et Intel ;
    DirectML ne connaît pas non plus les nombres complexes : on étend ce mécanisme aux cartes DirectML.
    Sans effet sur les autres moteurs (le calcul est strictement identique)."""
    global _PATCHED
    if _PATCHED:
        return
    import demucs.htdemucs as HT
    import demucs.spec as SP

    def _needs_cpu(t):
        return t.device.type == "privateuseone"

    o_spectro, o_ispectro = SP.spectro, SP.ispectro

    def spectro(x, *a, **k):
        return o_spectro(x.cpu() if _needs_cpu(x) else x, *a, **k)

    def ispectro(z, *a, **k):
        return o_ispectro(z.cpu() if _needs_cpu(z) else z, *a, **k)

    SP.spectro, SP.ispectro = spectro, ispectro
    HT.spectro, HT.ispectro = spectro, ispectro
    o_mask, o_ispec = HT.HTDemucs._mask, HT.HTDemucs._ispec

    def _mask(self, z, m):
        self._amp3_dev = m.device if _needs_cpu(m) else None
        return o_mask(self, z, m.cpu() if self._amp3_dev is not None else m)

    def _ispec(self, z, length=None, scale=0):
        x = o_ispec(self, z, length, scale)
        d = getattr(self, "_amp3_dev", None)
        return x.to(d) if d is not None else x

    HT.HTDemucs._mask, HT.HTDemucs._ispec = _mask, _ispec
    _PATCHED = True
