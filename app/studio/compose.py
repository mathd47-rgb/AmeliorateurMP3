"""Moteur de composition : tempo, séquenceur de batterie, synthétiseurs, rendu de boucle.

Qualité audio :
- oscillateurs « PolyBLEP » (pas de crénelage / souffle métallique dans les aigus) ;
- filtre en échelle de type Moog, modulé par blocs de 128 échantillons (wobble sans escalier audible) ;
- la boucle est rendue « circulaire » : la traîne de fin (réverb, relâchement) est reportée au début,
  donc la boucle tourne sans coupure ni clic.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from pedalboard import Compressor, Distortion, LadderFilter, Reverb

from ..engine import peak_limiter
from . import sounds

SR = 44100
STEPS = 16                     # pas par mesure (doubles-croches)

DRUM_ROWS = [
    ("kick", "Grosse caisse", "Grosse caisse"),
    ("snare", "Caisse claire", "Caisse claire"),
    ("clap", "Clap", "Clap"),
    ("hat", "Charleston", "Charleston fermé"),
    ("ohat", "Charleston ouvert", "Charleston ouvert"),
    ("tom", "Tom", "Tom"),
    ("shaker", "Shaker", "Shaker"),
    ("crash", "Cymbale", "Cymbale crash"),
]

NOTE_NAMES = ["Do", "Do#", "Ré", "Ré#", "Mi", "Fa", "Fa#", "Sol", "Sol#", "La", "La#", "Si"]
SCALES = {"Mineure": [0, 2, 3, 5, 7, 8, 10], "Majeure": [0, 2, 4, 5, 7, 9, 11],
          "Mineure harmonique": [0, 2, 3, 5, 7, 8, 11], "Phrygienne (sombre)": [0, 1, 3, 5, 7, 8, 10],
          "Pentatonique mineure": [0, 3, 5, 7, 10], "Chromatique": list(range(12))}

# ---------------------------------------------------------------- synthés
#   osc : forme d'onde ; voices/detune : unisson ; sub : sinus une octave en dessous
#   cutoff (Hz), res (0..1), drive (dB), wobble (0..1 profondeur), rate (division : 4=noire, 8=croche, 16)
#   glide (s), attack/decay/sustain/release (s, s, 0..1, s), fenv : enveloppe de filtre (octaves), poly
SYNTHS = {
    "Reese (neuro)": dict(osc="saw", voices=2, detune=0.22, sub=0.5, cutoff=900, res=0.25, drive=14, wobble=0.15,
                          rate=4, glide=0.06, attack=0.005, decay=0.3, sustain=1.0, release=0.08, fenv=0.6,
                          poly=False, gain=0.8),
    "Growl (wobble)": dict(osc="growl", voices=2, detune=0.1, sub=0.6, cutoff=450, res=0.55, drive=20, wobble=0.85,
                           rate=8, glide=0.03, attack=0.003, decay=0.2, sustain=1.0, release=0.06, fenv=0.3,
                           poly=False, gain=0.75),
    "Sub": dict(osc="sine", voices=1, detune=0, sub=0.0, cutoff=18000, res=0.0, drive=3, wobble=0.0, rate=4,
                glide=0.04, attack=0.004, decay=0.1, sustain=1.0, release=0.08, fenv=0.0, poly=False, gain=1.0),
    "808": dict(osc="808", voices=1, detune=0, sub=0.0, cutoff=18000, res=0.0, drive=9, wobble=0.0, rate=4,
                glide=0.08, attack=0.002, decay=1.1, sustain=0.0, release=0.4, fenv=0.0, poly=False, gain=1.0),
    "Pluck": dict(osc="saw", voices=2, detune=0.08, sub=0.0, cutoff=1400, res=0.3, drive=2, wobble=0.0, rate=4,
                  glide=0.0, attack=0.002, decay=0.25, sustain=0.0, release=0.2, fenv=2.5, poly=True, gain=0.6),
    "Nappe": dict(osc="saw", voices=5, detune=0.18, sub=0.0, cutoff=2600, res=0.15, drive=0, wobble=0.1, rate=2,
                  glide=0.0, attack=0.35, decay=0.5, sustain=0.8, release=0.9, fenv=0.0, poly=True, gain=0.35),
    "Lead": dict(osc="square", voices=2, detune=0.12, sub=0.0, cutoff=3200, res=0.35, drive=6, wobble=0.0, rate=4,
                 glide=0.05, attack=0.01, decay=0.2, sustain=0.7, release=0.15, fenv=1.0, poly=False, gain=0.45),
}


def midi_hz(m):
    return 440.0 * 2 ** ((np.asarray(m, dtype=float) - 69) / 12)


@dataclass
class Lane:
    """Une partie mélodique : notes (pas de départ, longueur en pas, note MIDI)."""
    synth: str = "Reese (neuro)"
    notes: list = field(default_factory=list)
    params: dict = field(default_factory=dict)   # réglages qui remplacent ceux du préréglage
    volume: float = 0.0                          # dB
    reverb: float = 0.0                          # 0..1

    def settings(self) -> dict:
        s = dict(SYNTHS[self.synth])
        s.update(self.params)
        return s


@dataclass
class Pattern:
    bpm: float = 174.0
    swing: float = 0.0           # 0..0.6 : retarde les doubles-croches paires
    bars: int = 2
    key: int = 5                 # Fa
    scale: str = "Mineure"
    drums: dict = field(default_factory=dict)          # rangée -> tableau (pas) 0 / 1 / 2 (accent)
    drum_sound: dict = field(default_factory=dict)     # rangée -> nom de son de la bibliothèque
    drum_volume: dict = field(default_factory=dict)    # rangée -> dB
    bass: Lane = field(default_factory=lambda: Lane("Reese (neuro)"))
    lead: Lane = field(default_factory=lambda: Lane("Pluck", reverb=0.3))
    drum_bus: float = 0.0        # dB

    def __post_init__(self):
        for key, _, snd in DRUM_ROWS:
            self.drums.setdefault(key, np.zeros(self.steps, np.int8))
            self.drum_sound.setdefault(key, snd)
            self.drum_volume.setdefault(key, 0.0)

    @property
    def steps(self) -> int:
        return self.bars * STEPS

    def set_bars(self, bars: int):
        """Change la longueur ; les motifs existants sont répétés ou coupés."""
        old = self.steps
        self.bars = bars
        for k, arr in self.drums.items():
            self.drums[k] = np.resize(arr, self.steps).astype(np.int8) if old else np.zeros(self.steps, np.int8)
        for lane in (self.bass, self.lead):
            if bars * STEPS > old and old:
                rep = []
                for r in range(1, (bars * STEPS) // old):
                    rep += [(s + r * old, ln, m) for s, ln, m in lane.notes]
                lane.notes = lane.notes + rep
            lane.notes = [(s, min(ln, self.steps - s), m) for s, ln, m in lane.notes if s < self.steps]

    def step_len(self) -> float:
        return 60.0 / self.bpm / 4 * SR

    def length(self) -> int:
        return int(round(self.steps * self.step_len()))

    def step_time(self, step: int) -> int:
        """Position (échantillons) d'un pas, avec le swing appliqué aux pas impairs."""
        t = step * self.step_len()
        if step % 2 == 1:
            t += self.swing * 0.5 * self.step_len()
        return int(round(t))

    def scale_notes(self):
        return sorted({(self.key + d) % 12 for d in SCALES[self.scale]})

    def copy(self) -> "Pattern":
        return copy.deepcopy(self)


