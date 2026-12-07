"""Moteur de remixage spatial, traité par blocs avec état continu.

Le même moteur sert pour la lecture en direct et pour l'export : ce qu'on entend
est exactement ce qui est exporté.
"""
from __future__ import annotations

import copy

import numpy as np
from pedalboard import Clipping, Compressor, HighpassFilter, HighShelfFilter, LowShelfFilter, Pedalboard, Reverb

SR = 44100


def peak_limiter(ceiling_db: float = -1.0) -> Pedalboard:
    """Limiteur de crêtes transparent : ne touche à rien 1 dB sous le plafond, plafond strict.

    (Le Limiter de pedalboard n'est pas utilisable : il ajoute +4,75 dB aux signaux faibles et
    compresse tout ce qui dépasse -10 dBFS, ce qui fausserait la comparaison A/B.)
    """
    return Pedalboard([
        Compressor(threshold_db=ceiling_db - 1.0, ratio=20.0, attack_ms=0.5, release_ms=80.0),
        Clipping(threshold_db=ceiling_db),
    ])


def db(x: float) -> float:
    return float(10 ** (x / 20))


def _stem(volume=0.0, pan=0.0, largeur=1.0, espace=0.0, reverb=0.0):
    return {"volume": volume, "pan": pan, "largeur": largeur, "espace": espace, "reverb": reverb}


PRESETS = {
    "Neutre": {
        "stems": {k: _stem() for k in ("vocals", "drums", "bass", "guitar", "piano", "other")},
        "master": {"grave": 0.0, "brillance": 0.0, "largeur": 1.0, "compression": False},
    },
    "Naturel": {
        "stems": {
            "vocals": _stem(reverb=0.08),
            "drums": _stem(largeur=1.15, espace=0.10, reverb=0.04),
            "bass": _stem(largeur=0.0),
            "guitar": _stem(pan=-0.25, largeur=1.2, espace=0.30, reverb=0.10),
            "piano": _stem(pan=0.25, largeur=1.2, espace=0.30, reverb=0.10),
            "other": _stem(largeur=1.25, espace=0.35, reverb=0.12),
        },
        "master": {"grave": 1.0, "brillance": 1.5, "largeur": 1.0, "compression": True},
    },
    "Large / immersif": {
        "stems": {
            "vocals": _stem(espace=0.10, reverb=0.14),
            "drums": _stem(largeur=1.4, espace=0.25, reverb=0.07),
            "bass": _stem(largeur=0.0),
            "guitar": _stem(pan=-0.5, largeur=1.5, espace=0.55, reverb=0.18),
            "piano": _stem(pan=0.5, largeur=1.5, espace=0.55, reverb=0.18),
            "other": _stem(largeur=1.6, espace=0.65, reverb=0.22),
        },
        "master": {"grave": 2.0, "brillance": 2.5, "largeur": 1.15, "compression": True},
    },
}


def make_params(stem_names, preset="Naturel", ref_lufs=-14.0):
    """ref_lufs : volume perçu du morceau d'origine, sert à caler la compression."""
    p = copy.deepcopy(PRESETS[preset])
    p["stems"] = {n: p["stems"].get(n, _stem()) for n in stem_names}
    p["match_gain"] = 1.0
    p["ref_lufs"] = float(ref_lufs) if np.isfinite(ref_lufs) else -14.0
    return p


_LIMITS = {
    "volume": (-12.0, 6.0), "pan": (-1.0, 1.0), "largeur": (0.0, 2.0), "espace": (0.0, 1.0),
    "reverb": (0.0, 0.4), "grave": (-6.0, 6.0), "brillance": (-6.0, 6.0),
}
_MASTER_LIMITS = {"largeur": (0.5, 1.5)}


def blend_preset(params, preset, t=1.0):
    """Applique un préréglage avec une intensité t (0 = neutre, 1 = préréglage, 1.5 = poussé)."""
    neutral, src = PRESETS["Neutre"], PRESETS[preset]
    for n, sp in params["stems"].items():
        a, b = neutral["stems"].get(n, _stem()), src["stems"].get(n, _stem())
        for k in sp:
            lo, hi = _LIMITS[k]
            sp[k] = float(min(hi, max(lo, a[k] + t * (b[k] - a[k]))))
    for k, v in src["master"].items():
        if k == "compression":
            params["master"][k] = bool(v and t > 0)
            continue
        lo, hi = _MASTER_LIMITS.get(k, _LIMITS.get(k, (-1e9, 1e9)))
        a = neutral["master"][k]
        params["master"][k] = float(min(hi, max(lo, a + t * (v - a))))


