"""Fichiers projet « .amp » : Studio (pistes, morceaux, effets), mastering et composition.

Le fichier est une archive ZIP :
    projet.json          structure (pistes, morceaux, réglages, composition)
    sources/<n>.flac     audio des morceaux, FLAC 24 bits (sans perte), avec facteur d'échelle
    batterie/<k>.flac    sons de batterie importés dans le Composer
L'écriture passe par un fichier temporaire remplacé d'un coup : une coupure de courant pendant
l'enregistrement ne peut pas abîmer le projet existant.
"""
from __future__ import annotations

import copy
import io
import json
import os
import zipfile
from pathlib import Path

import numpy as np
import soundfile as sf

from .studio import compose as C
from .studio.model import Clip, Project, Track

VERSION = 1
SR = 44100
EXT = ".amp"


def _audio_bytes(audio: np.ndarray) -> tuple[bytes, float]:
    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    scale = max(peak, 1.0) * 1.0001
    buf = io.BytesIO()
    sf.write(buf, (audio / scale).T, SR, format="FLAC", subtype="PCM_24")
    return buf.getvalue(), scale


# L'audio d'une source ne change jamais : son encodage FLAC est mis en cache et réutilisé
# (la sauvegarde automatique ne réencode que les nouveaux morceaux).
_ENCODED: dict = {}


def _encoded(sid: int, audio: np.ndarray) -> tuple[bytes, float]:
    key = (sid, id(audio), audio.shape)
    if key not in _ENCODED:
        _ENCODED[key] = _audio_bytes(audio)
    return _ENCODED[key]


def _prune_cache(keep_ids):
    for k in [k for k in _ENCODED if k[0] not in keep_ids]:
        del _ENCODED[k]


def _read_audio(data: bytes, scale: float) -> np.ndarray:
    a, _ = sf.read(io.BytesIO(data), dtype="float32", always_2d=True)
    return np.ascontiguousarray(a.T) * np.float32(scale)


# ---------------------------------------------------------------- composition
def _pattern_dict(p: C.Pattern, zf: zipfile.ZipFile | None):
    drums_sound = {}
    for k, v in p.drum_sound.items():
        if isinstance(v, str):
            drums_sound[k] = v
        else:
            if zf is not None:
                data, sc = _audio_bytes(v)
                zf.writestr(f"batterie/{k}.flac", data)
                drums_sound[k] = {"fichier": f"batterie/{k}.flac", "echelle": sc}

    def lane(l: C.Lane):
        return {"synth": l.synth, "notes": [list(map(int, n)) for n in l.notes], "params": l.params,
                "volume": l.volume, "reverb": l.reverb}
    return {"bpm": p.bpm, "swing": p.swing, "bars": p.bars, "key": p.key, "scale": p.scale,
            "drums": {k: v.astype(int).tolist() for k, v in p.drums.items()},
            "drum_sound": drums_sound, "drum_volume": p.drum_volume, "drum_bus": p.drum_bus,
            "bass": lane(p.bass), "lead": lane(p.lead)}


def _pattern_from(d: dict, zf: zipfile.ZipFile) -> C.Pattern:
    p = C.Pattern(bpm=d["bpm"], swing=d["swing"], bars=d["bars"], key=d["key"], scale=d["scale"])
    for k, v in d["drums"].items():
        p.drums[k] = np.array(v, dtype=np.int8)
    for k, v in d["drum_sound"].items():
        p.drum_sound[k] = v if isinstance(v, str) else _read_audio(zf.read(v["fichier"]), v["echelle"])
    p.drum_volume.update(d.get("drum_volume", {}))
    p.drum_bus = d.get("drum_bus", 0.0)
    for name in ("bass", "lead"):
        ld = d[name]
        setattr(p, name, C.Lane(ld["synth"], notes=[tuple(n) for n in ld["notes"]], params=ld["params"],
                                volume=ld["volume"], reverb=ld["reverb"]))
    return p