# =====================================================================
# Oscillateurs (PolyBLEP : sans crénelage)
# =====================================================================
def _polyblep(t, dt):
    """Correction PolyBLEP vectorisée (t = phase 0..1, dt = incrément de phase)."""
    y = np.zeros_like(t)
    m1 = t < dt
    x = t[m1] / dt[m1]
    y[m1] = x + x - x * x - 1.0
    m2 = t > 1.0 - dt
    x = (t[m2] - 1.0) / dt[m2]
    y[m2] = x * x + x + x + 1.0
    return y


def osc(kind: str, freq: np.ndarray, phase0=0.0):
    """freq : fréquence instantanée par échantillon. Retourne (signal, phase finale)."""
    dt = np.clip(freq / SR, 1e-7, 0.49)
    ph = (phase0 + np.cumsum(dt)) % 1.0
    if kind == "sine":
        y = np.sin(2 * np.pi * ph)
    elif kind == "saw":
        y = 2.0 * ph - 1.0 - _polyblep(ph, dt)
    elif kind == "square":
        y = np.where(ph < 0.5, 1.0, -1.0) + _polyblep(ph, dt) - _polyblep((ph + 0.5) % 1.0, dt)
    else:
        y = np.sin(2 * np.pi * ph)
    return y, float(ph[-1]) if len(ph) else phase0


