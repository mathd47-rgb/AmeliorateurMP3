"""Remastering : chaîne de mastering en temps réel + réglage automatique par analyse."""
from __future__ import annotations

import copy

import numpy as np
from pedalboard import Compressor, HighShelfFilter, LowShelfFilter, PeakFilter

from ..engine import SR, db, peak_limiter

TARGETS = {
    "Streaming −14 LUFS (Spotify, YouTube, Tidal)": -14.0,
    "Apple Music / podcast −16 LUFS": -16.0,
    "Streaming AES −18 LUFS (AES TD1004)": -18.0,
    "Radio / TV −23 LUFS (EBU R128)": -23.0,
    "Fort (CD moderne) −10 LUFS": -10.0,
    "Très fort (club) −8 LUFS": -8.0,
}

DEFAULT = {"actif": True, "chaleur": 0.0, "clarte": 0.0, "presence": 0.0, "punch": 0.3,
           "largeur": 1.0, "cible": -14.0, "gain": 1.0}

# Équilibre tonal visé (mesuré sur des morceaux du commerce), relatif aux médiums 200 Hz–4 kHz
REF_LOW, REF_HIGH = 0.0, -10.5
REF_CREST, REF_WIDTH = 12.0, 0.40


def lufs(x: np.ndarray) -> float:
    import pyloudnorm as pyln
    if x.shape[1] < SR // 2:
        return float("-inf")
    return float(pyln.Meter(SR).integrated_loudness(x.T.astype(np.float64)))


class Master:
    """Chaîne : chaleur (graves) → présence → clarté (aigus) → punch (compression) → largeur
    → gain vers le volume cible → limiteur de crêtes -1 dBFS. Traitement par blocs, avec état."""

    def __init__(self, params: dict):
        self.params = params
        self.low = LowShelfFilter(cutoff_frequency_hz=120.0, gain_db=0.0, q=0.7)
        self.pres = PeakFilter(cutoff_frequency_hz=3000.0, gain_db=0.0, q=0.8)
        self.high = HighShelfFilter(cutoff_frequency_hz=8000.0, gain_db=0.0, q=0.7)
        self.comp = Compressor(threshold_db=-18.0, ratio=2.0, attack_ms=25.0, release_ms=180.0)
        self.limiter = peak_limiter()

    def reset(self):
        for fx in (self.low, self.pres, self.high, self.comp, self.limiter):
            fx.reset()

    def _update(self):
        p = self.params
        self.low.gain_db = float(p["chaleur"])
        self.pres.gain_db = float(p["presence"])
        self.high.gain_db = float(p["clarte"])
        punch = float(p["punch"])
        # Seuil relatif au volume visé : la compression agit pareil quel que soit le morceau
        self.comp.threshold_db = float(p["cible"]) - 4.0 - punch * 8.0
        self.comp.ratio = 1.0 + punch * 3.0

    def process(self, x: np.ndarray, final=True) -> np.ndarray:
        p = self.params
        if not p["actif"]:
            # Mastering désactivé : on ne colore pas le son, mais on protège toujours contre la
            # saturation numérique (limiteur transparent sous −2 dBFS, plafond −1 dBFS).
            y = x.astype(np.float32)
            return np.ascontiguousarray(self.limiter(y, SR, reset=False) if final else y, dtype=np.float32)
        self._update()
        y = self.low(x, SR, reset=False)
        y = self.pres(y, SR, reset=False)
        y = self.high(y, SR, reset=False)
        if p["punch"] > 0.01:
            y = self.comp(y, SR, reset=False)
        if p["largeur"] != 1.0:
            m = (y[0] + y[1]) * 0.5
            s = (y[0] - y[1]) * 0.5 * p["largeur"]
            y = np.stack([m + s, m - s])
        y = y * p["gain"]
        if final:
            y = self.limiter(y.astype(np.float32), SR, reset=False)
        return np.ascontiguousarray(y, dtype=np.float32)