def apply_preset(params, preset):
    blend_preset(params, preset, 1.0)


class _StemState:
    def __init__(self, delay: int, sign: float):
        self.delay = delay
        self.sign = sign
        self.hp = HighpassFilter(cutoff_frequency_hz=250.0)
        self.hist = np.zeros(delay, np.float32)

    def reset(self):
        self.hp.reset()
        self.hist[:] = 0


class Engine:
    def __init__(self, stem_names, params):
        self.params = params
        # Retards différents par instrument (9 à 19 ms) pour décorréler les pseudo-stéréos
        self.states = {
            n: _StemState(int(SR * (0.009 + 0.002 * i)), 1.0 if i % 2 == 0 else -1.0)
            for i, n in enumerate(stem_names)
        }
        self.reverb = Reverb(room_size=0.35, damping=0.55, wet_level=1.0, dry_level=0.0, width=1.0)
        self.low = LowShelfFilter(cutoff_frequency_hz=110.0, gain_db=0.0)
        self.high = HighShelfFilter(cutoff_frequency_hz=7000.0, gain_db=0.0)
        # Seuil calé sur le volume du morceau : compression douce (1-3 dB) quel que soit le mastering
        self.comp = Compressor(threshold_db=params.get("ref_lufs", -14.0) - 2.0, ratio=1.8,
                               attack_ms=20.0, release_ms=200.0)
        self.limiter = peak_limiter()
        self.meters = {n: 0.0 for n in stem_names}  # niveau RMS de chaque instrument (dernier bloc)

    def reset(self):
        for s in self.states.values():
            s.reset()
        for fx in (self.reverb, self.low, self.high, self.comp, self.limiter):
            fx.reset()

    def process(self, stems: dict[str, np.ndarray], final: bool = True) -> np.ndarray:
        """stems : {nom: (2, n) float32} -> mix (2, n) float32."""
        p = self.params
        n = next(iter(stems.values())).shape[1]
        mix = np.zeros((2, n), np.float32)
        send = np.zeros((2, n), np.float32)

        for name, x in stems.items():
            sp = p["stems"][name]
            st = self.states[name]
            m = (x[0] + x[1]) * 0.5
            s = (x[0] - x[1]) * 0.5 * sp["largeur"]

            # Pseudo-stéréo compatible mono : on injecte dans le canal "side" une copie
            # retardée et filtrée du "mid". L+R = 2·mid reste inchangé.
            buf = np.concatenate([st.hist, m])
            delayed = buf[:n]
            st.hist = buf[n:].copy()
            side_add = st.hp(delayed[None, :].astype(np.float32), SR, reset=False)[0]
            s = s + st.sign * sp["espace"] * 0.6 * side_add

            left, right = m + s, m - s
            ang = (sp["pan"] + 1.0) * np.pi / 4
            gl, gr = np.cos(ang) * np.sqrt(2), np.sin(ang) * np.sqrt(2)
            g = db(sp["volume"])
            y0, y1 = left * (g * gl), right * (g * gr)
            self.meters[name] = float(np.sqrt(0.5 * (np.mean(y0 * y0) + np.mean(y1 * y1))))
            mix[0] += y0
            mix[1] += y1
            if sp["reverb"] > 0:
                send[0] += y0 * sp["reverb"]
                send[1] += y1 * sp["reverb"]

        mix += self.reverb(send, SR, reset=False)

        ma = p["master"]
        if ma["largeur"] != 1.0:
            m = (mix[0] + mix[1]) * 0.5
            s = (mix[0] - mix[1]) * 0.5 * ma["largeur"]
            mix = np.stack([m + s, m - s])

        self.low.gain_db = float(ma["grave"])
        self.high.gain_db = float(ma["brillance"])
        mix = self.low(mix, SR, reset=False)
        mix = self.high(mix, SR, reset=False)
        if ma["compression"]:
            mix = self.comp(mix, SR, reset=False)

        mix = mix * p.get("match_gain", 1.0)
        if final:
            mix = self.limiter(mix.astype(np.float32), SR, reset=False)
        return np.ascontiguousarray(mix, dtype=np.float32)


def render(stems: dict[str, np.ndarray], params, start=0, end=None, final=True, block=65536) -> np.ndarray:
    """Rendu hors-ligne d'une portion (ou de tout) le morceau, avec un moteur neuf."""
    eng = Engine(list(stems), params)
    end = end or next(iter(stems.values())).shape[1]
    out = []
    for i in range(start, end, block):
        j = min(i + block, end)
        out.append(eng.process({k: v[:, i:j] for k, v in stems.items()}, final=final))
    return np.concatenate(out, axis=1)