def _adsr(n_on: int, n_total: int, a, d, s, r):
    """Enveloppe : attaque, déclin, maintien pendant n_on échantillons, puis relâchement."""
    t = np.arange(n_total) / SR
    a, d, r = max(a, 1e-4), max(d, 1e-4), max(r, 1e-4)
    env = np.where(t < a, t / a, s + (1 - s) * np.exp(-(t - a) / (d / 3)))
    on_t = n_on / SR
    level_off = (on_t / a if on_t < a else s + (1 - s) * np.exp(-(on_t - a) / (d / 3)))
    rel = level_off * np.exp(-(t - on_t) / (r / 4))
    env = np.where(t < on_t, env, rel)
    return env


# =====================================================================
# Rendu des parties
# =====================================================================
def _note_audio(st: dict, f0: float, n_on: int) -> np.ndarray:
    """Une note polyphonique (pluck, nappe…)."""
    n = n_on + int(st["release"] * SR * 1.2)
    freq = np.full(n, f0)
    y = np.zeros(n)
    nv = max(1, st["voices"])
    for v in range(nv):
        det = (v - (nv - 1) / 2) * st["detune"] / max(1, nv - 1) if nv > 1 else 0
        o, _ = osc(st["osc"], freq * 2 ** (det / 12), phase0=(v * 0.37) % 1)
        y += o / nv
    env = _adsr(n_on, n, st["attack"], st["decay"], st["sustain"], st["release"])
    return y * env


def _filter_mod(x: np.ndarray, st: dict, pattern: Pattern, fenv: np.ndarray | None, block=128) -> np.ndarray:
    """Filtre en échelle (type Moog) avec wobble synchronisé au tempo et enveloppe de filtre."""
    if st["cutoff"] >= 17000 and st["wobble"] <= 0 and (fenv is None or st["fenv"] <= 0):
        return x
    lf = LadderFilter(mode=LadderFilter.Mode.LPF24, cutoff_hz=float(st["cutoff"]), resonance=float(st["res"]),
                      drive=1.0)
    n = len(x)
    out = np.empty(n, np.float32)
    beat = 60.0 / pattern.bpm * SR
    period = beat * 4 / max(1, st["rate"])                  # rate 8 = croche
    for i in range(0, n, block):
        j = min(n, i + block)
        c = st["cutoff"]
        if st["wobble"] > 0:
            lfo = 0.5 - 0.5 * np.cos(2 * np.pi * (i / period))
            c = c * 2 ** (st["wobble"] * 4.5 * lfo)
        if fenv is not None and st["fenv"] > 0:
            c = c * 2 ** (st["fenv"] * float(fenv[i]))
        lf.cutoff_hz = float(np.clip(c, 30, 18000))
        out[i:j] = lf(x[i:j].astype(np.float32)[None, :], SR, reset=False)[0]
    return out