def render(x: np.ndarray, params: dict, final=True, block=65536) -> np.ndarray:
    m = Master(params)
    y = np.concatenate([m.process(x[:, i:i + block], final) for i in range(0, x.shape[1], block)], axis=1) \
        if x.shape[1] else x
    if final and y.shape[1]:
        from ..hifi import tp_limit
        y = tp_limit(y)          # rendu final : crête réelle ≤ −1 dBTP, volume conservé
    return y


def excerpt(x: np.ndarray, seconds=40) -> np.ndarray:
    n = x.shape[1]
    length = min(n, int(seconds * SR))
    start = (n - length) // 2
    return x[:, start:start + length]


def compute_gain(mix: np.ndarray, params: dict) -> tuple[float, float, float]:
    """Retourne (gain pour atteindre la cible, gain « avant » pour une écoute à volume égal,
    volume final mesuré en LUFS)."""
    ex = excerpt(mix)
    p = copy.deepcopy(params)
    p["gain"] = 1.0
    if not p["actif"]:
        return 1.0, 1.0, lufs(ex)
    pre = lufs(render(ex, p, final=False))
    if not np.isfinite(pre):
        return 1.0, 1.0, float("-inf")
    gain = db(p["cible"] - pre)
    p["gain"] = gain
    final = lufs(render(ex, p, final=True))
    # pour les volumes très élevés, le limiteur « mange » une partie du gain : on corrige par mesures
    # successives jusqu'à ±0,3 LU de la cible (au plus 4 fois)
    for _ in range(4):
        if not np.isfinite(final) or abs(final - p["cible"]) <= 0.3:
            break
        gain *= db(p["cible"] - final)
        p["gain"] = gain
        final = lufs(render(ex, p, final=True))
    raw = lufs(ex)
    before = db(final - raw) if np.isfinite(raw) and np.isfinite(final) else 1.0
    return gain, before, final


def analyze(mix: np.ndarray) -> dict:
    """Mesure l'équilibre tonal, la dynamique et la largeur."""
    ex = excerpt(mix, 60)
    m = ex.mean(axis=0)
    n = 8192
    if len(m) < n * 2:
        m = np.pad(m, (0, n * 2 - len(m)))
    w = np.hanning(n)
    f = np.fft.rfftfreq(n, 1 / SR)
    segs = [m[i:i + n] * w for i in range(0, len(m) - n, n * 2)]
    P = np.mean([np.abs(np.fft.rfft(s)) ** 2 for s in segs], axis=0)

    def band(lo, hi):
        return 10 * np.log10(P[(f >= lo) & (f < hi)].sum() + 1e-12)
    mid = band(200, 4000)
    pk = float(np.max(np.abs(ex))) + 1e-9
    rms = float(np.sqrt(np.mean(ex ** 2))) + 1e-9
    mm, ss = (ex[0] + ex[1]) / 2, (ex[0] - ex[1]) / 2
    return {
        "graves": band(20, 150) - mid,
        "aigus": band(6000, 16000) - mid,
        "presence": band(2000, 5000) - mid,
        "crete": 20 * np.log10(pk / rms),
        "largeur": float(np.sqrt(np.mean(ss ** 2) / max(np.mean(mm ** 2), 1e-12))),
        "lufs": lufs(ex),
    }


def auto_params(mix: np.ndarray, cible=-14.0) -> tuple[dict, dict]:
    """Réglages automatiques : corrige vers un équilibre de référence, avec modération."""
    a = analyze(mix)
    p = copy.deepcopy(DEFAULT)
    p["cible"] = cible
    p["chaleur"] = round(float(np.clip((REF_LOW - a["graves"]) * 0.4, -3, 3)), 1)
    p["clarte"] = round(float(np.clip((REF_HIGH - a["aigus"]) * 0.3, -3, 4)), 1)
    p["presence"] = 0.0
    p["punch"] = round(float(np.clip((a["crete"] - REF_CREST + 3) / 8, 0.15, 0.8)), 2)
    p["largeur"] = round(float(np.clip(1 + (REF_WIDTH - a["largeur"]) * 0.8, 0.9, 1.3)), 2)
    return p, a
