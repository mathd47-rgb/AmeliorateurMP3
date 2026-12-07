"""Moteur du Studio : mixage des pistes avec effets de voix, mastering, lecture et enregistrement."""
from __future__ import annotations

import copy
import threading
from collections import deque

import numpy as np
import sounddevice as sd

from ..player import BLOCK, open_output
from . import mastering as MS
from .model import SR, Project, db
from .voice import FX_DEFAULT, TrackFX

TAIL = 3 * SR    # traîne de réverb / écho ajoutée en fin d'export


class Mixer:
    """Mixe le projet bloc par bloc ; garde l'état des effets de chaque piste."""

    def __init__(self, project: Project):
        self.project = project
        self.fx: dict[int, TrackFX] = {}
        self.meters: dict[int, float] = {}

    def reset(self):
        self.fx.clear()

    def process(self, start: int, n: int) -> np.ndarray:
        pr = self.project
        out = np.zeros((2, n), np.float32)
        any_solo = any(t.solo for t in pr.tracks)
        alive = set()
        for t in pr.tracks:
            alive.add(t.id)
            if t.mute or (any_solo and not t.solo):
                self.meters[t.id] = 0.0
                continue
            x = pr.render(start, n, only={t.id}, apply_mix=False)
            fxp = getattr(t, "fx", None)
            if fxp and fxp != FX_DEFAULT:
                fx = self.fx.get(t.id)
                if fx is None:
                    fx = self.fx[t.id] = TrackFX()
                x = fx.process(x, fxp)
            ag = t.auto_gain(start, n)
            if ag is not None:
                x = x * ag[None, :]          # automatisation du volume (après les effets, comme un fader)
            g = db(t.gain_db)
            gl, gr = g * min(1.0, 1.0 - t.pan), g * min(1.0, 1.0 + t.pan)
            out[0] += x[0] * gl
            out[1] += x[1] * gr
            self.meters[t.id] = float(np.sqrt(np.mean(x ** 2)) * g) if x.size else 0.0
        for k in list(self.fx):
            if k not in alive:
                del self.fx[k]
        return out


def _render_track(project: Project, t, start: int, end: int) -> np.ndarray:
    """Une piste entière avec ses effets (état continu), gain et position stéréo appliqués."""
    fx = TrackFX() if t.fx and t.fx != FX_DEFAULT else None
    out = np.zeros((2, max(0, end - start)), np.float32)
    for i in range(start, end, 65536):
        n = min(65536, end - i)
        x = project.render(i, n, only={t.id}, apply_mix=False)
        if fx is not None:
            x = fx.process(x, t.fx)
        ag = t.auto_gain(i, n)
        if ag is not None:
            x = x * ag[None, :]
        out[:, i - start:i - start + n] = x
    g = db(t.gain_db)
    out[0] *= g * min(1.0, 1.0 - t.pan)
    out[1] *= g * min(1.0, 1.0 + t.pan)
    return out


def mixdown(project: Project, start=0, end=None, tail=True, status=lambda m: None, parallel=True) -> np.ndarray:
    """Rendu complet du projet (sans mastering), avec la traîne des effets.
    Les pistes sont calculées en parallèle sur plusieurs cœurs (résultat identique au calcul en série)."""
    end = project.duration() if end is None else end
    if tail:
        end += TAIL
    any_solo = any(t.solo for t in project.tracks)
    tracks = [t for t in project.tracks if not t.mute and (t.solo or not any_solo)]
    if parallel and len(tracks) >= 2:
        from ..hardware import executor
        futures = [executor().submit(_render_track, project, t, start, end) for t in tracks]
        stems = [f.result() for f in futures]
    else:
        stems = [_render_track(project, t, start, end) for t in tracks]
    y = np.sum(stems, axis=0).astype(np.float32) if stems else np.zeros((2, max(0, end - start)), np.float32)
    if tail and y.shape[1] > TAIL:
        # coupe le silence final de la traîne
        loud = np.where(np.max(np.abs(y[:, -TAIL:]), axis=0) > 1e-4)[0]
        keep = y.shape[1] - TAIL + (loud[-1] + 1 if len(loud) else 0)
        y = y[:, :keep]
    return y


def bounce_tracks(project: Project, track_ids, name="Fusion"):
    """Fusionne des pistes en une seule, effets compris (ce qu'on entend)."""
    tracks = [t for t in project.tracks if t.id in track_ids and t.clips]
    if not tracks:
        return None
    start = min(c.pos for t in tracks for c in t.clips)
    end = max(c.end for t in tracks for c in t.clips)
    sub = Project()
    sub.sources = project.sources
    sub.tracks = [copy.deepcopy(t) for t in tracks]
    for t in sub.tracks:
        t.mute = t.solo = False
    audio = mixdown(sub, start, end, tail=True)
    project.checkpoint()
    idx = min(project.tracks.index(t) for t in tracks)
    src = project.add_source(audio, name)
    from .model import Clip, Track
    new = Track(name, tracks[0].color)
    new.clips.append(Clip(source=src.id, start=0, length=src.length, pos=start, name=name))
    project.tracks = [t for t in project.tracks if t.id not in track_ids]
    project.tracks.insert(idx, new)
    project._changed()
    return new