def render_lane(lane: Lane, pattern: Pattern, total: int) -> np.ndarray:
    """Rend une partie mélodique sur `total` échantillons (mono → stéréo)."""
    st = lane.settings()
    out = np.zeros(total)
    fenv = None
    if not lane.notes:
        return np.zeros((2, total), np.float32)
    notes = sorted(lane.notes)
    if st["poly"]:
        fenv_full = np.zeros(total)
        for s, ln, m in notes:
            a = pattern.step_time(s)
            n_on = max(1, pattern.step_time(s + ln) - a)
            y = _note_audio(st, float(midi_hz(m)), n_on)
            if st["fenv"] > 0:
                t = np.arange(len(y)) / SR
                fe = np.exp(-t / 0.12)
                y = _filter_mod(y, st, pattern, fe)
            e = min(total, a + len(y))
            out[a:e] += y[: e - a]
        y = out
    else:
        # synthé monophonique : une seule voix continue, avec glissé entre les notes (basse)
        freq = np.zeros(total)
        gate = np.zeros(total, bool)
        fenv = np.zeros(total)
        cur = midi_hz(notes[0][2])
        for idx, (s, ln, m) in enumerate(notes):
            a = pattern.step_time(s)
            b = min(total, pattern.step_time(s + ln))
            target = float(midi_hz(m))
            seg = np.arange(b - a) / SR
            if st["glide"] > 0 and idx > 0 and pattern.step_time(notes[idx - 1][0] + notes[idx - 1][1]) >= a - 2:
                freq[a:b] = target * (cur / target) ** np.exp(-seg / (st["glide"] / 3))
            else:
                freq[a:b] = target
            gate[a:b] = True
            fenv[a:b] = np.exp(-seg / 0.15)
            cur = target
            if b < total:
                freq[b:] = target
        # hauteur maintenue pendant le relâchement
        first = pattern.step_time(notes[0][0])
        freq[:first] = midi_hz(notes[0][2])
        # amplitude : attaque à chaque nouvelle note, relâchement entre les notes
        env = np.zeros(total)
        for s, ln, m in notes:
            a = pattern.step_time(s)
            n_on = max(1, pattern.step_time(s + ln) - a)
            e_len = n_on + int(st["release"] * SR * 1.2)
            e = _adsr(n_on, e_len, st["attack"], st["decay"], st["sustain"], st["release"])
            end = min(total, a + e_len)
            env[a:end] = np.maximum(env[a:end], e[: end - a])
        y = np.zeros(total)
        nv = max(1, st["voices"])
        kind = st["osc"]
        if kind == "808":
            # 808 : sinus avec chute de hauteur à l'attaque, saturé
            bend = np.ones(total)
            for s, ln, m in notes:
                a = pattern.step_time(s)
                k = min(total - a, int(0.08 * SR))
                bend[a:a + k] = 1 + 1.2 * np.exp(-np.arange(k) / SR / 0.012)
            o, _ = osc("sine", freq * bend)
            y = o
        elif kind == "growl":
            # growl : modulation de fréquence + deux formants, le timbre « parle » avec le wobble
            mod, _ = osc("sine", freq * 2.0)
            for v in range(nv):
                det = (v - (nv - 1) / 2) * st["detune"]
                o, _ = osc("saw", freq * 2 ** (det / 12) * (1 + 0.35 * mod))
                y += o / nv
        else:
            for v in range(nv):
                det = (v - (nv - 1) / 2) * st["detune"] / max(1, nv - 1) if nv > 1 else 0
                o, _ = osc(kind, freq * 2 ** (det / 12), phase0=(v * 0.31) % 1)
                y += o / nv
        if st["sub"] > 0:
            o, _ = osc("sine", freq / 2)
            sub = o * st["sub"]
        else:
            sub = 0
        y = _filter_mod(y, st, pattern, fenv) + sub
        y = y * env
    # grain (saturation) + traitement
    y = y.astype(np.float32)
    stereo = np.stack([y, y])
    if st["drive"] > 0:
        stereo = Distortion(drive_db=float(st["drive"]))(stereo, SR)
        stereo = stereo * 10 ** (-st["drive"] * 0.6 / 20)
    if not st["poly"] and st["osc"] in ("saw", "growl"):
        # compression « multibande » simplifiée : son de basse dense et régulier (neuro)
        stereo = Compressor(threshold_db=-18, ratio=4, attack_ms=3, release_ms=60)(stereo, SR) * 1.6
    if st["voices"] > 1 and st["poly"]:
        d = int(0.012 * SR)            # largeur stéréo pour les nappes et plucks
        stereo[1, d:] = 0.7 * stereo[1, d:] + 0.3 * stereo[0, :-d]
    stereo = stereo * st["gain"] * 10 ** (lane.volume / 20)
    if lane.reverb > 0:
        stereo = Reverb(room_size=0.7, damping=0.4, wet_level=0.35 * lane.reverb,
                        dry_level=1.0, width=1.0)(stereo.astype(np.float32), SR)
    return stereo.astype(np.float32)