# ---------------------------------------------------------------- projet complet
def save(path, project: Project, master: dict, pattern: C.Pattern | None) -> Path:
    path = Path(path)
    if path.suffix.lower() != EXT:
        path = path.with_suffix(EXT)
    tmp = path.with_name(path.name + ".tmp")
    used = {c.source for t in project.tracks for c in t.clips}
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_STORED) as zf:
        sources = []
        for sid in sorted(used):
            src = project.sources[sid]
            data, sc = _encoded(sid, src.audio)
            fname = f"sources/{sid}.flac"
            zf.writestr(fname, data)
            sources.append({"id": sid, "nom": src.name, "fichier": fname, "echelle": sc})
        tracks = []
        for t in project.tracks:
            tracks.append({"nom": t.name, "couleur": t.color, "gain_db": t.gain_db, "pan": t.pan,
                           "mute": t.mute, "solo": t.solo, "fx": t.fx,
                           "automation": [[int(p), float(d)] for p, d in t.auto], "automation_visible": t.auto_on,
                           "morceaux": [{"source": c.source, "debut": c.start, "longueur": c.length, "pos": c.pos,
                                         "nom": c.name, "gain_db": c.gain_db, "fondu_entree": c.fade_in,
                                         "fondu_sortie": c.fade_out} for c in t.clips]})
        doc = {"application": "Améliorateur MP3", "version": VERSION, "sources": sources, "pistes": tracks,
               "tempo": project.bpm, "aimant": project.snap_beats,
               "mastering": master, "composition": _pattern_dict(pattern, zf) if pattern is not None else None}
        zf.writestr("projet.json", json.dumps(doc, ensure_ascii=False, indent=1))
    os.replace(tmp, path)
    _prune_cache(set(project.sources))
    return path


def load(path):
    """Retourne (Project, réglages de mastering, Pattern ou None)."""
    with zipfile.ZipFile(path) as zf:
        doc = json.loads(zf.read("projet.json").decode("utf-8"))
        if doc.get("version", 0) > VERSION:
            raise RuntimeError("Ce projet a été créé avec une version plus récente de l'application.")
        pr = Project()
        pr.bpm = float(doc.get("tempo", 0.0))
        pr.snap_beats = bool(doc.get("aimant", True))
        remap = {}
        for s in doc["sources"]:
            src = pr.add_source(_read_audio(zf.read(s["fichier"]), s["echelle"]), s["nom"])
            remap[s["id"]] = src.id
        for td in doc["pistes"]:
            t = Track(td["nom"], td["couleur"], gain_db=td["gain_db"], pan=td["pan"], mute=td["mute"],
                      solo=td["solo"])
            t.fx = dict(t.fx, **td.get("fx", {}))
            t.auto = [(int(p), float(d)) for p, d in td.get("automation", [])]
            t.auto_on = bool(td.get("automation_visible", False))
            for cd in td["morceaux"]:
                t.clips.append(Clip(source=remap[cd["source"]], start=cd["debut"], length=cd["longueur"],
                                    pos=cd["pos"], name=cd["nom"], gain_db=cd["gain_db"],
                                    fade_in=cd["fondu_entree"], fade_out=cd["fondu_sortie"]))
            pr.tracks.append(t)
        pattern = _pattern_from(doc["composition"], zf) if doc.get("composition") else None
        master = copy.deepcopy(doc.get("mastering") or {})
    return pr, master, pattern


def autosave_path() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "AmeliorateurMP3"
    base.mkdir(parents=True, exist_ok=True)
    return base / ("sauvegarde_auto" + EXT)


def session_lock() -> Path:
    return autosave_path().with_name("session_en_cours.lock")


def process_alive(pid: int) -> bool:
    """Vrai si le processus Windows `pid` tourne encore."""
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x1000, False, int(pid))          # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
        k32.CloseHandle(h)
        return bool(ok) and code.value == 259                  # STILL_ACTIVE
    except Exception:
        return False


def lock_owner() -> int:
    """Numéro du processus qui a écrit le marqueur de session (0 si illisible)."""
    try:
        return int(session_lock().read_text(encoding="utf-8").strip().split()[0])
    except Exception:
        return 0
