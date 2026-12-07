"""Bibliothèque de sons générés par l'application (synthèse, aucun fichier externe)."""
from __future__ import annotations

import numpy as np

SR = 44100
_cache: dict[str, np.ndarray] = {}


def _t(sec):
    return np.arange(int(sec * SR)) / SR


def _env(n, attack=0.005, decay=0.3):
    t = np.arange(n) / SR
    return np.minimum(1, t / max(attack, 1e-4)) * np.exp(-t / max(decay, 1e-4))


def _noise(n, seed=0):
    return np.random.default_rng(seed).standard_normal(n)


def _hp(x, a=0.95):
    """Passe-haut simple (différence pondérée)."""
    a = np.broadcast_to(np.asarray(a, dtype=float), x.shape)
    y = np.empty_like(x)
    y[0] = x[0]
    y[1:] = x[1:] - a[1:] * x[:-1]
    return y


def _lp(x, k=8):
    """Passe-bas simple (moyenne glissante)."""
    return np.convolve(x, np.ones(k) / k, mode="same")


def _stereo(x, width=0.0, seed=1):
    if width <= 0:
        return np.stack([x, x])
    d = int(0.011 * SR)
    delayed = np.concatenate([np.zeros(d), x[:-d]])
    return np.stack([x + width * delayed, x - width * delayed])


def _norm(a, peak=0.7):
    a = np.asarray(a, np.float32)
    m = float(np.max(np.abs(a))) or 1.0
    return (a / m * peak).astype(np.float32)


def _saw(f, t):
    return 2 * ((f * t) % 1.0) - 1


# ---------------------------------------------------------------- percussions
def kick():
    t = _t(0.6)
    f = 45 + 110 * np.exp(-t * 28)
    x = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 7)
    x[:200] += _noise(200, 1) * np.linspace(0.5, 0, 200)
    return _stereo(x)


def snare():
    t = _t(0.35)
    body = np.sin(2 * np.pi * 190 * t) * np.exp(-t * 25)
    noise = _hp(_noise(len(t), 2), 0.7) * np.exp(-t * 14)
    return _stereo(0.6 * body + 0.7 * noise, 0.2)


def clap():
    n = int(0.4 * SR)
    x = np.zeros(n)
    nz = _hp(_noise(n, 3), 0.8)
    for k, off in enumerate((0, 0.011, 0.022, 0.035)):
        i = int(off * SR)
        dec = 0.012 if k < 3 else 0.12
        x[i:] += nz[: n - i] * np.exp(-np.arange(n - i) / SR / dec) * (0.8 if k < 3 else 1)
    return _stereo(x, 0.4)


def hat_closed():
    t = _t(0.09)
    return _stereo(_hp(_hp(_noise(len(t), 4), 0.95), 0.9) * np.exp(-t * 60), 0.3)


def hat_open():
    t = _t(0.5)
    return _stereo(_hp(_hp(_noise(len(t), 5), 0.95), 0.9) * np.exp(-t * 6), 0.3)


def tom():
    t = _t(0.5)
    f = 110 + 60 * np.exp(-t * 15)
    return _stereo(np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 8))


def crash():
    t = _t(2.5)
    nz = _hp(_noise(len(t), 6), 0.97)
    ring = sum(np.sin(2 * np.pi * f * t) for f in (3150, 4270, 5630, 7010)) * 0.05
    return _stereo((nz + ring) * np.exp(-t * 1.6) * np.minimum(1, t / 0.002), 0.6)


def shaker():
    t = _t(0.18)
    env = np.sin(np.pi * np.clip(t / 0.18, 0, 1)) ** 2
    return _stereo(_hp(_noise(len(t), 7), 0.97) * env, 0.5)


def drum_loop():
    """Boucle de batterie 2 mesures à 120 BPM."""
    beat = 0.5
    n = int(8 * beat * SR)
    out = np.zeros((2, n))

    def put(s, at, g=1.0):
        i = int(at * SR)
        m = min(s.shape[1], n - i)
        out[:, i:i + m] += s[:, :m] * g
    k, s, h = kick(), snare(), hat_closed()
    for b in range(8):
        put(h, b * beat, 0.5)
        put(h, b * beat + beat / 2, 0.35)
        if b % 4 in (0, 2):
            put(k, b * beat)
        if b % 4 in (1, 3):
            put(s, b * beat, 0.9)
    put(k, 3.5 * beat, 0.7)
    put(k, 7.5 * beat, 0.7)
    return out


# ---------------------------------------------------------------- basses
def bass_808():
    t = _t(1.6)
    f = 55 * (1 + 0.6 * np.exp(-t * 30))
    x = np.tanh(1.6 * np.sin(2 * np.pi * np.cumsum(f) / SR)) * np.exp(-t * 1.5) * np.minimum(1, t / 0.003)
    return _stereo(x)


def sub_drop():
    t = _t(2.0)
    f = 90 * np.exp(-t * 1.4) + 30
    return _stereo(np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 0.9) * np.minimum(1, t / 0.01))


def bass_pluck():
    t = _t(0.7)
    x = _saw(65.4, t) * np.exp(-t * 5)
    return _stereo(_lp(x, 18) * np.minimum(1, t / 0.003))