def render_drums(pattern: Pattern, total: int) -> np.ndarray:
    out = np.zeros((2, total), np.float32)
    for key, _, _ in DRUM_ROWS:
        hits = pattern.drums.get(key)
        if hits is None or not hits.any():
            continue
        snd = sounds.get(pattern.drum_sound[key]) if isinstance(pattern.drum_sound[key], str) \
            else pattern.drum_sound[key]
        g = 10 ** (pattern.drum_volume.get(key, 0.0) / 20)
        for s in np.nonzero(hits)[0]:
            a = pattern.step_time(int(s))
            vel = 1.0 if hits[s] == 2 else 0.72
            e = min(total, a + snd.shape[1])
            out[:, a:e] += snd[:, : e - a] * (g * vel)
    return out * 10 ** (pattern.drum_bus / 20)


def _circular(x: np.ndarray, length: int) -> np.ndarray:
    """Replie la traîne au début : la boucle s'enchaîne sans coupure."""
    y = x[:, :length].copy()
    tail = x[:, length:]
    k = 0
    while tail.shape[1] > 0:
        m = min(length, tail.shape[1])
        y[:, :m] += tail[:, :m]
        tail = tail[:, m:]
        k += 1
    return y


def render(pattern: Pattern, loop=True, repeats=1) -> dict:
    """Rend chaque partie et le mix. loop=True : boucle circulaire ; sinon morceau linéaire répété."""
    L = pattern.length()
    tail = int(2.5 * SR)
    total = L * repeats + tail
    if repeats > 1:
        # une boucle rendue avec sa traîne, posée bout à bout : la traîne de chaque boucle
        # tombe dans la suivante, et le morceau commence proprement (rien avant le premier temps)
        one = render(pattern, loop=False)
        parts = {}
        for k in ("batterie", "basse", "melodie"):
            v = one[k]
            out = np.zeros((2, L * repeats + v.shape[1] - L), np.float32)
            for i in range(repeats):
                out[:, i * L: i * L + v.shape[1]] += v
            parts[k] = out
        parts["mix"] = master(sum(parts[k] for k in ("batterie", "basse", "melodie")))
        return parts
    # batterie, basse et mélodie sont indépendantes : calculées en parallèle sur plusieurs cœurs
    from ..hardware import executor
    ex = executor()
    f_bass = ex.submit(render_lane, pattern.bass, pattern, total)
    f_lead = ex.submit(render_lane, pattern.lead, pattern, total)
    drums = render_drums(pattern, total)
    bass, lead = f_bass.result(), f_lead.result()
    if loop:
        drums, bass, lead = (_circular(p, L) for p in (drums, bass, lead))
    parts = {"batterie": drums, "basse": bass, "melodie": lead}
    parts["mix"] = master(drums + bass + lead)
    return parts


# =====================================================================
# Motifs prêts par style, et variations
# =====================================================================
BASS_RANGE = (24, 60)      # Do1 .. Do4
LEAD_RANGE = (48, 88)      # Do3 .. Mi6


