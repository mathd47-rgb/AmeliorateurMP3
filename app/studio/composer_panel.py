"""Onglet 🥁 Composer : tempo, batterie, basse, mélodie, synthés, lecture en boucle."""
from __future__ import annotations

import threading
import traceback
from pathlib import Path

import numpy as np
import sounddevice as sd
from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QBoxLayout, QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QMessageBox, QPushButton, QScrollArea, QSlider, QSpinBox, QStackedWidget, QVBoxLayout, QWidget,
)

from ..player import BLOCK, open_output
from ..theme import ACCENT, ACCENT_2
from ..glossary import explained
from ..widgets import Spectrum
from . import compose as C
from . import sounds
from .compose_widgets import DrumGrid, PianoRoll

PERCUSSION = [n for n, _ in sounds.LIBRARY["Percussions"] if "Boucle" not in n]
RATES = {"1/2 (lent)": 2, "1/4": 4, "1/8": 8, "1/16 (rapide)": 16, "1/3 (triolet)": 6}


class LoopPlayer:
    """Joue une boucle en continu ; une nouvelle version remplace l'ancienne sans arrêter la lecture."""

    def __init__(self):
        self.buf = np.zeros((2, 1), np.float32)
        self.pos = 0
        self.playing = False
        self.stream = None
        self.last = None
        self.lock = threading.Lock()

    def set_buffer(self, buf):
        with self.lock:
            old = max(1, self.buf.shape[1])
            frac = self.pos / old
            self.buf = np.ascontiguousarray(buf, dtype=np.float32)
            self.pos = int(frac * self.buf.shape[1]) % max(1, self.buf.shape[1])

    def _callback_ref(self):
        return self._cb

    def release(self):
        self.playing = False
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
            self.stream = None

    def _cb(self, outdata, frames, time, status):
        import time as _t
        self.last_cb = _t.perf_counter()
        outdata.fill(0)
        if not self.playing:
            return
        with self.lock:
            L = self.buf.shape[1]
            if L < 2:
                return
            idx = (self.pos + np.arange(frames)) % L
            y = self.buf[:, idx]
            self.pos = int((self.pos + frames) % L)
        outdata[:] = y.T
        self.last = y

    def play(self):
        import time as _t
        if self.stream is None:
            self.stream = open_output(self._cb)
        self.last_cb = _t.perf_counter()
        self.playing = True

    def pause(self):
        self.playing = False

    def audible_pos(self):
        lat = float(self.stream.latency) if self.stream is not None and self.playing else 0.0
        L = max(1, self.buf.shape[1])
        return int(self.pos - lat * C.SR) % L

    def close(self):
        self.playing = False
        if self.stream is not None:
            self.stream.stop()
            self.stream.close()
            self.stream = None


class _Bridge(QObject):
    rendered = Signal(int, object)


def _scroll(widget):
    s = QScrollArea()
    s.setWidgetResizable(True)
    s.setFrameShape(QFrame.NoFrame)
    s.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    s.setWidget(widget)
    return s


def _section(t):
    lab = QLabel(t.upper())
    lab.setObjectName("Section")
    return lab


