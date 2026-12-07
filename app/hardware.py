"""Détection du matériel et choix automatique GPU / CPU, qualité des animations, sortie audio.

L'application est partagée : chaque PC est différent. Au démarrage on détecte ce qui est
disponible ; l'utilisateur peut forcer un choix dans ⚙ Paramètres (enregistré avec QSettings).
"""
from __future__ import annotations

import os
import platform
from functools import lru_cache

from PySide6.QtCore import QSettings

ORG, APP = "AmeliorateurMP3", "app"


def settings() -> QSettings:
    return QSettings(ORG, APP)


def get(key, default):
    v = settings().value(key, default)
    if isinstance(default, bool) and isinstance(v, str):
        return v.lower() in ("true", "1", "yes")      # le registre Windows renvoie « true »/« false »
    return type(default)(v) if v is not None and not isinstance(default, str) else (v or default)


def set_(key, value):
    settings().setValue(key, value)


@lru_cache(maxsize=1)
def info() -> dict:
    """Description du matériel (mise en cache : la détection de PyTorch prend ~1 s)."""
    d = {
        "cpu": platform.processor() or "processeur",
        "coeurs": os.cpu_count() or 4,
        "gpu": None, "vram_go": 0.0, "cuda": False, "torch": "",
    }
    try:
        import ctypes
        import ctypes.wintypes as wt

        class MEMSTAT(ctypes.Structure):
            _fields_ = [("dwLength", wt.DWORD), ("dwMemoryLoad", wt.DWORD), ("ullTotalPhys", ctypes.c_ulonglong),
                        ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong),
                        ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                        ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        m = MEMSTAT()
        m.dwLength = ctypes.sizeof(m)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        d["ram_go"] = m.ullTotalPhys / 1024 ** 3
    except Exception:
        d["ram_go"] = 0.0
    try:
        import torch

        from . import ia
        d["torch"] = torch.__version__
        gpus = [b for b in ia.backends() if b["cle"] != "cpu"]
        if gpus:
            g = gpus[0]
            d.update(gpu=g["carte"], vram_go=g["vram_go"], cuda=g["cle"] == "cuda", famille=g["famille"])
    except Exception:
        pass
    return d