def degree(p: Pattern, d: int, base: int) -> int:
    """Degré de la gamme → note MIDI (0 = tonique, 7 = octave en gamme heptatonique)."""
    sc = SCALES[p.scale]
    return base + p.key + 12 * (d // len(sc)) + sc[d % len(sc)]


def _hits(p, row, steps, accent=()):
    arr = np.zeros(p.steps, np.int8)
    for b in range(p.bars):
        for s in steps:
            arr[b * STEPS + s] = 2 if s in accent else 1
    p.drums[row] = arr


def _notes(p, lane, items, base):
    """items : (pas, longueur, degré) pour une mesure ; répétés sur toutes les mesures."""
    out = []
    for b in range(p.bars):
        for s, ln, d in items:
            out.append((b * STEPS + s, ln, degree(p, d, base)))
    lane.notes = out


def _style_dnb(p):
    p.bpm, p.swing = 174, 0.0
    _hits(p, "kick", [0, 10], accent=[0, 10])
    _hits(p, "snare", [4, 12], accent=[4, 12])
    _hits(p, "hat", [0, 2, 4, 6, 8, 10, 12, 14], accent=[2, 6, 10, 14])
    _hits(p, "shaker", [3, 7, 11, 15])
    p.bass = Lane("Reese (neuro)")
    _notes(p, p.bass, [(0, 6, 0), (8, 2, 0), (10, 4, 5)], 36)
    p.lead = Lane("Nappe", reverb=0.45)
    _notes(p, p.lead, [(0, 16, 0), (0, 16, 2), (0, 16, 4)], 60)


def _style_neuro(p):
    p.bpm, p.swing = 174, 0.0
    _hits(p, "kick", [0, 7, 10], accent=[0, 10])
    _hits(p, "snare", [4, 12, 15], accent=[4, 12])
    _hits(p, "hat", [2, 6, 10, 14])
    _hits(p, "clap", [12])
    p.bass = Lane("Growl (wobble)")
    _notes(p, p.bass, [(0, 2, 0), (3, 1, 0), (6, 2, 1), (8, 3, 0), (13, 2, 6)], 36)
    p.lead = Lane("Pluck", reverb=0.35)
    _notes(p, p.lead, [(0, 1, 7), (3, 1, 9), (6, 1, 11), (11, 2, 9)], 60)


def _style_halftime(p):
    p.bpm, p.swing = 170, 0.0
    _hits(p, "kick", [0, 3, 14], accent=[0])
    _hits(p, "snare", [8], accent=[8])
    _hits(p, "hat", [0, 2, 4, 6, 8, 10, 12, 14], accent=[4, 12])
    _hits(p, "tom", [15])
    p.bass = Lane("Growl (wobble)", params={"rate": 4})
    _notes(p, p.bass, [(0, 7, 0), (8, 6, 5)], 36)
    p.lead = Lane("Lead", reverb=0.3)
    _notes(p, p.lead, [(0, 3, 4), (4, 2, 2), (8, 6, 0)], 60)


def _style_hiphop(p):
    p.bpm, p.swing = 90, 0.3
    _hits(p, "kick", [0, 7, 10], accent=[0])
    _hits(p, "snare", [4, 12], accent=[4, 12])
    _hits(p, "hat", [0, 2, 4, 6, 8, 10, 12, 14])
    p.bass = Lane("808")
    _notes(p, p.bass, [(0, 6, 0), (7, 3, 0), (10, 5, 4)], 36)
    p.lead = Lane("Nappe", reverb=0.4)
    _notes(p, p.lead, [(0, 8, 0), (0, 8, 2), (0, 8, 4), (8, 8, 5), (8, 8, 7), (8, 8, 9)], 60)


def _style_house(p):
    p.bpm, p.swing = 124, 0.1
    _hits(p, "kick", [0, 4, 8, 12], accent=[0, 4, 8, 12])
    _hits(p, "clap", [4, 12], accent=[4, 12])
    _hits(p, "ohat", [2, 6, 10, 14])
    _hits(p, "shaker", [1, 3, 5, 7, 9, 11, 13, 15])
    p.bass = Lane("Sub")
    _notes(p, p.bass, [(2, 2, 0), (6, 2, 0), (10, 2, 0), (14, 2, 4)], 36)
    p.lead = Lane("Pluck", reverb=0.4)
    _notes(p, p.lead, [(0, 1, 7), (3, 1, 9), (6, 1, 7), (8, 1, 11), (11, 1, 9), (14, 1, 7)], 60)


def _style_trap(p):
    p.bpm, p.swing = 140, 0.0
    _hits(p, "kick", [0, 11], accent=[0])
    _hits(p, "snare", [8], accent=[8])
    _hits(p, "hat", list(range(0, 16, 2)) + [13, 15], accent=[0, 8])
    _hits(p, "clap", [8])
    p.bass = Lane("808")
    _notes(p, p.bass, [(0, 8, 0), (11, 5, 3)], 36)
    p.lead = Lane("Pluck", reverb=0.5)
    _notes(p, p.lead, [(0, 2, 7), (4, 2, 6), (8, 2, 4), (12, 2, 3)], 60)


STYLES = {
    "Drum & bass (174)": _style_dnb,
    "Neurofunk (174)": _style_neuro,
    "Halftime (170)": _style_halftime,
    "Hip-hop (90)": _style_hiphop,
    "House (124)": _style_house,
    "Trap (140)": _style_trap,
}


def apply_style(p: Pattern, name: str):
    for key, _, _ in DRUM_ROWS:
        p.drums[key] = np.zeros(p.steps, np.int8)
    STYLES[name](p)


def clear(p: Pattern):
    for key, _, _ in DRUM_ROWS:
        p.drums[key] = np.zeros(p.steps, np.int8)
    p.bass.notes, p.lead.notes = [], []


def snap_to_scale(p: Pattern, midi: int) -> int:
    """Ramène une note sur la note de la gamme la plus proche (« notes justes seulement »)."""
    allowed = set(p.scale_notes())
    for d in (0, 1, -1, 2, -2):
        if (midi + d) % 12 in allowed:
            return midi + d
    return midi


def vary(p: Pattern, seed=None):
    """Petite variation musicale : charleston, notes fantômes, une note de basse, un roulement final."""
    rng = np.random.default_rng(seed)
    h = p.drums["hat"]
    for s in rng.choice(p.steps, size=max(1, p.steps // 8), replace=False):
        h[s] = 0 if h[s] else 1
    sn = p.drums["snare"]
    s = int(rng.choice([s for s in range(p.steps) if s % 4 in (2, 3) and not sn[s]] or [p.steps - 1]))
    sn[s] = 1                                   # note fantôme
    last = p.steps - 4
    if rng.random() < 0.6:
        p.drums["snare"][last:] = 1             # petit roulement en fin de boucle
    if p.bass.notes:
        i = int(rng.integers(len(p.bass.notes)))
        st, ln, m = p.bass.notes[i]
        new = snap_to_scale(p, m + int(rng.choice([-5, -3, 2, 3, 5, 7])))
        p.bass.notes[i] = (st, ln, int(np.clip(new, *BASS_RANGE)))


# =====================================================================
# Structure automatique : d'une boucle à un morceau complet
# =====================================================================
#  (nom, nombre de boucles, rangées de batterie gardées (None = toutes), basse, mélodie)
SONG_SECTIONS = [
    ("Intro", 2, {"hat", "shaker", "ohat"}, False, True),
    ("Montée", 1, {"snare", "hat", "clap", "shaker", "ohat", "tom"}, False, True),
    ("Drop", 4, None, True, True),
    ("Pause", 2, set(), True, True),
    ("Drop", 4, None, True, True),
    ("Fin", 2, {"kick", "snare", "hat", "clap", "ohat"}, False, True),
]
STRUCTURES = ["Boucle répétée", "Morceau complet (intro, montée, drop, pause, drop, fin)"]


def _variant(p: Pattern, drums_keep, bass_on, lead_on) -> Pattern:
    v = p.copy()
    if drums_keep is not None:
        for k in v.drums:
            if k not in drums_keep:
                v.drums[k] = np.zeros_like(v.drums[k])
    if not bass_on:
        v.bass.notes = []
    if not lead_on:
        v.lead.notes = []
    return v


def render_song(p: Pattern, structure: str = STRUCTURES[0], repeats: int = 8) -> dict:
    """Morceau prêt à exporter : boucle répétée, ou structure complète avec sections."""
    if structure == STRUCTURES[0]:
        return render(p, loop=False, repeats=repeats)
    L = p.length()
    plan = []          # (début en échantillons, rendu d'une boucle de la variante, n° de section)
    pos = 0
    cache = {}
    for si, (name, n, keep, bass_on, lead_on) in enumerate(SONG_SECTIONS):
        key = (frozenset(keep) if keep is not None else None, bass_on, lead_on)
        if key not in cache:
            cache[key] = render(_variant(p, keep, bass_on, lead_on), loop=False)
        for _ in range(n):
            plan.append((pos, cache[key], si))
            pos += L
    tail = max(v["mix"].shape[1] for v in cache.values()) - L
    total = pos + tail
    parts = {k: np.zeros((2, total), np.float32) for k in ("batterie", "basse", "melodie")}
    for start, one, si in plan:
        for k in parts:
            v = one[k]
            parts[k][:, start:start + v.shape[1]] += v
    # sons de transition : montée avant chaque drop, impact au début de chaque drop
    riser, impact = sounds.get("Montée (riser)"), sounds.get("Impact")
    starts = {}
    for start, _, si in plan:
        starts.setdefault(si, start)
    for si, (name, *_r) in enumerate(SONG_SECTIONS):
        if name == "Drop":
            d = starts[si]
            a = max(0, d - riser.shape[1])
            parts["batterie"][:, a:d] += riser[:, riser.shape[1] - (d - a):] * 0.5
            e = min(total, d + impact.shape[1])
            parts["batterie"][:, d:e] += impact[:, : e - d] * 0.6
    # fondu de fin sur la dernière section
    fin = starts[len(SONG_SECTIONS) - 1]
    ramp = np.ones(total, np.float32)
    ramp[fin:] = np.linspace(1, 0, total - fin) ** 1.5
    for k in parts:
        parts[k] *= ramp
    parts["mix"] = master(sum(parts[k] for k in ("batterie", "basse", "melodie")))
    parts["sections"] = [(SONG_SECTIONS[si][0], starts[si] / SR) for si in sorted(starts)]
    return parts


# =====================================================================
# Export MIDI (fichier standard type 1 : batterie canal 10, basse canal 1, mélodie canal 2)
# =====================================================================
GM_DRUMS = {"kick": 36, "snare": 38, "clap": 39, "hat": 42, "ohat": 46, "tom": 45, "shaker": 70, "crash": 49}
GM_PROGRAMS = {"Reese (neuro)": 38, "Growl (wobble)": 39, "Sub": 38, "808": 38, "Pluck": 84, "Nappe": 89,
               "Lead": 80}


def _vlq(n: int) -> bytes:
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append((n & 0x7F) | 0x80)
        n >>= 7
    return bytes(reversed(out))


def _track(events, name: str) -> bytes:
    """events : (tick, ordre, octets). Retourne un bloc MTrk."""
    data = b"\x00\xff\x03" + _vlq(len(name.encode("utf-8"))) + name.encode("utf-8")
    last = 0
    for tick, _, ev in sorted(events, key=lambda e: (e[0], e[1])):
        data += _vlq(tick - last) + ev
        last = tick
    data += b"\x00\xff\x2f\x00"
    return b"MTrk" + len(data).to_bytes(4, "big") + data


def export_midi(p: Pattern, path, repeats: int = 1) -> Path:
    ppq, step = 480, 120                       # 120 ticks par double-croche

    def t_of(s):
        return int(s * step + (p.swing * 0.5 * step if s % 2 else 0))
    L = p.steps
    tempo = int(60_000_000 / p.bpm)
    meta = [(0, 0, b"\xff\x51\x03" + tempo.to_bytes(3, "big")), (0, 0, b"\xff\x58\x04\x04\x02\x18\x08")]
    tracks = [_track(meta, "Tempo")]
    drums = []
    for r in range(repeats):
        for key, arr in p.drums.items():
            for s in np.nonzero(arr)[0]:
                t = t_of(r * L + int(s))
                vel = 120 if arr[s] == 2 else 90
                drums.append((t, 1, bytes([0x99, GM_DRUMS[key], vel])))
                drums.append((t + step // 2, 0, bytes([0x89, GM_DRUMS[key], 0])))
    tracks.append(_track(drums, "Batterie"))
    for ch, lane, name in ((0, p.bass, "Basse"), (1, p.lead, "Mélodie")):
        ev = [(0, 0, bytes([0xC0 | ch, GM_PROGRAMS.get(lane.synth, 80)]))]
        for r in range(repeats):
            for s, ln, m in lane.notes:
                a, b = t_of(r * L + s), t_of(r * L + s + ln)
                ev.append((a, 1, bytes([0x90 | ch, int(m), 100])))
                ev.append((b, 0, bytes([0x80 | ch, int(m), 0])))
        tracks.append(_track(ev, f"{name} ({lane.synth})"))
    head = b"MThd" + (6).to_bytes(4, "big") + (1).to_bytes(2, "big") + len(tracks).to_bytes(2, "big") + \
        ppq.to_bytes(2, "big")
    path = Path(path)
    if path.suffix.lower() not in (".mid", ".midi"):
        path = path.with_suffix(".mid")
    path.write_bytes(head + b"".join(tracks))
    return path


def master(mix: np.ndarray) -> np.ndarray:
    """Bus final : compression douce puis limiteur de crêtes transparent (−1 dBFS)."""
    from ..hifi import tp_limit
    y = Compressor(threshold_db=-14, ratio=2, attack_ms=10, release_ms=120)(mix.astype(np.float32), SR)
    return tp_limit(peak_limiter()(y, SR))