# ---------------------------------------------------------------- mélodique
def _pad(freqs, sec=4.0, seed=8):
    t = _t(sec)
    x = np.zeros(len(t))
    rng = np.random.default_rng(seed)
    for f in freqs:
        for det in (-0.004, 0.0, 0.004):
            x += _saw(f * (1 + det), t + rng.random())
    env = np.minimum(1, t / 0.8) * np.minimum(1, (sec - t) / 1.0)
    return _stereo(_lp(x, 30) * env, 0.7)


def pad_major():
    return _pad([261.6, 329.6, 392.0, 523.3])


def pad_minor():
    return _pad([220.0, 261.6, 329.6, 440.0], seed=9)


def pluck_arp():
    notes = [523.3, 659.3, 784.0, 1046.5, 784.0, 659.3, 523.3, 392.0]
    step = 0.125
    n = int((len(notes) * step + 0.6) * SR)
    out = np.zeros(n)
    for k, f in enumerate(notes):
        t = _t(0.6)
        x = (np.sin(2 * np.pi * f * t) + 0.4 * np.sin(4 * np.pi * f * t)) * np.exp(-t * 9)
        i = int(k * step * SR)
        out[i:i + len(x)] += x[: n - i]
    return _stereo(out, 0.5)


def bell():
    t = _t(3.0)
    x = sum(a * np.sin(2 * np.pi * 880 * r * t) * np.exp(-t * d)
            for r, a, d in ((1, 1, 1.2), (2.76, 0.5, 2.0), (5.4, 0.25, 3.5), (8.93, 0.12, 5)))
    return _stereo(x * np.minimum(1, t / 0.002), 0.4)


def soft_keys():
    t = _t(2.5)
    x = np.zeros(len(t))
    for f in (261.6, 329.6, 392.0):
        x += (np.sin(2 * np.pi * f * t) + 0.3 * np.sin(4 * np.pi * f * t) + 0.1 * np.sin(6 * np.pi * f * t))
    return _stereo(x * np.exp(-t * 1.3) * np.minimum(1, t / 0.004), 0.3)


# ---------------------------------------------------------------- effets
def riser():
    t = _t(4.0)
    f = 200 * (2 ** (t * 1.2))
    tone = np.sin(2 * np.pi * np.cumsum(f) / SR) * 0.3
    nz = _hp(_noise(len(t), 10), 0.5 + 0.45 * t / 4)
    return _stereo((tone + nz * 0.6) * (t / 4) ** 2, 0.6)


def downlifter():
    x = riser()[:, ::-1]
    return np.ascontiguousarray(x)


def whoosh():
    t = _t(1.2)
    env = np.sin(np.pi * t / 1.2) ** 3
    nz = _noise(len(t), 11)
    lo, hi = _lp(nz, 40), _lp(nz, 4)
    mix = lo * (1 - t / 1.2) + hi * (t / 1.2)
    pan = np.linspace(-1, 1, len(t))
    x = mix * env
    return np.stack([x * (1 - pan) / 2, x * (1 + pan) / 2]) * 2


def impact():
    t = _t(2.5)
    boom = np.sin(2 * np.pi * np.cumsum(40 + 80 * np.exp(-t * 10)) / SR) * np.exp(-t * 2)
    nz = _lp(_noise(len(t), 12), 6) * np.exp(-t * 3)
    return _stereo(boom + 0.5 * nz, 0.5)


def vinyl():
    n = int(8 * SR)
    rng = np.random.default_rng(13)
    x = _lp(rng.standard_normal(n), 30) * 0.05
    pops = rng.random(n) < 0.0004
    x[pops] += rng.uniform(-0.8, 0.8, pops.sum())
    return _stereo(_hp(x, 0.6), 0.2)


def laser():
    t = _t(0.5)
    f = 2400 * np.exp(-t * 9) + 200
    return _stereo(np.sign(np.sin(2 * np.pi * np.cumsum(f) / SR)) * np.exp(-t * 6) * 0.5, 0.3)


def rain():
    n = int(8 * SR)
    rng = np.random.default_rng(14)
    x = _hp(rng.standard_normal(n), 0.7) * 0.15
    drops = rng.random(n) < 0.002
    x[drops] += rng.uniform(-1, 1, drops.sum())
    return _stereo(_lp(x, 3), 0.8)


LIBRARY = {
    "Percussions": [
        ("Grosse caisse", kick), ("Caisse claire", snare), ("Clap", clap),
        ("Charleston fermé", hat_closed), ("Charleston ouvert", hat_open), ("Tom", tom),
        ("Cymbale crash", crash), ("Shaker", shaker), ("Boucle batterie 120 BPM", drum_loop),
    ],
    "Basses": [("Basse 808", bass_808), ("Sub drop", sub_drop), ("Basse pluck", bass_pluck)],
    "Mélodies": [
        ("Nappe majeure", pad_major), ("Nappe mineure", pad_minor), ("Arpège pluck", pluck_arp),
        ("Cloche", bell), ("Accord piano doux", soft_keys),
    ],
    "Effets": [
        ("Montée (riser)", riser), ("Descente", downlifter), ("Whoosh", whoosh), ("Impact", impact),
        ("Craquements vinyle", vinyl), ("Laser", laser), ("Pluie", rain),
    ],
}


def names():
    return [n for items in LIBRARY.values() for n, _ in items]


def get(name: str) -> np.ndarray:
    """Retourne le son (2, n) float32 ; mis en cache après la première génération."""
    if name not in _cache:
        for items in LIBRARY.values():
            for n, fn in items:
                if n == name:
                    _cache[name] = _norm(fn())
                    break
    return _cache[name]