@lru_cache(maxsize=1)
def physical_cores() -> int:
    """Nombre de cœurs physiques (l'hyper-threading double le compte logique sans doubler la puissance)."""
    try:
        import ctypes
        import ctypes.wintypes as wt

        class SLPI(ctypes.Structure):
            _fields_ = [("mask", ctypes.c_size_t), ("rel", ctypes.c_int), ("_pad", ctypes.c_int),
                        ("u", ctypes.c_ulonglong * 2)]
        k32 = ctypes.windll.kernel32
        size = wt.DWORD(0)
        k32.GetLogicalProcessorInformation(None, ctypes.byref(size))
        n = size.value // ctypes.sizeof(SLPI)
        buf = (SLPI * n)()
        if k32.GetLogicalProcessorInformation(buf, ctypes.byref(size)):
            cores = sum(1 for x in buf if x.rel == 0)
            if cores:
                return cores
    except Exception:
        pass
    return max(1, (os.cpu_count() or 2) // 2)


@lru_cache(maxsize=1)
def total_ram_gb() -> float:
    try:
        import ctypes
        import ctypes.wintypes as wt

        class MEMSTAT(ctypes.Structure):
            _fields_ = [("dwLength", wt.DWORD), ("dwMemoryLoad", wt.DWORD), ("ullTotalPhys", ctypes.c_ulonglong),
                        ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong),
                        ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                        ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        m = MEMSTAT()
        m.dwLength = ctypes.sizeof(m)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return m.ullTotalPhys / 1024 ** 3
    except Exception:
        return 0.0


@lru_cache(maxsize=1)
def profile() -> dict:
    """Profil du poste (cœurs physiques, mémoire), utilisé pour adapter le son et le parallélisme.
    Instantané : n'interroge pas la carte graphique (ce qui chargerait PyTorch au démarrage)."""
    cores = physical_cores()
    ram = total_ram_gb()
    if cores >= 6 and ram >= 15:
        level = "Puissant"
    elif cores >= 4 and ram >= 7.5:
        level = "Standard"
    else:
        level = "Modeste"
    return {
        "niveau": level,
        "coeurs": cores,
        "threads": os.cpu_count() or cores,
        "workers": max(1, min(8, cores - 1)),              # calculs parallèles (un cœur reste libre)
        "bloc_audio": {"Puissant": 2048, "Standard": 4096, "Modeste": 8192}[level],
    }


_EXECUTOR = None


def executor():
    """Réserve de fils de calcul partagée (les traitements audio libèrent le verrou de Python :
    ils s'exécutent vraiment en parallèle sur plusieurs cœurs)."""
    global _EXECUTOR
    if _EXECUTOR is None:
        from concurrent.futures import ThreadPoolExecutor
        _EXECUTOR = ThreadPoolExecutor(max_workers=profile()["workers"], thread_name_prefix="calcul")
    return _EXECUTOR


def audio_block() -> int:
    v = settings().value("audio/bloc", 0, type=int)
    return v if v in (1024, 2048, 4096, 8192) else profile()["bloc_audio"]


# Pilote audio : "auto" (WASAPI partagé), "exclusif" (WASAPI bit-perfect), "mme" (compatibilité)
AUDIO_MODES = {"auto": "Automatique — WASAPI, faible latence (recommandé)",
               "exclusif": "Bit-perfect — WASAPI exclusif (Hi-Fi : aucun traitement par Windows)",
               "mme": "Compatibilité — MME (anciens pilotes)"}


def audio_mode() -> str:
    v = settings().value("audio/mode", "auto")
    return v if v in AUDIO_MODES else "auto"


def available_ram_gb() -> float:
    """Mémoire vive libre en ce moment (Go), 0 si inconnue."""
    try:
        import ctypes
        import ctypes.wintypes as wt

        class MEMSTAT(ctypes.Structure):
            _fields_ = [("dwLength", wt.DWORD), ("dwMemoryLoad", wt.DWORD), ("ullTotalPhys", ctypes.c_ulonglong),
                        ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong),
                        ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                        ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        m = MEMSTAT()
        m.dwLength = ctypes.sizeof(m)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return m.ullAvailPhys / 1024 ** 3
    except Exception:
        return 0.0


def ai_device(tache: str = "separation") -> str:
    """Moteur de calcul pour une tâche IA : 'cuda' (NVIDIA ou AMD ROCm), 'xpu' (Intel), 'dml' (DirectML) ou 'cpu'.
    Réglage « auto » : le plus rapide parmi les moteurs qualifiés sur ce PC (voir ia.py)."""
    from . import ia
    choice = get("calcul", "auto")
    if choice == "cpu":
        return "cpu"
    if choice in ("cuda", "xpu", "dml"):
        b = ia.find(choice)                 # choix manuel : respecté s'il est présent et donne le même son
        if b and ia.qualification(b, tache) in ("ok", "lent"):
            return choice
    if choice == "gpu":                     # ancien réglage « carte NVIDIA »
        b = ia.find("cuda")
        if b:
            return "cuda"
    return ia.best(tache)["cle"]


def configure_torch():
    """Processeur : un fil par cœur physique (au-delà, l'hyper-threading ralentit les calculs lourds) ;
    bibliothèques mathématiques d'Intel (oneDNN / MKL) actives sur tous les processeurs x86 (Intel et AMD).
    Carte graphique NVIDIA : sélection automatique des algorithmes les plus rapides pour cette carte."""
    try:
        import torch
        torch.set_num_threads(physical_cores())
        torch.backends.mkldnn.enabled = True
        if "cuda" in (ai_device("separation"), ai_device("restauration")):
            torch.backends.cudnn.benchmark = True
    except Exception:
        pass


def device_label(tache: str = "separation") -> str:
    from . import ia
    cle = ai_device(tache)
    if cle == "cpu":
        return f"processeur ({physical_cores()} cœurs)"
    b = ia.find(cle)
    return f"carte graphique {ia.label(b)}" if b else "carte graphique"


def separation_quality() -> str:
    """'max' (plusieurs passages, meilleure séparation) ou 'standard'.
    Par défaut : maximale sur carte graphique (rapide), standard sur processeur (sinon trop long)."""
    q = settings().value("separation", "auto")
    if q in ("max", "standard"):
        return q
    return "max" if ai_device() in ("cuda", "xpu") else "standard"


# Animations : 2 = complètes, 1 = réduites, 0 = désactivées
ANIM_CHOICES = {"auto": "Automatique (s'adapte au PC)", "2": "Complètes", "1": "Réduites (PC modeste)",
                "0": "Désactivées"}


def anim_setting() -> str:
    return str(get("animations", "auto"))


def output_device():
    """Index de la sortie audio choisie, ou None pour la sortie par défaut de Windows."""
    v = settings().value("sortie_audio", None)
    try:
        return int(v) if v not in (None, "", "default") else None
    except (TypeError, ValueError):
        return None
