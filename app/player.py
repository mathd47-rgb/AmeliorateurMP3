"""Lecture temps réel avec bascule A/B (original / amélioré) sans clic,
et images « visuelles » synchronisées avec ce qu'on entend (pour les animations)."""
from __future__ import annotations

import threading
from collections import deque

import numpy as np
import sounddevice as sd

from .engine import SR, Engine

def _block():
    from .hardware import audio_block
    return audio_block()


# Taille des blocs audio adaptée au poste : 2048 (≈ 46 ms) sur un PC puissant, 8192 sur un PC modeste
BLOCK = _block()
OUTPUT_INFO = {"api": "", "mode": "", "latence_ms": 0.0, "peripherique": ""}


def _wasapi_index():
    for i, h in enumerate(sd.query_hostapis()):
        if "WASAPI" in h["name"]:
            return i
    return None


def open_output(callback):
    """Ouvre la meilleure sortie disponible selon les Paramètres :
    WASAPI exclusif (bit-perfect) → WASAPI partagé (faible latence) → MME (compatibilité)."""
    from .hardware import audio_mode, output_device
    mode = audio_mode()
    dev = output_device()
    wapi = _wasapi_index()
    attempts = []
    if mode != "mme" and wapi is not None:
        wdev = dev if dev is not None and sd.query_devices(dev)["hostapi"] == wapi else \
            sd.query_hostapis(wapi)["default_output_device"]
        if wdev is not None and wdev >= 0:
            if mode == "exclusif":
                attempts.append((wdev, sd.WasapiSettings(exclusive=True), "WASAPI", "exclusif (bit-perfect)"))
            attempts.append((wdev, sd.WasapiSettings(exclusive=False, auto_convert=True), "WASAPI", "partagé"))
    mme_dev = dev if dev is not None and (wapi is None or sd.query_devices(dev)["hostapi"] != wapi) else None
    attempts += [(mme_dev, None, "MME", "compatibilité"), (None, None, "MME", "compatibilité")]
    last = None
    for d, extra, api, label in attempts:
        try:
            stream = sd.OutputStream(samplerate=SR, channels=2, dtype="float32", blocksize=BLOCK,
                                     latency="low" if extra is not None else "high", callback=callback,
                                     device=d, extra_settings=extra)
            stream.start()
            OUTPUT_INFO.update(api=api, mode=label, latence_ms=float(stream.latency) * 1000,
                               peripherique=sd.query_devices(stream.device)["name"])
            return stream
        except Exception as exc:       # pilote occupé, format refusé… : on essaie le suivant
            last = exc
    raise last


def watchdog(player) -> bool:
    """Si la sortie ne répond plus (casque débranché, accès exclusif pris par une autre application…),
    on la rouvre. Retourne True si une réouverture a eu lieu."""
    import time as _t
    st = getattr(player, "stream", None)
    if not getattr(player, "playing", False) or st is None:
        return False
    if _t.perf_counter() - getattr(player, "last_cb", _t.perf_counter()) < 1.5:
        return False
    try:
        st.close()
    except Exception:
        pass
    try:
        player.stream = open_output(player._callback_ref())
        player.last_cb = _t.perf_counter()
        return True
    except Exception:
        player.stream = None
        return False


class Player:
    def __init__(self):
        self.stream = None
        self.original = None
        self.stems = None
        self.engine: Engine | None = None
        self.pos = 0
        self.length = 0
        self.playing = False
        self.mode_b = True       # True = amélioré, False = original
        self._last_b = True
        self._lock = threading.Lock()
        self.error = None
        self.xruns = 0
        self.max_cb_ms = 0.0
        # (position de fin, bloc de sortie (2,n), niveaux des instruments)
        self.history: deque = deque(maxlen=48)

    def load(self, original, stems, params):
        self.stop()
        with self._lock:
            self.original = original
            self.stems = stems
            self.length = min(original.shape[1], next(iter(stems.values())).shape[1])
            self.engine = Engine(list(stems), params)
            self.pos = 0
            self.history.clear()
        if self.stream is None:
            self.stream = open_output(self._callback)

    def _callback_ref(self):
        return self._callback

    def _callback(self, outdata, frames, time, status):
        import time as _t
        self.last_cb = _t.perf_counter()
        if status.output_underflow and self.playing:
            self.xruns += 1   # la carte son a manqué de données : coupure audible
        outdata.fill(0)
        if not self.playing or self.engine is None:
            return
        try:
            with self._lock:
                i = self.pos
                j = min(i + frames, self.length)
                if i >= j:
                    self.playing = False
                    return
                # Le moteur tourne toujours, même en écoutant l'original : la bascule est instantanée.
                b = self.engine.process({k: v[:, i:j] for k, v in self.stems.items()})
                a = self.original[:, i:j] * self.engine.params.get("a_gain", 1.0)
                n = j - i
                want_b = self.mode_b
                if want_b != self._last_b:
                    ramp = np.linspace(0.0, 1.0, n, dtype=np.float32)
                    y = (b * ramp + a * (1 - ramp)) if want_b else (a * ramp + b * (1 - ramp))
                    self._last_b = want_b
                else:
                    y = b if want_b else a
                outdata[:n] = y.T
                self.pos = j
                self.history.append((j, y, dict(self.engine.meters)))
        except Exception as exc:  # ne jamais planter le flux audio
            self.error = exc
            self.playing = False

    def audible_pos(self) -> int:
        """Position réellement entendue (compense la latence de la carte son)."""
        lat = 0.0
        if self.stream is not None:
            try:
                lat = float(self.stream.latency)
            except Exception:
                lat = 0.0
        return max(0, int(self.pos - (lat * SR if self.playing else 0)))

    def visual_frame(self):
        """Retourne (bloc de sortie, niveaux) correspondant à ce qu'on entend, ou None."""
        if not self.playing:
            return None
        target = self.audible_pos()
        try:
            hist = list(self.history)
        except RuntimeError:
            return None
        if not hist:
            return None
        best = hist[0]
        for entry in hist:
            if entry[0] <= target + BLOCK:
                best = entry
            else:
                break
        return best[1], best[2]

    def play(self):
        import time as _t
        if self.pos >= self.length:
            self.seek(0)
        if self.stream is None and self.engine is not None:
            self.stream = open_output(self._callback)      # sortie libérée par un autre onglet : on la rouvre
        self.last_cb = _t.perf_counter()
        self.playing = True

    def release(self):
        """Libère la carte son (un seul onglet l'utilise à la fois : indispensable en mode exclusif)."""
        self.playing = False
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
            self.stream = None

    def pause(self):
        self.playing = False

    def stop(self):
        self.playing = False

    def seek(self, sample: int):
        with self._lock:
            self.pos = int(max(0, min(sample, self.length)))
            self.history.clear()
            if self.engine:
                self.engine.reset()

    def close(self):
        self.playing = False
        if self.stream is not None:
            self.stream.stop()
            self.stream.close()
            self.stream = None