class ComposerPanel(QWidget):
    status = Signal(str)
    send_to_studio = Signal(dict, str)        # pistes rendues, nom

    LANE_COLORS = {"bass": "#8b5cf6", "lead": "#22d3ee"}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pattern = C.Pattern(bars=2)
        C.apply_style(self.pattern, "Drum & bass (174)")
        self.player = LoopPlayer()
        self.bridge = _Bridge()
        self.bridge.rendered.connect(self._on_rendered)
        self._gen = 0
        self._busy = False
        self._pending = False
        self._applying = False
        self._undo, self._redo = [], []
        self._mode = None
        self.current = "drums"
        self.edits = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        # ---------------------------------------------------------- barre du haut
        # Trois groupes : lecture/tempo | tonalité/motifs | sortie. Une ligne sur grand écran,
        # trois lignes quand la fenêtre est étroite.
        self.bar = QBoxLayout(QBoxLayout.LeftToRight)
        self.bar.setSpacing(8)
        row_a, row_b, row_c = QHBoxLayout(), QHBoxLayout(), QHBoxLayout()
        for r in (row_a, row_b, row_c):
            r.setSpacing(8)
        self.bar.addLayout(row_a)
        self.bar.addLayout(row_b, 1)
        self.bar.addLayout(row_c)

        self.play_btn = QPushButton("▶  Lecture")
        self.play_btn.setObjectName("Play")
        self.play_btn.setMinimumWidth(120)
        self.play_btn.setToolTip("Lecture en boucle / pause (Espace)")
        self.play_btn.clicked.connect(self.toggle_play)
        row_a.addWidget(self.play_btn)
        row_a.addWidget(QLabel("Tempo"))
        self.bpm = QSpinBox()
        self.bpm.setRange(60, 200)
        self.bpm.setSuffix(" BPM")
        self.bpm.setToolTip("Vitesse du morceau (drum & bass ≈ 170–175, hip-hop ≈ 90, house ≈ 124)")
        self.bpm.valueChanged.connect(lambda v: self._set("bpm", float(v)))
        row_a.addWidget(self.bpm)
        row_a.addWidget(QLabel("Mesures"))
        self.bars = QComboBox()
        self.bars.addItems(["1", "2", "4"])
        self.bars.setToolTip("Longueur de la boucle")
        self.bars.currentTextChanged.connect(self._set_bars)
        row_a.addWidget(self.bars)
        row_a.addWidget(QLabel("Swing"))
        self.swing = QSlider(Qt.Horizontal)
        self.swing.setRange(0, 60)
        self.swing.setFixedWidth(90)
        self.swing.setToolTip("Décale légèrement un temps sur deux : rythme plus « groovy »")
        self.swing.valueChanged.connect(lambda v: self._set("swing", v / 100))
        row_a.addWidget(self.swing)

        row_b.addWidget(QLabel("Tonalité"))
        self.key = QComboBox()
        self.key.addItems(C.NOTE_NAMES)
        self.key.currentIndexChanged.connect(self._set_key)
        row_b.addWidget(self.key)
        self.scale = QComboBox()
        self.scale.addItems(list(C.SCALES))
        self.scale.currentTextChanged.connect(self._set_scale)
        row_b.addWidget(self.scale)
        row_b.addSpacing(10)
        self.style = QComboBox()
        self.style.addItem("🎵  Motifs prêts…")
        self.style.addItems(list(C.STYLES))
        self.style.setToolTip("Remplit la batterie, la basse et la mélodie dans un style")
        self.style.activated.connect(self._style)
        row_b.addWidget(self.style)
        self.vary_btn = QPushButton("🎲  Varier")
        self.vary_btn.setToolTip("Petite variation du rythme et de la basse")
        self.vary_btn.clicked.connect(self.vary)
        row_b.addWidget(self.vary_btn)
        self.clear_btn = QPushButton("🗑  Effacer")
        self.clear_btn.setToolTip("Tout effacer (Ctrl+Z pour revenir)")
        self.clear_btn.clicked.connect(self.clear)
        row_b.addWidget(self.clear_btn)
        self.undo_btn = QPushButton("↶")
        self.undo_btn.setToolTip("Annuler (Ctrl+Z)")
        self.undo_btn.clicked.connect(self.undo)
        row_b.addWidget(self.undo_btn)
        row_b.addStretch(1)
        self.structure = QComboBox()
        self.structure.addItems(["🔁  Boucle répétée", "🎬  Morceau complet"])
        self.structure.setToolTip("Morceau complet : intro, montée, drop, pause, drop et fin, construits "
                                  "automatiquement à partir de votre boucle")
        self.structure.currentIndexChanged.connect(lambda i: self.repeats.setEnabled(i == 0))
        row_c.addWidget(self.structure)
        row_c.addWidget(QLabel("Longueur"))
        self.repeats = QSpinBox()
        self.repeats.setRange(1, 64)
        self.repeats.setValue(8)
        self.repeats.setSuffix(" boucles")
        self.repeats.setToolTip("Nombre de répétitions envoyées au Studio ou exportées")
        row_c.addWidget(self.repeats)
        self.studio_btn = QPushButton("➜  Envoyer au Studio")
        self.studio_btn.setToolTip("Ajoute batterie, basse et mélodie comme pistes séparées dans le Studio")
        self.studio_btn.clicked.connect(self._send)
        row_c.addWidget(self.studio_btn)
        self.export_btn = QPushButton("⬇  Exporter")
        self.export_btn.setObjectName("Primary")
        self.export_btn.setToolTip("Exporter la composition dans un fichier")
        self.export_btn.clicked.connect(self.export)
        self.midi_btn = QPushButton("🎼  MIDI")
        self.midi_btn.setToolTip("Exporter les notes (batterie, basse, mélodie) en fichier MIDI, pour "
                                 "continuer dans un autre logiciel de musique")
        self.midi_btn.clicked.connect(self.export_midi)
        row_c.addStretch(1)
        row_c.addWidget(self.midi_btn)
        row_c.addWidget(self.export_btn)
        self.row_c = row_c
        self.tool_btns = [(b, b.text()) for b in (self.vary_btn, self.clear_btn, self.studio_btn, self.export_btn,
                                                  self.midi_btn)]
        root.addLayout(self.bar)

        # ---------------------------------------------------------- choix de la partie
        sel = QHBoxLayout()
        self.lane_group = QButtonGroup(self)
        self.lane_btns = {}
        for key, txt in (("drums", "🥁  Batterie"), ("bass", "🎸  Basse"), ("lead", "🎹  Mélodie")):
            b = QPushButton(txt)
            b.setCheckable(True)
            b.setObjectName("Lane")
            b.setMinimumHeight(38)
            b.clicked.connect(lambda _=False, k=key: self.show_lane(k))
            self.lane_group.addButton(b)
            self.lane_btns[key] = b
            sel.addWidget(b)
        sel.addSpacing(12)
        self.hint = QLabel()
        self.hint.setObjectName("Muted")
        self.hint.setWordWrap(True)
        self.hint.setMinimumWidth(10)
        sel.addWidget(self.hint, 1)
        root.addLayout(sel)

        # ---------------------------------------------------------- corps
        self.body = QBoxLayout(QBoxLayout.LeftToRight)
        self.body.setSpacing(10)
        card = QFrame()
        card.setObjectName("Card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(6, 6, 6, 6)
        self.stack = QStackedWidget()
        self.grid = DrumGrid(self.pattern)
        self.grid.changed.connect(self._edited)
        self.grid.editing.connect(self._snapshot)
        self.grid.preview.connect(self._preview_drum)
        self.roll = PianoRoll(self.pattern)
        self.roll.changed.connect(self._edited)
        self.roll.editing.connect(self._snapshot)
        self.roll.preview.connect(self._preview_note)
        self.stack.addWidget(self.grid)
        self.stack.addWidget(self.roll)
        cl.addWidget(self.stack)
        self.body.addWidget(card, 1)

        self.side = QFrame()
        self.side.setObjectName("Card")
        self.side.setFixedWidth(300)
        sl = QVBoxLayout(self.side)
        sl.setContentsMargins(14, 12, 14, 12)
        self.side_stack = QStackedWidget()
        self.side_stack.addWidget(self._build_drum_side())
        self.side_stack.addWidget(self._build_synth_side())
        sl.addWidget(_scroll(self.side_stack))
        self.body.addWidget(self.side)
        root.addLayout(self.body, 1)

        bottom = QFrame()
        bottom.setObjectName("Card")
        bl = QVBoxLayout(bottom)
        bl.setContentsMargins(12, 8, 12, 8)
        self.spectrum = Spectrum()
        self.spectrum.setMinimumHeight(56)
        self.spectrum.setMaximumHeight(64)
        bl.addWidget(self.spectrum)
        root.addWidget(bottom)

        for key, fn in ((QKeySequence.Undo, self.undo), (QKeySequence("Ctrl+Y"), self.redo)):
            QShortcut(QKeySequence(key), self, activated=fn, context=Qt.WidgetWithChildrenShortcut)

        self.render_timer = QTimer(self, singleShot=True, interval=90, timeout=self._render)
        self._sync_controls()
        self.show_lane("drums")
        self._render()

    # ================================================================ panneaux de droite
    def _build_drum_side(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(_section("Sons de la batterie"))
        tip = QLabel("Choisissez le son de chaque ligne, ou importez le vôtre.")
        tip.setObjectName("Muted")
        tip.setWordWrap(True)
        v.addWidget(tip)
        g = QGridLayout()
        self.drum_combos = {}
        for r, (key, label, _) in enumerate(C.DRUM_ROWS):
            g.addWidget(explained(label), r, 0)
            cb = QComboBox()
            cb.addItems(PERCUSSION + ["📂 Importer un son…"])
            cb.activated.connect(lambda i, k=key, c=cb: self._drum_sound(k, c))
            g.addWidget(cb, r, 1)
            self.drum_combos[key] = cb
        v.addLayout(g)
        v.addSpacing(8)
        v.addWidget(_section("Volume de la batterie"))
        self.drum_vol, lab = self._slider(-18, 6, 0, lambda x: f"{x:+d} dB", lambda x: self._set("drum_bus", float(x)))
        v.addWidget(self.drum_vol)
        help_ = QLabel("Clic : poser un coup · clic droit : coup fort (accent) · "
                       "glisser : peindre plusieurs cases · clic sur un nom : écouter.")
        help_.setObjectName("Muted")
        help_.setWordWrap(True)
        v.addSpacing(8)
        v.addWidget(help_)
        v.addStretch(1)
        return w

    def _slider(self, lo, hi, val, fmt, fn):
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        s = QSlider(Qt.Horizontal)
        s.setRange(lo, hi)
        s.setValue(val)
        s.setFocusPolicy(Qt.NoFocus)
        lab = QLabel(fmt(val))
        lab.setObjectName("Muted")
        lab.setMinimumWidth(50)
        s.valueChanged.connect(lambda x: (lab.setText(fmt(x)), None if self._applying else fn(x)))
        h.addWidget(s, 1)
        h.addWidget(lab)
        w.slider = s
        return w, lab

    def _build_synth_side(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        v.addWidget(_section("Instrument"))
        self.synth = QComboBox()
        self.synth.addItems(list(C.SYNTHS))
        self.synth.activated.connect(self._set_synth)
        v.addWidget(self.synth)
        self.synth_desc = QLabel()
        self.synth_desc.setObjectName("Muted")
        self.synth_desc.setWordWrap(True)
        v.addWidget(self.synth_desc)
        v.addSpacing(4)
        v.addWidget(_section("Son"))
        g = QGridLayout()
        g.setVerticalSpacing(4)
        self.syn = {}
        rows = [("cutoff", "Filtre", 0, 100, lambda x: f"{int(30 * 600 ** (x / 100))} Hz"),
                ("res", "Résonance", 0, 95, lambda x: f"{x} %"),
                ("drive", "Grain", 0, 30, lambda x: f"{x} dB"),
                ("wobble", "Wobble", 0, 100, lambda x: f"{x} %"),
                ("glide", "Glisse", 0, 30, lambda x: f"{x * 10} ms"),
                ("reverb", "Réverb", 0, 100, lambda x: f"{x} %"),
                ("volume", "Volume", -18, 6, lambda x: f"{x:+d} dB")]
        for r, (key, label, lo, hi, f) in enumerate(rows):
            g.addWidget(explained(label), r, 0)
            box, _ = self._slider(lo, hi, lo, f, lambda x, k=key: self._set_synth_param(k, x))
            g.addWidget(box, r, 1)
            self.syn[key] = box.slider
        v.addLayout(g)
        h = QHBoxLayout()
        h.addWidget(QLabel("Vitesse du wobble"))
        self.rate = QComboBox()
        self.rate.addItems(list(RATES))
        self.rate.activated.connect(lambda i: self._set_synth_param("rate", RATES[self.rate.currentText()]))
        h.addWidget(self.rate, 1)
        v.addLayout(h)
        v.addSpacing(6)
        self.only_scale = QCheckBox("Notes justes seulement (dans la gamme)")
        self.only_scale.setChecked(True)
        self.only_scale.toggled.connect(lambda on: setattr(self.roll, "only_scale", on))
        v.addWidget(self.only_scale)
        help_ = QLabel("Clic : ajouter une note (glisser à droite pour l'allonger) · glisser une note : la "
                       "déplacer · clic droit : la supprimer · clic sur le clavier : écouter. "
                       "Les lignes claires sont les notes de la gamme.")
        help_.setObjectName("Muted")
        help_.setWordWrap(True)
        v.addWidget(help_)
        v.addStretch(1)
        return w

    # ================================================================ état
    def _snapshot(self):
        self._undo.append(self.pattern.copy())
        self._undo = self._undo[-80:]
        self._redo.clear()

    def _restore(self, p):
        self.pattern = p
        self.grid.pattern = p
        self.roll.pattern = p
        self.show_lane(self.current)
        self._sync_controls()
        self._edited(snapshot=False)

    def set_pattern(self, p):
        """Ouverture d'un projet : nouvelle composition, historique d'annulation vidé."""
        self.player.pause()
        self._undo.clear()
        self._redo.clear()
        self._restore(p)

    def undo(self):
        if self._undo:
            self._redo.append(self.pattern.copy())
            self._restore(self._undo.pop())

    def redo(self):
        if self._redo:
            self._undo.append(self.pattern.copy())
            self._restore(self._redo.pop())

    def _lane(self):
        return self.pattern.bass if self.current == "bass" else self.pattern.lead

    def _sync_controls(self):
        self._applying = True
        p = self.pattern
        self.bpm.setValue(int(round(p.bpm)))
        self.bars.setCurrentText(str(p.bars))
        self.swing.setValue(int(p.swing * 100))
        self.key.setCurrentIndex(p.key)
        self.scale.setCurrentText(p.scale)
        self.drum_vol.slider.setValue(int(p.drum_bus))
        for key, cb in self.drum_combos.items():
            snd = p.drum_sound[key]
            if isinstance(snd, str):
                cb.setCurrentText(snd)
        if self.current in ("bass", "lead"):
            lane = self._lane()
            st = lane.settings()
            self.synth.setCurrentText(lane.synth)
            self.synth_desc.setText(SYNTH_DESC.get(lane.synth, ""))
            self.syn["cutoff"].setValue(int(round(100 * np.log(max(30, st["cutoff"]) / 30) / np.log(600))))
            self.syn["res"].setValue(int(st["res"] * 100))
            self.syn["drive"].setValue(int(st["drive"]))
            self.syn["wobble"].setValue(int(st["wobble"] * 100))
            self.syn["glide"].setValue(int(st["glide"] * 100))
            self.syn["reverb"].setValue(int(lane.reverb * 100))
            self.syn["volume"].setValue(int(lane.volume))
            rate = next((k for k, v in RATES.items() if v == st["rate"]), "1/4")
            self.rate.setCurrentText(rate)
        self.undo_btn.setEnabled(bool(self._undo))
        self._applying = False

    def show_lane(self, key):
        self.current = key
        self.lane_btns[key].setChecked(True)
        if key == "drums":
            self.stack.setCurrentWidget(self.grid)
            self.side_stack.setCurrentIndex(0)
            self.hint.setText("💡 Cliquez dans la grille pour poser des coups. Commencez par un "
                              "« Motif prêt » si vous débutez.")
        else:
            lane = self._lane()
            lo, hi = C.BASS_RANGE if key == "bass" else C.LEAD_RANGE
            self.roll.set_lane(lane, lo, hi, self.LANE_COLORS[key])
            self.stack.setCurrentWidget(self.roll)
            self.side_stack.setCurrentIndex(1)
            self.hint.setText("💡 Cliquez pour poser des notes. Avec « notes justes seulement », "
                              "tout ce que vous posez sonne bien ensemble.")
        self._sync_controls()

    # ================================================================ modifications
    def _edited(self, snapshot=True):
        self.edits += 1                      # sert à savoir si le projet a des modifications non enregistrées
        self.render_timer.start()
        self.undo_btn.setEnabled(bool(self._undo) or snapshot)

    def _changing(self):
        """Appelé avant chaque modification venant des réglages."""
        if not self._applying:
            self._snapshot()

    def _set(self, attr, val):
        if self._applying:
            return
        self._changing()
        setattr(self.pattern, attr, val)
        self._edited()

    def _set_bars(self, txt):
        if self._applying:
            return
        self._changing()
        self.pattern.set_bars(int(txt))
        self.grid.update()
        self.roll.update()
        self._edited()

    def _set_key(self, i):
        if self._applying:
            return
        self._changing()
        delta = i - self.pattern.key
        self.pattern.key = i
        # transpose les notes existantes avec la tonalité
        for lane, (lo, hi) in ((self.pattern.bass, C.BASS_RANGE), (self.pattern.lead, C.LEAD_RANGE)):
            lane.notes = [(s, ln, int(np.clip(m + delta, lo, hi))) for s, ln, m in lane.notes]
        self.roll.update()
        self._edited()

    def _set_scale(self, name):
        if self._applying:
            return
        self._changing()
        self.pattern.scale = name
        for lane in (self.pattern.bass, self.pattern.lead):
            lane.notes = [(s, ln, C.snap_to_scale(self.pattern, m)) for s, ln, m in lane.notes]
        self.roll.update()
        self._edited()

    def _style(self, idx):
        if idx <= 0:
            return
        name = self.style.itemText(idx)
        if name not in C.STYLES:
            return
        self._snapshot()
        C.apply_style(self.pattern, name)
        self.style.setCurrentIndex(0)
        self.show_lane(self.current)
        self.grid.update()
        self.status.emit("Motif chargé : modifiez-le librement (Ctrl+Z pour revenir).")
        self._edited()

    def vary(self):
        self._snapshot()
        C.vary(self.pattern)
        self.grid.update()
        self.roll.update()
        self._edited()

    def clear(self):
        self._snapshot()
        C.clear(self.pattern)
        self.grid.update()
        self.roll.update()
        self._edited()

    def _set_synth(self, _i=None):
        self._changing()
        lane = self._lane()
        lane.synth = self.synth.currentText()
        lane.params = {}
        self._sync_controls()
        self._edited()

    def _set_synth_param(self, key, x):
        if self._applying or self.current == "drums":
            return
        self._changing()
        lane = self._lane()
        if key == "cutoff":
            lane.params["cutoff"] = float(30 * 600 ** (x / 100))
        elif key == "res":
            lane.params["res"] = x / 100
        elif key == "drive":
            lane.params["drive"] = float(x)
        elif key == "wobble":
            lane.params["wobble"] = x / 100
        elif key == "glide":
            lane.params["glide"] = x / 100
        elif key == "rate":
            lane.params["rate"] = x
        elif key == "reverb":
            lane.reverb = x / 100
        elif key == "volume":
            lane.volume = float(x)
        self._edited()

    def _drum_sound(self, key, cb):
        txt = cb.currentText()
        self._changing()
        if txt.startswith("📂"):
            path, _ = QFileDialog.getOpenFileName(self, "Choisir un son", str(Path.home()),
                                                  "Audio (*.wav *.mp3 *.flac *.aiff *.ogg)")
            if not path:
                cb.setCurrentText(self.pattern.drum_sound[key] if isinstance(self.pattern.drum_sound[key], str)
                                  else PERCUSSION[0])
                return
            from ..separation import decode
            audio = decode(path)[:, : 4 * C.SR]
            pk = float(np.max(np.abs(audio))) or 1.0
            self.pattern.drum_sound[key] = (audio / pk * 0.7).astype(np.float32)
            cb.setItemText(cb.count() - 1, f"📂 {Path(path).stem[:18]}")
        else:
            self.pattern.drum_sound[key] = txt
        self._preview_drum(key)
        self._edited()

    # ================================================================ écoute
    def _preview_drum(self, key):
        snd = self.pattern.drum_sound[key]
        audio = sounds.get(snd) if isinstance(snd, str) else snd
        if not self.player.playing:
            sd.play(audio.T, C.SR)

    def _preview_note(self, midi):
        if self.player.playing:
            return
        lane = C.Lane(self._lane().synth, notes=[(0, 3, midi)], params=dict(self._lane().params))
        p = C.Pattern(bpm=self.pattern.bpm, bars=1)
        y = C.render_lane(lane, p, int(p.step_len() * 3 + 0.5 * C.SR))
        y = y / max(1e-6, float(np.max(np.abs(y)))) * 0.5
        sd.play(y.T, C.SR)

    def toggle_play(self):
        if self.player.playing:
            self.player.pause()
        else:
            sd.stop()
            self.player.play()

    # ================================================================ rendu
    def _render(self):
        if self._busy:
            self._pending = True
            return
        self._busy = True
        self._gen += 1
        gen = self._gen
        pat = self.pattern.copy()

        def work():
            try:
                mix = C.render(pat)["mix"]
                self.bridge.rendered.emit(gen, mix)
            except Exception:
                traceback.print_exc()
                self.bridge.rendered.emit(gen, None)
        threading.Thread(target=work, daemon=True).start()

    def _on_rendered(self, gen, mix):
        self._busy = False
        if mix is not None:
            self.player.set_buffer(mix)
        if self._pending:
            self._pending = False
            self._render()

    def animate(self):
        pl = self.player
        if pl.playing:
            step = pl.audible_pos() / self.pattern.step_len()
            self.grid.set_play_step(step)
            self.roll.set_play_step(step)
            frame = (pl.last, None) if pl.last is not None else None
        else:
            frame = None
            if self.grid.play_step >= 0:
                self.grid.set_play_step(-1)
                self.roll.set_play_step(-1)
        self.spectrum.update_frame(frame)
        label = "⏸  Pause" if pl.playing else "▶  Lecture"
        if self.play_btn.text() != label:
            self.play_btn.setText(label)
        self.grid.update()

    # ================================================================ sortie
    def render_song(self, status=lambda m: None):
        status("Rendu des pistes…")
        return C.render_song(self.pattern.copy(), C.STRUCTURES[self.structure.currentIndex()],
                             self.repeats.value())

    def export_midi(self):
        path, _ = QFileDialog.getSaveFileName(self, "Exporter en MIDI",
                                              str(Path.home() / "Music" / f"Compo {int(self.pattern.bpm)} BPM.mid"),
                                              "MIDI (*.mid)")
        if path:
            reps = self.repeats.value() if self.structure.currentIndex() == 0 else 1
            out = C.export_midi(self.pattern, path, reps)
            self.status.emit(f"🎼 MIDI exporté : {Path(out).name}")
            return out

    def _send(self):
        parts = self.render_song()
        self.send_to_studio.emit(parts, f"Compo {int(self.pattern.bpm)} BPM")

    def export(self):
        from ..export_dialog import ExportDialog
        from ..formats import write_audio
        dur = self.pattern.length() * self.repeats.value() / C.SR
        dlg = ExportDialog(self, f"Compo {int(self.pattern.bpm)} BPM", dur)
        if not (dlg.exec() and dlg.result_values):
            return
        fmt, path, _ = dlg.result_values
        try:
            out = write_audio(self.render_song()["mix"], path, fmt, rate=dlg.sample_rate)
            self.status.emit(f"✔ Exporté : {Path(out).name}")
            from ..quality_report import show_report
            show_report(self, out, fmt, None)
        except Exception as exc:
            QMessageBox.critical(self, "Erreur", str(exc))

    # ================================================================ disposition
    def apply_layout(self, mode):
        if mode == self._mode:
            return
        self._mode = mode
        portrait = mode == "portrait"
        if portrait:
            self.bar.setDirection(QBoxLayout.TopToBottom)
        self.body.setDirection(QBoxLayout.TopToBottom if portrait else QBoxLayout.LeftToRight)
        if portrait:
            self.side.setMinimumWidth(0)
            self.side.setMaximumWidth(16777215)
            self.side.setMaximumHeight(360)
        else:
            self.side.setFixedWidth(360 if mode == "large" else 300)
            self.side.setMaximumHeight(16777215)

    def set_compact(self, on):
        """Fenêtre étroite : barre sur deux lignes et boutons en icônes (libellés en infobulle)."""
        for b, text in self.tool_btns:
            b.setText(text.split("  ")[0] if on else text)
            if on:
                b.setToolTip(b.toolTip() or text.split("  ", 1)[-1])
        self.bar.setDirection(QBoxLayout.TopToBottom if on or self._mode == "portrait" else QBoxLayout.LeftToRight)

    def close(self):
        self.player.close()


SYNTH_DESC = {
    "Reese (neuro)": "Basse épaisse de drum & bass : deux scies désaccordées, saturées et compressées.",
    "Growl (wobble)": "Basse qui « parle » et grogne au rythme du wobble : son neurofunk / dubstep.",
    "Sub": "Basse ronde et profonde, presque pure : idéale sous une autre basse.",
    "808": "Basse de hip-hop / trap : attaque percutante, longue tenue saturée.",
    "Pluck": "Notes courtes et pincées, pour des mélodies rythmées.",
    "Nappe": "Accords larges et doux qui s'installent lentement : ambiance.",
    "Lead": "Son de mélodie principal, présent et chantant.",
}