class StudioPlayer:
    """Lecture temps réel du projet : mixage → mastering, écoute avant/après sans clic."""

    def __init__(self, project: Project, master_params: dict):
        self.project = project
        self.mixer = Mixer(project)
        self.master_params = master_params
        self.master = MS.Master(master_params)
        self.stream = None
        self.pos = 0
        self.playing = False
        self.after = True              # True = avec mastering
        self.before_gain = 1.0          # écoute « avant » au même volume perçu
        self._last_after = True
        self.lock = threading.Lock()
        self.history: deque = deque(maxlen=48)
        self.error = None
        self.loop = None                # (début, fin) en échantillons, ou None
        self.recorder: Recorder | None = None

    def ensure_stream(self):
        if self.stream is None:
            self.stream = open_output(self._callback)

    def _callback_ref(self):
        return self._callback

    def release(self):
        self.playing = False
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
            self.stream = None

    def _callback(self, outdata, frames, time, status):
        import time as _t
        self.last_cb = _t.perf_counter()
        outdata.fill(0)
        if not self.playing:
            return
        try:
            with self.lock:
                i = self.pos
                raw = self.mixer.process(i, frames)
                mastered = self.master.process(raw)
                want = self.after
                before = raw * self.before_gain
                if want != self._last_after:
                    ramp = np.linspace(0, 1, frames, dtype=np.float32)
                    y = mastered * ramp + before * (1 - ramp) if want else before * ramp + mastered * (1 - ramp)
                    self._last_after = want
                else:
                    y = mastered if want else before
                outdata[:] = y.T
                self.pos = i + frames
                self.history.append((self.pos, y, dict(self.mixer.meters)))
                if self.loop and self.pos >= self.loop[1]:
                    self.pos = self.loop[0]
                    self.master.reset()
                elif not self.loop and not self.recorder and self.pos > self.project.duration() + TAIL:
                    self.playing = False
        except Exception as exc:
            self.error = exc
            self.playing = False

    def audible_pos(self) -> int:
        lat = 0.0
        if self.stream is not None:
            try:
                lat = float(self.stream.latency)
            except Exception:
                pass
        return max(0, int(self.pos - (lat * SR if self.playing else 0)))

    def visual_frame(self):
        if not self.playing:
            return None
        target = self.audible_pos()
        try:
            hist = list(self.history)
        except RuntimeError:
            return None
        best = None
        for e in hist:
            if e[0] <= target + BLOCK:
                best = e
            else:
                break
        return (best[1], best[2]) if best else None

    def play(self):
        import time as _t
        self.ensure_stream()
        self.last_cb = _t.perf_counter()
        self.playing = True

    def pause(self):
        self.playing = False

    def seek(self, sample: int):
        with self.lock:
            self.pos = max(0, int(sample))
            self.history.clear()
            self.mixer.reset()
            self.master.reset()

    def close(self):
        self.playing = False
        if self.recorder:
            self.recorder.stop()
        if self.stream is not None:
            self.stream.stop()
            self.stream.close()
            self.stream = None


class Recorder:
    """Enregistrement au micro (mono → stéréo), calé sur ce que l'utilisateur entend."""

    def __init__(self):
        self.chunks = []
        self.stream = None
        self.level = 0.0
        self.in_latency = 0.0

    @staticmethod
    def available() -> bool:
        try:
            return sd.query_devices(kind="input") is not None
        except Exception:
            return False

    def start(self):
        self.chunks = []

        def cb(indata, frames, time, status):
            self.chunks.append(indata[:, 0].copy())
            self.level = float(np.sqrt(np.mean(indata[:, 0] ** 2)))
        self.stream = sd.InputStream(samplerate=SR, channels=1, dtype="float32", blocksize=1024, callback=cb)
        self.stream.start()
        self.in_latency = float(self.stream.latency)

    def stop(self) -> np.ndarray:
        if self.stream is not None:
            self.stream.stop()
            self.stream.close()
            self.stream = None
        x = np.concatenate(self.chunks) if self.chunks else np.zeros(0, np.float32)
        drop = int(self.in_latency * SR)          # compense le retard du micro
        x = x[drop:] if len(x) > drop else x
        return np.stack([x, x]).astype(np.float32)
