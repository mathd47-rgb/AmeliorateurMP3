"""Modèle du projet Studio : sources audio, pistes, clips, édition et annulation.

Toutes les positions sont en échantillons (44,1 kHz). L'audio des sources n'est jamais
modifié : un clip est une « fenêtre » sur une source (début, longueur), placée sur la
ligne de temps. Annuler/rétablir ne copie donc que la structure, pas l'audio.
"""
from __future__ import annotations

import copy
import itertools
from dataclasses import dataclass, field

import numpy as np

from .voice import FX_DEFAULT

SR = 44100
MIN_LEN = int(0.02 * SR)
PEAK_LEVELS = (256, 2048, 16384)   # résolutions de la forme d'onde (échantillons par point)

TRACK_COLORS = ["#8b5cf6", "#22d3ee", "#f472b6", "#4ade80", "#fb923c", "#facc15", "#38bdf8", "#a78bfa"]

_ids = itertools.count(1)


def db(x: float) -> float:
    return float(10 ** (x / 20))


def stretch_audio(audio: np.ndarray, speed: float = 1.0, semitones: float = 0.0) -> np.ndarray:
    """Tempo et hauteur indépendants, haute qualité (Rubber Band, formants préservés pour les voix)."""
    from pedalboard import time_stretch
    return time_stretch(np.ascontiguousarray(audio, dtype=np.float32), SR, stretch_factor=float(speed),
                        pitch_shift_in_semitones=float(semitones), high_quality=True,
                        preserve_formants=True).astype(np.float32)


class Source:
    """Audio importé (fichier, son de la bibliothèque, enregistrement, fusion)."""

    def __init__(self, audio: np.ndarray, name: str):
        if audio.ndim == 1:
            audio = np.stack([audio, audio])
        self.id = next(_ids)
        self.name = name
        self.audio = np.ascontiguousarray(audio, dtype=np.float32)
        mono = np.abs(self.audio).max(axis=0)
        self.peaks = {}
        for step in PEAK_LEVELS:
            n = len(mono) // step + 1
            pad = np.zeros(n * step, np.float32)
            pad[:len(mono)] = mono
            self.peaks[step] = pad.reshape(n, step).max(axis=1)

    @property
    def length(self) -> int:
        return self.audio.shape[1]


@dataclass
class Clip:
    source: int
    start: int          # début dans la source
    length: int
    pos: int            # position sur la ligne de temps
    name: str = ""
    gain_db: float = 0.0
    fade_in: int = 0
    fade_out: int = 0
    id: int = field(default_factory=lambda: next(_ids))

    @property
    def end(self) -> int:
        return self.pos + self.length


@dataclass
class Track:
    name: str
    color: str
    clips: list = field(default_factory=list)
    gain_db: float = 0.0
    pan: float = 0.0
    mute: bool = False
    solo: bool = False
    fx: dict = field(default_factory=lambda: dict(FX_DEFAULT))   # effets de voix en direct
    auto: list = field(default_factory=list)      # automatisation du volume : [(position, dB relatif)]
    auto_on: bool = False                          # courbe affichée et modifiable sur la ligne de temps
    id: int = field(default_factory=lambda: next(_ids))

    def auto_gain(self, start: int, n: int):
        """Gain (linéaire) de l'automatisation sur [start, start+n), ou None s'il n'y en a pas."""
        if not self.auto:
            return None
        pts = sorted(self.auto)
        t = np.arange(start, start + n, dtype=np.float64)
        dbs = np.interp(t, [p for p, _ in pts], [d for _, d in pts])
        return (10 ** (dbs / 20)).astype(np.float32)


