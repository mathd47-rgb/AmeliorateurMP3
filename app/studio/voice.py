"""Mixeur de voix : autotune / transposition (hors-ligne) et effets en direct par piste."""
from __future__ import annotations

import copy

import numpy as np
from pedalboard import (
    Bitcrush, Chorus, Compressor, Delay, Distortion, Gain, HighpassFilter, HighShelfFilter, LowpassFilter,
    LowShelfFilter, NoiseGate, Pedalboard, Reverb,
)

SR = 44100
NOTES = ["Do", "Do#", "Ré", "Ré#", "Mi", "Fa", "Fa#", "Sol", "Sol#", "La", "La#", "Si"]
SCALES = {
    "Majeure": [0, 2, 4, 5, 7, 9, 11],
    "Mineure": [0, 2, 3, 5, 7, 8, 10],
    "Pentatonique": [0, 2, 4, 7, 9],
    "Chromatique (toutes les notes)": list(range(12)),
}
HOP, WIN = 256, 2048


# =====================================================================
# Détection de la hauteur (YIN)
# =====================================================================
def detect_pitch(mono: np.ndarray, fmin=70.0, fmax=1000.0, thresh=0.15):
    """Retourne la fréquence fondamentale par trame (0 = non voisé), trames tous les HOP échantillons."""
    n = len(mono)
    nfr = max(1, 1 + (n - WIN) // HOP) if n >= WIN else 1
    if n < WIN:
        mono = np.pad(mono, (0, WIN - n))
    tmin, tmax = int(SR / fmax), min(int(SR / fmin), WIN // 2)
    f0 = np.zeros(nfr)
    idx = np.arange(WIN)
    for c in range(0, nfr, 512):
        k = min(512, nfr - c)
        frames = mono[(np.arange(c, c + k) * HOP)[:, None] + idx[None, :]].astype(np.float64)
        rms = np.sqrt(np.mean(frames ** 2, axis=1))
        spec = np.fft.rfft(frames, 2 * WIN)
        ac = np.fft.irfft(spec * np.conj(spec))[:, :tmax + 2]
        cs = np.cumsum(frames ** 2, axis=1)
        taus = np.arange(1, tmax + 2)
        head = cs[:, WIN - 1 - taus]
        tail = cs[:, WIN - 1][:, None] - cs[:, taus - 1]
        d = np.zeros((k, tmax + 2))
        d[:, 1:] = head + tail - 2 * ac[:, 1:]
        cm = np.ones_like(d)
        run = np.cumsum(d[:, 1:], axis=1)
        cm[:, 1:] = d[:, 1:] * taus[None, :] / np.maximum(run, 1e-12)
        band = cm[:, tmin:tmax]
        below = band < thresh
        for i in range(k):
            if rms[i] < 0.004:            # silence
                continue
            if below[i].any():
                t = int(np.argmax(below[i]))
                while t + 1 < band.shape[1] and band[i, t + 1] < band[i, t]:
                    t += 1
            else:
                t = int(np.argmin(band[i]))
                if band[i, t] > 0.35:      # pas de hauteur nette (consonne, souffle)
                    continue
            tau = t + tmin
            if 1 <= tau < cm.shape[1] - 1:  # interpolation parabolique
                a, b, cc = cm[i, tau - 1], cm[i, tau], cm[i, tau + 1]
                den = a - 2 * b + cc
                tau = tau + 0.5 * (a - cc) / den if abs(den) > 1e-12 else tau
            f0[c + i] = SR / tau
    # supprime les trames voisées isolées (erreurs)
    v = f0 > 0
    iso = v & ~np.roll(v, 1) & ~np.roll(v, -1)
    f0[iso] = 0
    return f0


# =====================================================================
# Correction de hauteur
# =====================================================================
def correction_curve(f0, key=0, scale="Majeure", amount=1.0, speed=0.0, transpose=0.0):
    """Décalage en demi-tons par trame.

    amount : 0..1 (part de correction), speed : 0 (instantané, effet robot) .. 1 (très doux).
    """
    allowed = np.array([n for o in range(0, 11) for n in (np.array(SCALES[scale]) + key + 12 * o)])
    shift = np.zeros(len(f0))
    tau = speed * 0.2                         # constante de temps jusqu'à 200 ms
    alpha = 1.0 if tau <= 0 else 1 - np.exp(-HOP / (tau * SR))
    cur, state = None, 0.0
    for i, f in enumerate(f0):
        if f <= 0:
            cur, state = None, 0.0
            continue
        midi = 69 + 12 * np.log2(f / 440.0)
        nearest = allowed[np.argmin(np.abs(allowed - midi))]
        if cur is None or (nearest != cur and abs(midi - cur) > 0.65):   # hystérésis
            cur = nearest
        target = (cur - midi) * amount
        state = target if (alpha >= 1 or state == 0.0) else state + alpha * (target - state)
        shift[i] = state
    return shift + transpose


def psola(x: np.ndarray, f0: np.ndarray, shift: np.ndarray, transpose_unvoiced=0.0) -> np.ndarray:
    """Change la hauteur période par période (TD-PSOLA) : le timbre de la voix est préservé."""
    if x.ndim == 1:
        x = x[None, :]
    C, n = x.shape
    mono = x.mean(axis=0)
    nfr = len(f0)

    def frame_of(s):
        return min(nfr - 1, max(0, int((s - WIN / 2) / HOP + 0.5)))

    # Marques d'analyse : une par période dans les parties chantées, régulières ailleurs
    marks, periods, voiced = [], [], []
    t = 0
    prev_v = False
    while t < n:
        f = f0[frame_of(t)]
        if f > 0:
            T = int(SR / f)
            a, b = max(0, t - T // 4), min(n, t + T // 4 + 1)
            if b > a and prev_v:
                t = a + int(np.argmax(mono[a:b]))
            elif b > a:
                t = a + int(np.argmax(np.abs(mono[a:min(n, a + T)])))
            marks.append(t)
            periods.append(T)
            voiced.append(True)
            prev_v = True
            t += T
        else:
            marks.append(t)
            periods.append(256)
            voiced.append(False)
            prev_v = False
            t += 256
    marks = np.array(marks)
    periods = np.array(periods)
    pad = 4096
    src = np.pad(x, ((0, 0), (pad, pad)))
    out = np.zeros((C, n + 2 * pad))
    wsum = np.zeros(n + 2 * pad)
    windows = {}
    ts = float(marks[0]) if len(marks) else 0.0
    while ts < n:
        k = int(np.searchsorted(marks, ts))
        if k >= len(marks) or (k > 0 and abs(marks[k - 1] - ts) <= abs(marks[k] - ts)):
            k -= 1
        k = max(0, k)
        m, T = int(marks[k]), int(periods[k])
        semis = shift[frame_of(m)] if voiced[k] else transpose_unvoiced
        r = 2 ** (semis / 12)
        L = 2 * T
        w = windows.get(L)
        if w is None:
            w = windows[L] = np.hanning(L)
        a = m - T + pad
        o = int(round(ts)) - T + pad
        out[:, o:o + L] += src[:, a:a + L] * w
        wsum[o:o + L] += w
        ts += max(16.0, T / r) if voiced[k] else T
    out = out / np.maximum(wsum, 1.0)
    return out[:, pad:pad + n].astype(np.float32)


def autotune(audio: np.ndarray, key=0, scale="Majeure", amount=1.0, speed=0.0, transpose=0.0,
             progress=lambda f: None) -> np.ndarray:
    """Applique l'autotune (et/ou la transposition) à un audio (2, n). Retourne (2, n)."""
    mono = audio.mean(axis=0)
    progress(0.1)
    f0 = detect_pitch(mono)
    progress(0.5)
    shift = correction_curve(f0, key, scale, amount, speed, transpose)
    progress(0.6)
    y = psola(audio, f0, shift, transpose_unvoiced=transpose)
    progress(1.0)
    return y


# =====================================================================
# Effets de voix en direct (par piste)
# =====================================================================
CREATIVE = ["Aucun", "Téléphone", "Radio", "Robot", "Distorsion", "Lo-fi"]

FX_DEFAULT = {"nettoyage": False, "compression": 0.0, "chaleur": 0.0, "brillance": 0.0,
              "doubleur": 0.0, "echo": 0.0, "reverb": 0.0, "creatif": "Aucun"}

VOICE_PRESETS = {
    "Aucun effet": {},
    "Voix pop claire": {"nettoyage": True, "compression": 0.5, "chaleur": 1.0, "brillance": 3.0,
                        "doubleur": 0.2, "echo": 0.1, "reverb": 0.25},
    "Rap / voix proche": {"nettoyage": True, "compression": 0.7, "chaleur": 2.0, "brillance": 2.0, "reverb": 0.08},
    "Grande salle": {"compression": 0.3, "reverb": 0.7, "echo": 0.2},
    "Voix doublée": {"compression": 0.3, "doubleur": 0.7, "reverb": 0.2},
    "Radio": {"nettoyage": True, "compression": 0.8, "creatif": "Radio"},
    "Téléphone": {"creatif": "Téléphone"},
    "Robot": {"creatif": "Robot", "doubleur": 0.3, "reverb": 0.15},
    "Lo-fi": {"creatif": "Lo-fi", "reverb": 0.2},
}


def preset_fx(name: str) -> dict:
    fx = copy.deepcopy(FX_DEFAULT)
    fx.update(VOICE_PRESETS.get(name, {}))
    return fx


class TrackFX:
    """Chaîne d'effets d'une piste, avec état (traitement par blocs sans coupure)."""

    def __init__(self):
        self.sig = None
        self.board = None
        self.ring_phase = 0.0
        self.robot = False

    def _build(self, fx):
        chain = []
        if fx["nettoyage"]:
            chain += [HighpassFilter(cutoff_frequency_hz=90), NoiseGate(threshold_db=-50, ratio=4, release_ms=120)]
        cr = fx["creatif"]
        if cr == "Téléphone":
            chain += [HighpassFilter(cutoff_frequency_hz=450), LowpassFilter(cutoff_frequency_hz=3000),
                      Distortion(drive_db=8), Gain(gain_db=-6)]
        elif cr == "Radio":
            chain += [HighpassFilter(cutoff_frequency_hz=250), LowpassFilter(cutoff_frequency_hz=5500),
                      Compressor(threshold_db=-30, ratio=6), Gain(gain_db=6)]
        elif cr == "Distorsion":
            chain += [Distortion(drive_db=22), LowpassFilter(cutoff_frequency_hz=7000), Gain(gain_db=-10)]
        elif cr == "Lo-fi":
            chain += [Bitcrush(bit_depth=7), LowpassFilter(cutoff_frequency_hz=3800), Gain(gain_db=-3)]
        if fx["compression"] > 0.01:
            c = fx["compression"]
            chain += [Compressor(threshold_db=-12 - 18 * c, ratio=1.5 + 4 * c, attack_ms=8, release_ms=120),
                      Gain(gain_db=6 * c)]
        if abs(fx["chaleur"]) > 0.05:
            chain.append(LowShelfFilter(cutoff_frequency_hz=250, gain_db=fx["chaleur"]))
        if abs(fx["brillance"]) > 0.05:
            chain.append(HighShelfFilter(cutoff_frequency_hz=6000, gain_db=fx["brillance"]))
        if fx["doubleur"] > 0.01:
            chain.append(Chorus(rate_hz=0.6, depth=0.12, centre_delay_ms=14, feedback=0.0,
                                mix=0.5 * fx["doubleur"]))
        if fx["echo"] > 0.01:
            chain.append(Delay(delay_seconds=0.33, feedback=0.25 + 0.2 * fx["echo"], mix=0.45 * fx["echo"]))
        if fx["reverb"] > 0.01:
            chain.append(Reverb(room_size=0.35 + 0.5 * fx["reverb"], damping=0.5, wet_level=0.45 * fx["reverb"],
                                dry_level=1.0 - 0.25 * fx["reverb"], width=1.0))
        self.robot = cr == "Robot"
        return Pedalboard(chain) if chain else None

    def process(self, x: np.ndarray, fx: dict) -> np.ndarray:
        sig = tuple(sorted(fx.items()))
        if sig != self.sig:
            self.sig = sig
            self.board = self._build(fx)
        y = x
        if self.robot:
            # modulation en anneau : voix métallique
            n = x.shape[1]
            ph = self.ring_phase + 2 * np.pi * 70 * np.arange(n) / SR
            y = x * (0.5 + 0.5 * np.sin(ph))[None, :] * 1.6
            self.ring_phase = float(ph[-1] + 2 * np.pi * 70 / SR) % (2 * np.pi)
        if self.board is not None:
            y = self.board(y.astype(np.float32), SR, reset=False)
        return y

    @staticmethod
    def is_neutral(fx) -> bool:
        return fx == FX_DEFAULT or fx is None
