"""Améliorateur MP3.

Modèles d'IA embarqués : si l'installateur hors ligne a déposé les modèles dans <application>/modeles, ils sont
utilisés depuis ce dossier et l'application ne contacte jamais Internet pour les charger.
"""
import os
from pathlib import Path

VERSION = "1.0.0"                           # à augmenter à chaque publication (étiquette GitHub « v1.0.0 »)
DEPOT = "mathd47-rgb/AmeliorateurMP3"        # page GitHub où sont publiées les nouvelles versions

ROOT = Path(__file__).resolve().parent.parent
MODELES = ROOT / "modeles"

_hf = MODELES / "hf"
if (_hf / "hub").is_dir():
    os.environ.setdefault("HF_HOME", str(_hf))
    os.environ.setdefault("HF_HUB_OFFLINE", "1")        # tout est sur le disque : aucun accès réseau
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