class Project:
    def __init__(self):
        self.sources: dict[int, Source] = {}
        self.tracks: list[Track] = []
        self._undo: list = []
        self._redo: list = []
        self.version = 0          # incrémenté à chaque modification (pour rafraîchir l'affichage)
        self.bpm = 0.0            # tempo du projet (0 = pas de grille de tempo)
        self.snap_beats = True    # aimanter les morceaux sur les temps quand un tempo est défini

    # ------------------------------------------------------------ annulation
    def checkpoint(self):
        """À appeler AVANT une modification, pour pouvoir l'annuler."""
        self._undo.append(copy.deepcopy(self.tracks))
        self._undo = self._undo[-100:]
        self._redo.clear()

    def _changed(self):
        self.version += 1

    def can_undo(self):
        return bool(self._undo)

    def can_redo(self):
        return bool(self._redo)

    def undo(self):
        if self._undo:
            self._redo.append(copy.deepcopy(self.tracks))
            self.tracks = self._undo.pop()
            self._changed()

    def redo(self):
        if self._redo:
            self._undo.append(copy.deepcopy(self.tracks))
            self.tracks = self._redo.pop()
            self._changed()

    # ------------------------------------------------------------ accès
    def track(self, track_id) -> Track | None:
        return next((t for t in self.tracks if t.id == track_id), None)

    def find_clip(self, clip_id):
        for t in self.tracks:
            for c in t.clips:
                if c.id == clip_id:
                    return t, c
        return None, None

    def duration(self) -> int:
        return max((c.end for t in self.tracks for c in t.clips), default=0)

    def is_empty(self) -> bool:
        return not any(t.clips for t in self.tracks)

    # ------------------------------------------------------------ création
    def add_source(self, audio: np.ndarray, name: str) -> Source:
        src = Source(audio, name)
        self.sources[src.id] = src
        return src

    def add_track(self, name: str | None = None, undoable=True) -> Track:
        if undoable:
            self.checkpoint()
        t = Track(name or f"Piste {len(self.tracks) + 1}", TRACK_COLORS[len(self.tracks) % len(TRACK_COLORS)])
        self.tracks.append(t)
        self._changed()
        return t

    def add_clip(self, track: Track, source: Source, pos: int, name: str | None = None, undoable=True) -> Clip:
        if undoable:
            self.checkpoint()
        c = Clip(source=source.id, start=0, length=source.length, pos=max(0, int(pos)), name=name or source.name)
        track.clips.append(c)
        self._changed()
        return c

    def import_audio(self, audio, name, track: Track | None = None, pos: int | None = None) -> Clip:
        """Ajoute un audio : sur une nouvelle piste, ou à la suite de la piste donnée."""
        self.checkpoint()
        src = self.add_source(audio, name)
        if track is None:
            track = Track(name, TRACK_COLORS[len(self.tracks) % len(TRACK_COLORS)])
            self.tracks.append(track)
        if pos is None:
            pos = max((c.end for c in track.clips), default=0)
        return self.add_clip(track, src, pos, undoable=False)

    # ------------------------------------------------------------ édition
    def move_clip(self, clip_id, pos: int, track_id=None):
        t, c = self.find_clip(clip_id)
        if not c:
            return
        c.pos = max(0, int(pos))
        if track_id is not None and track_id != t.id:
            dest = self.track(track_id)
            if dest:
                t.clips.remove(c)
                dest.clips.append(c)
        self._changed()

    def trim_clip(self, clip_id, edge: str, time: int):
        """Raccourcit / rallonge un clip par la gauche ('left') ou la droite ('right')."""
        _, c = self.find_clip(clip_id)
        if not c:
            return
        src_len = self.sources[c.source].length
        time = int(time)
        if edge == "left":
            new_pos = min(max(time, c.pos - c.start, 0), c.end - MIN_LEN)
            delta = new_pos - c.pos
            c.start += delta
            c.length -= delta
            c.pos = new_pos
        else:
            new_end = max(min(time, c.pos + (src_len - c.start)), c.pos + MIN_LEN)
            c.length = new_end - c.pos
        c.fade_in = min(c.fade_in, c.length)
        c.fade_out = min(c.fade_out, c.length - c.fade_in)
        self._changed()

    def set_fade(self, clip_id, which: str, samples: int):
        _, c = self.find_clip(clip_id)
        if not c:
            return
        samples = int(max(0, samples))
        if which == "in":
            c.fade_in = min(samples, c.length - c.fade_out)
        else:
            c.fade_out = min(samples, c.length - c.fade_in)
        self._changed()

    def split_clip(self, clip_id, at: int, undoable=True):
        """Coupe un clip en deux à la position `at` (ligne de temps). Retourne le 2e morceau."""
        t, c = self.find_clip(clip_id)
        if not c or not (c.pos + MIN_LEN <= at <= c.end - MIN_LEN):
            return None
        if undoable:
            self.checkpoint()
        t, c = self.find_clip(clip_id)
        cut = int(at) - c.pos
        right = Clip(source=c.source, start=c.start + cut, length=c.length - cut, pos=int(at), name=c.name,
                     gain_db=c.gain_db, fade_in=0, fade_out=c.fade_out)
        c.length = cut
        c.fade_out = 0
        c.fade_in = min(c.fade_in, c.length)
        t.clips.append(right)
        self._changed()
        return right

    def split_at(self, at: int, track_id=None):
        """Coupe tous les clips sous la tête de lecture (ou ceux d'une piste)."""
        targets = [c.id for t in self.tracks if track_id in (None, t.id) for c in t.clips
                   if c.pos + MIN_LEN <= at <= c.end - MIN_LEN]
        if not targets:
            return 0
        self.checkpoint()
        for cid in targets:
            self.split_clip(cid, at, undoable=False)
        return len(targets)

    def delete_clip(self, clip_id):
        t, c = self.find_clip(clip_id)
        if c:
            self.checkpoint()
            t, c = self.find_clip(clip_id)
            t.clips.remove(c)
            self._changed()

    def duplicate_clip(self, clip_id):
        t, c = self.find_clip(clip_id)
        if not c:
            return None
        self.checkpoint()
        t, c = self.find_clip(clip_id)
        d = copy.copy(c)
        d.id = next(_ids)
        d.pos = c.end
        t.clips.append(d)
        self._changed()
        return d

    def set_clip_gain(self, clip_id, gain_db: float):
        _, c = self.find_clip(clip_id)
        if c:
            c.gain_db = float(gain_db)
            self._changed()

    def normalize_clip(self, clip_id, peak_db=-1.0):
        _, c = self.find_clip(clip_id)
        if not c:
            return
        seg = self.sources[c.source].audio[:, c.start:c.start + c.length]
        pk = float(np.max(np.abs(seg))) if seg.size else 0
        if pk > 1e-6:
            self.checkpoint()
            c.gain_db = 20 * np.log10(db(peak_db) / pk)
            self._changed()

    def beat_len(self) -> float:
        return 60.0 / self.bpm * SR if self.bpm > 0 else 0.0

    def stretch_clip(self, clip_id, speed: float = 1.0, semitones: float = 0.0):
        """Change le tempo (speed : 1,25 = 25 % plus rapide) et/ou la hauteur d'un morceau,
        indépendamment l'un de l'autre (haute qualité, Rubber Band). Annulable."""
        t, c = self.find_clip(clip_id)
        if not c or (abs(speed - 1) < 1e-6 and abs(semitones) < 1e-6):
            return None
        y = stretch_audio(self.sources[c.source].audio[:, c.start:c.start + c.length], speed, semitones)
        return self.replace_clip_audio(clip_id, y, speed, semitones)

    def replace_clip_audio(self, clip_id, y, speed=1.0, semitones=0.0, label=None):
        """Remplace l'audio d'un morceau par sa version transformée (annulable : l'original est gardé)."""
        self.checkpoint()
        t, c = self.find_clip(clip_id)
        if not c:
            return None
        tag = [label] if label else []
        if abs(speed - 1) > 1e-6:
            tag.append(f"{speed * 100:.0f} %")
        if abs(semitones) > 1e-6:
            tag.append(f"{semitones:+.0f} dt")
        src = self.add_source(y.astype(np.float32), f"{c.name} ({', '.join(tag)})" if tag else c.name)
        c.source, c.start, c.length = src.id, 0, src.length
        c.fade_in = min(int(c.fade_in / speed), c.length)
        c.fade_out = min(int(c.fade_out / speed), c.length - c.fade_in)
        self._changed()
        return c

    def delete_track(self, track_id):
        t = self.track(track_id)
        if t:
            self.checkpoint()
            self.tracks = [x for x in self.tracks if x.id != track_id]
            self._changed()

    def remove_range(self, a: int, b: int):
        """Supprime une plage de temps sur toutes les pistes et recolle la suite (raccourcir un morceau)."""
        a, b = int(min(a, b)), int(max(a, b))
        if b - a < MIN_LEN:
            return
        self.checkpoint()
        for t in self.tracks:
            for c in list(t.clips):
                if c.pos < a < c.end:
                    self.split_clip(c.id, a, undoable=False)
            for c in list(t.clips):
                if c.pos < b < c.end:
                    self.split_clip(c.id, b, undoable=False)
            t.clips = [c for c in t.clips if not (c.pos >= a and c.end <= b)]
            for c in t.clips:
                if c.pos >= b:
                    c.pos -= (b - a)
        self._changed()

    def merge_tracks(self, track_ids, name="Fusion") -> Track | None:
        """Fusionne plusieurs pistes (ou tous les clips d'une piste) en un seul clip audio."""
        tracks = [t for t in self.tracks if t.id in track_ids and t.clips]
        if not tracks:
            return None
        start = min(c.pos for t in tracks for c in t.clips)
        end = max(c.end for t in tracks for c in t.clips)
        audio = self.render(start, end - start, only=set(track_ids), apply_mix=True)
        self.checkpoint()
        idx = min(self.tracks.index(t) for t in tracks)
        src = self.add_source(audio, name)
        new = Track(name, tracks[0].color)
        new.clips.append(Clip(source=src.id, start=0, length=src.length, pos=start, name=name))
        self.tracks = [t for t in self.tracks if t.id not in track_ids]
        self.tracks.insert(idx, new)
        self._changed()
        return new

    # ------------------------------------------------------------ rendu
    def render(self, start: int, n: int, only=None, apply_mix=True) -> np.ndarray:
        """Mixe les pistes sur [start, start+n). `only` = ensemble d'id de pistes à inclure."""
        out = np.zeros((2, max(0, int(n))), np.float32)
        if n <= 0:
            return out
        end = start + n
        any_solo = only is None and any(t.solo for t in self.tracks)
        for t in self.tracks:
            if only is not None:
                if t.id not in only:
                    continue
            elif t.mute or (any_solo and not t.solo):
                continue
            if apply_mix:
                g = db(t.gain_db)
                gl, gr = g * min(1.0, 1.0 - t.pan), g * min(1.0, 1.0 + t.pan)
            else:
                gl = gr = 1.0
            for c in t.clips:
                a, b = max(start, c.pos), min(end, c.end)
                if a >= b:
                    continue
                src = self.sources[c.source].audio
                s0 = c.start + (a - c.pos)
                seg = src[:, s0:s0 + (b - a)]
                if seg.shape[1] < b - a:      # source plus courte (sécurité)
                    b = a + seg.shape[1]
                cg = db(c.gain_db)
                rel0, rel1 = a - c.pos, b - c.pos
                if (c.fade_in and rel0 < c.fade_in) or (c.fade_out and rel1 > c.length - c.fade_out):
                    idx = np.arange(rel0, rel1, dtype=np.float32)
                    env = np.ones(len(idx), np.float32)
                    if c.fade_in:
                        env *= np.clip(idx / c.fade_in, 0, 1)
                    if c.fade_out:
                        env *= np.clip((c.length - idx) / c.fade_out, 0, 1)
                    seg = seg * env
                out[0, a - start:b - start] += seg[0] * (cg * gl)
                out[1, a - start:b - start] += seg[1] * (cg * gr)
        return out
