"""Onglet Studio : barre d'outils, bibliothèque de sons, ligne de temps, voix & mastering."""
from __future__ import annotations

import copy
import traceback
from pathlib import Path

import numpy as np
from PySide6.QtCore import QMimeData, QObject, QThread, Qt, QTimer, Signal
from PySide6.QtGui import QDrag, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QBoxLayout, QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QMessageBox, QPushButton, QScrollArea, QScrollBar, QSlider, QSpinBox, QTabWidget, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

from ..theme import ACCENT_2, HOVER, MUTED, SELECT
from ..glossary import explained
from ..widgets import ABSwitch, Spectrum
from . import mastering as MS
from . import sounds
from .engine import Recorder, StudioPlayer, bounce_tracks, mixdown
from .model import SR, Project
from .timeline import MIME_SOUND, Timeline, fmt_time
from .voice import CREATIVE, FX_DEFAULT, NOTES, SCALES, VOICE_PRESETS, autotune, detect_pitch, preset_fx

AUDIO_FILTER = "Audio (*.mp3 *.wav *.flac *.m4a *.aac *.ogg *.opus *.wma *.aiff *.aif);;Tous (*.*)"


class Job(QThread):
    done = Signal(object)
    failed = Signal(str)
    status = Signal(str)

    def __init__(self, fn, *args):
        super().__init__()
        self.fn, self.args = fn, args

    def run(self):
        try:
            self.done.emit(self.fn(*self.args, status=self.status.emit))
        except Exception as exc:
            traceback.print_exc()
            self.failed.emit(str(exc))


class SoundLibrary(QTreeWidget):
    """Sons intégrés : glisser sur la ligne de temps, double-cliquer pour écouter."""
    preview = Signal(str)

    def __init__(self):
        super().__init__()
        self.setHeaderHidden(True)
        self.setDragEnabled(True)
        self.setIndentation(12)
        self.setStyleSheet("QTreeWidget { background: transparent; border: none; }"
                           "QTreeWidget::item { padding: 5px 2px; border-radius: 6px; }"
                           f"QTreeWidget::item:hover {{ background: {HOVER}; }}"
                           f"QTreeWidget::item:selected {{ background: {SELECT}; }}")
        icons = {"Percussions": "🥁", "Basses": "🎸", "Mélodies": "🎹", "Effets": "✨"}
        for cat, items in sounds.LIBRARY.items():
            top = QTreeWidgetItem([f"{icons.get(cat, '')}  {cat}"])
            top.setFlags(Qt.ItemIsEnabled)
            self.addTopLevelItem(top)
            for name, _ in items:
                it = QTreeWidgetItem([name])
                it.setData(0, Qt.UserRole, name)
                it.setToolTip(0, "Glissez sur une piste · double-clic pour écouter")
                top.addChild(it)
            top.setExpanded(True)
        self.itemDoubleClicked.connect(lambda it, _: it.data(0, Qt.UserRole) and self.preview.emit(it.data(0, Qt.UserRole)))

    def startDrag(self, actions):
        it = self.currentItem()
        name = it.data(0, Qt.UserRole) if it else None
        if not name:
            return
        md = QMimeData()
        md.setData(MIME_SOUND, name.encode())
        drag = QDrag(self)
        drag.setMimeData(md)
        drag.exec(Qt.CopyAction)


def _slider(lo, hi, val, fmt, on_change):
    """Curseur + étiquette de valeur (retourne le conteneur, le curseur)."""
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    s = QSlider(Qt.Horizontal)
    s.setRange(lo, hi)
    s.setValue(val)
    s.setFocusPolicy(Qt.NoFocus)
    lab = QLabel(fmt(val))
    lab.setObjectName("Muted")
    lab.setMinimumWidth(54)
    s.valueChanged.connect(lambda v: (lab.setText(fmt(v)), on_change(v)))
    h.addWidget(s, 1)
    h.addWidget(lab)
    return w, s


def _section(t):
    lab = QLabel(t.upper())
    lab.setObjectName("Section")
    return lab


def _scroll(widget):
    """Panneau qui défile s'il manque de hauteur (petits écrans, mode portrait)."""
    s = QScrollArea()
    s.setWidgetResizable(True)
    s.setFrameShape(QFrame.NoFrame)
    s.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    s.setWidget(widget)
    return s


class StudioPanel(QWidget):
    status = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.project = Project()
        self.master_params = copy.deepcopy(MS.DEFAULT)
        self.player = StudioPlayer(self.project, self.master_params)
        self.job = None
        self.recorder = None
        self._applying = False
        self._last_version = -1

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        # ---------------------------------------------------------- barre d'outils
        # Deux groupes : transport | outils. Côte à côte, ou l'un sous l'autre sur écran étroit.
        self.bar = QBoxLayout(QBoxLayout.LeftToRight)
        self.bar.setSpacing(6)
        row_a, bar = QHBoxLayout(), QHBoxLayout()
        row_a.setSpacing(6)
        bar.setSpacing(6)
        self.bar.addLayout(row_a)
        self.bar.addLayout(bar, 1)
        self.tool_btns = []      # (bouton, libellé complet) — libellé réduit à l'icône si l'écran est étroit
        self._compact = False
        self._mode = None

        def btn(text, tip, fn, obj=None, lay=None):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.setFocusPolicy(Qt.NoFocus)
            b.setCursor(Qt.PointingHandCursor)
            if obj:
                b.setObjectName(obj)
            b.clicked.connect(fn)
            (lay or bar).addWidget(b)
            self.tool_btns.append((b, text))
            return b

        self.play_btn = btn("▶  Lecture", "Lecture / pause (Espace)", self.toggle_play, "Play", row_a)
        self.play_btn.setMinimumWidth(120)
        self.rec_btn = btn("⏺  Enregistrer", "Enregistrer votre voix au micro (R)", self.toggle_record, None, row_a)
        btn("⏮", "Revenir au début (Début)", lambda: self.seek(0), None, row_a)
        self.time_lbl = QLabel("0:00.0")
        self.time_lbl.setStyleSheet("font-size: 13pt; font-weight: 700; padding: 0 10px;")
        row_a.addWidget(self.time_lbl)
        self.row_a = row_a
        btn("📂  Importer", "Ajouter des fichiers audio (Ctrl+I)", self.choose_files)
        self.split_btn = btn("✂  Couper", "Couper le morceau sous la tête de lecture (S)", self.split)
        self.cut_range_btn = btn("⌫  Retirer la plage", "Supprimer la plage sélectionnée et recoller la suite",
                                 self.remove_range)
        self.dup_btn = btn("⧉", "Dupliquer le morceau sélectionné (Ctrl+D)", self.duplicate)
        self.del_btn = btn("🗑", "Supprimer le morceau sélectionné (Suppr)", self.delete)
        btn("🔗  Fusionner", "Fusionner plusieurs pistes en une seule", self.merge_dialog)
        bar.addSpacing(8)
        self.undo_btn = btn("↶", "Annuler (Ctrl+Z)", self.undo)
        self.redo_btn = btn("↷", "Rétablir (Ctrl+Y)", self.redo)
        bar.addSpacing(8)
        btn("－", "Dézoomer (Ctrl + molette)", lambda: self.timeline.set_zoom(self.timeline.pps * 0.7))
        btn("＋", "Zoomer (Ctrl + molette)", lambda: self.timeline.set_zoom(self.timeline.pps * 1.4))
        btn("⤢", "Tout afficher", lambda: self.timeline.zoom_to_fit())
        bar.addSpacing(6)
        self.bpm_spin = QSpinBox()
        self.bpm_spin.setRange(0, 240)
        self.bpm_spin.setSpecialValueText("♩ —")
        self.bpm_spin.setPrefix("♩ ")
        self.bpm_spin.setToolTip("Tempo du projet (BPM) : affiche les mesures et aimante les morceaux sur les "
                                 "temps. 0 = pas de grille.")
        self.bpm_spin.valueChanged.connect(self._set_bpm)
        bar.addWidget(self.bpm_spin)
        self.snap_chk = QCheckBox("Aimant")
        self.snap_chk.setChecked(True)
        self.snap_chk.setToolTip("Aimanter les morceaux sur les temps (Maj pendant le glisser = sans aimant)")
        self.snap_chk.toggled.connect(lambda on: setattr(self.project, "snap_beats", on))
        bar.addWidget(self.snap_chk)
        bar.addStretch(1)
        self.export_btn = btn("⬇  Exporter", "Exporter le morceau final", self.export, "Primary")
        root.addLayout(self.bar)

        # ---------------------------------------------------------- corps
        body = QBoxLayout(QBoxLayout.LeftToRight)
        body.setSpacing(10)
        self.body = body

        lib_card = QFrame()
        self.lib_card = lib_card
        lib_card.setObjectName("Card")
        lib_card.setFixedWidth(220)
        ll = QVBoxLayout(lib_card)
        ll.setContentsMargins(12, 12, 8, 12)
        ll.addWidget(_section("Sons"))
        hint = QLabel("Glissez un son sur une piste.\nDouble-clic pour l'écouter.")
        hint.setObjectName("Muted")
        ll.addWidget(hint)
        self.library = SoundLibrary()
        self.library.preview.connect(self.preview_sound)
        ll.addWidget(self.library, 1)
        body.addWidget(lib_card)

        mid = QVBoxLayout()
        mid.setSpacing(0)
        tl_card = QFrame()
        tl_card.setObjectName("Card")
        tl_l = QVBoxLayout(tl_card)
        tl_l.setContentsMargins(1, 1, 1, 1)
        tl_l.setSpacing(0)
        self.timeline = Timeline(self.project)
        self.timeline.seek_requested.connect(self.seek)
        self.timeline.edited.connect(self._on_edit)
        self.timeline.selection_changed.connect(self._on_selection)
        self.timeline.dropped_sound.connect(self.add_sound)
        self.timeline.dropped_files.connect(self.import_files)
        self.timeline.track_menu_voice.connect(lambda tid: self.right.setCurrentWidget(self.voice_scroll))
        self.timeline.merge_requested.connect(self.merge)
        self.timeline.stretch_requested.connect(self.stretch_dialog)
        self.timeline.restore_requested.connect(self.apply_restore)
        self.timeline.view_changed.connect(self._sync_scroll)
        tl_l.addWidget(self.timeline, 1)
        self.hscroll = QScrollBar(Qt.Horizontal)
        self.hscroll.valueChanged.connect(self._on_hscroll)
        tl_l.addWidget(self.hscroll)
        mid.addWidget(tl_card, 1)
        body.addLayout(mid, 1)

        self.right = QTabWidget()
        self.right.setFixedWidth(330)
        self.voice_page = self._build_voice()
        self.voice_scroll = _scroll(self.voice_page)
        self.master_scroll = _scroll(self._build_master())
        self.right.addTab(self.voice_scroll, "🎤  Voix")
        self.right.addTab(self.master_scroll, "✨  Mastering")
        body.addWidget(self.right)
        root.addLayout(body, 1)

        # ---------------------------------------------------------- bas
        bottom = QFrame()
        bottom.setObjectName("Card")
        bl = QVBoxLayout(bottom)
        bl.setContentsMargins(12, 8, 12, 8)
        self.spectrum = Spectrum()
        self.spectrum.setMinimumHeight(60)
        self.spectrum.setMaximumHeight(70)
        bl.addWidget(self.spectrum)
        root.addWidget(bottom)
        self.help_lbl = QLabel()
        self.help_lbl.setObjectName("Muted")
        self.help_lbl.setWordWrap(True)
        root.addWidget(self.help_lbl)

        # ---------------------------------------------------------- raccourcis
        for key, fn in ((QKeySequence.Delete, self.delete), (Qt.Key_Backspace, self.delete),
                        (Qt.Key_S, self.split), (QKeySequence.Undo, self.undo), (QKeySequence("Ctrl+Y"), self.redo),
                        (QKeySequence("Ctrl+D"), self.duplicate), (Qt.Key_R, self.toggle_record),
                        (Qt.Key_Home, lambda: self.seek(0)), (QKeySequence("Ctrl+I"), self.choose_files)):
            QShortcut(QKeySequence(key), self, activated=fn, context=Qt.WidgetWithChildrenShortcut)

        self.gain_timer = QTimer(self, singleShot=True, interval=600, timeout=self._recompute_gain)
        self._refresh()

    # ================================================================ panneaux de droite
    def _build_voice(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(8)
        self.voice_track_lbl = QLabel("Sélectionnez une piste")
        self.voice_track_lbl.setStyleSheet("font-weight: 700; font-size: 11pt;")
        v.addWidget(self.voice_track_lbl)

        v.addWidget(_section("Effets (s'entendent en direct)"))
        self.voice_preset = QComboBox()
        self.voice_preset.addItems(list(VOICE_PRESETS))
        self.voice_preset.currentTextChanged.connect(self._voice_preset)
        v.addWidget(self.voice_preset)
        grid = QGridLayout()
        grid.setVerticalSpacing(4)
        self.fx_widgets = {}
        rows = [("compression", "Compression", 0, 100, lambda x: f"{x} %"),
                ("chaleur", "Chaleur", -6, 6, lambda x: f"{x:+d} dB"),
                ("brillance", "Brillance", -6, 6, lambda x: f"{x:+d} dB"),
                ("doubleur", "Doubleur", 0, 100, lambda x: f"{x} %"),
                ("echo", "Écho", 0, 100, lambda x: f"{x} %"),
                ("reverb", "Réverb", 0, 100, lambda x: f"{x} %")]
        for r, (key, label, lo, hi, f) in enumerate(rows):
            grid.addWidget(explained(label), r, 0)
            scale = 100 if hi == 100 else 1
            box, s = _slider(lo, hi, 0, f, lambda val, k=key, sc=scale: self._set_fx(k, val / sc))
            grid.addWidget(box, r, 1)
            self.fx_widgets[key] = (s, scale)
        v.addLayout(grid)
        self.fx_clean = QCheckBox("Nettoyer le souffle et les bruits de fond")
        self.fx_clean.toggled.connect(lambda on: self._set_fx("nettoyage", on))
        v.addWidget(self.fx_clean)
        h = QHBoxLayout()
        h.addWidget(QLabel("Effet spécial"))
        self.fx_creative = QComboBox()
        self.fx_creative.addItems(CREATIVE)
        self.fx_creative.currentTextChanged.connect(lambda t: self._set_fx("creatif", t))
        h.addWidget(self.fx_creative, 1)
        v.addLayout(h)

        v.addSpacing(6)
        v.addWidget(_section("Autotune & hauteur"))
        g2 = QGridLayout()
        g2.addWidget(QLabel("Tonalité"), 0, 0)
        self.at_key = QComboBox()
        self.at_key.addItem("Automatique (détectée)", -1)
        for i, n in enumerate(NOTES):
            self.at_key.addItem(n, i)
        g2.addWidget(self.at_key, 0, 1)
        g2.addWidget(QLabel("Gamme"), 1, 0)
        self.at_scale = QComboBox()
        self.at_scale.addItems(list(SCALES))
        g2.addWidget(self.at_scale, 1, 1)
        g2.addWidget(QLabel("Intensité"), 2, 0)
        box, self.at_amount = _slider(0, 100, 100, lambda x: f"{x} %", lambda v: None)
        g2.addWidget(box, 2, 1)
        g2.addWidget(QLabel("Style"), 3, 0)
        box, self.at_speed = _slider(0, 100, 0, lambda x: "robot" if x < 10 else ("naturel" if x > 50 else "doux"),
                                     lambda v: None)
        g2.addWidget(box, 3, 1)
        g2.addWidget(QLabel("Transposer"), 4, 0)
        self.at_transpose = QSpinBox()
        self.at_transpose.setRange(-12, 12)
        self.at_transpose.setSuffix(" demi-tons")
        g2.addWidget(self.at_transpose, 4, 1)
        v.addLayout(g2)
        self.at_btn = QPushButton("🎵  Appliquer à la piste")
        self.at_btn.setObjectName("Primary")
        self.at_btn.setMinimumHeight(38)
        self.at_btn.clicked.connect(self.apply_autotune)
        v.addWidget(self.at_btn)
        note = QLabel("Ctrl+Z pour revenir à la voix d'origine.")
        note.setObjectName("Muted")
        v.addWidget(note)
        v.addStretch(1)
        return w

    def _build_master(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(8)
        self.auto_btn = QPushButton("✨  Remasteriser automatiquement")
        self.auto_btn.setObjectName("Primary")
        self.auto_btn.setMinimumHeight(42)
        self.auto_btn.clicked.connect(self.auto_master)
        v.addWidget(self.auto_btn)
        self.auto_lbl = QLabel("Analyse le morceau et propose des réglages.\nAjustez-les ensuite à votre goût.")
        self.auto_lbl.setObjectName("Muted")
        self.auto_lbl.setWordWrap(True)
        v.addWidget(self.auto_lbl)
        v.addSpacing(4)
        self.ms_on = QCheckBox("Mastering activé")
        self.ms_on.setChecked(True)
        self.ms_on.toggled.connect(lambda on: self._set_ms("actif", on))
        v.addWidget(self.ms_on)
        grid = QGridLayout()
        grid.setVerticalSpacing(4)
        self.ms_widgets = {}
        rows = [("chaleur", "Chaleur", -6, 6, 1, lambda x: f"{x:+d} dB"),
                ("presence", "Présence", -4, 4, 1, lambda x: f"{x:+d} dB"),
                ("clarte", "Clarté", -6, 6, 1, lambda x: f"{x:+d} dB"),
                ("punch", "Punch", 0, 100, 100, lambda x: f"{x} %"),
                ("largeur", "Largeur", 70, 140, 100, lambda x: f"{x} %")]
        for r, (key, label, lo, hi, sc, f) in enumerate(rows):
            grid.addWidget(explained(label), r, 0)
            box, s = _slider(lo, hi, int(round(self.master_params[key] * sc)), f,
                             lambda val, k=key, sc=sc: self._set_ms(k, val / sc))
            grid.addWidget(box, r, 1)
            self.ms_widgets[key] = (s, sc)
        v.addLayout(grid)
        v.addWidget(explained("Volume final"))
        self.ms_target = QComboBox()
        for k, val in MS.TARGETS.items():
            self.ms_target.addItem(k, val)
        self.ms_target.currentIndexChanged.connect(lambda i: self._set_ms("cible", self.ms_target.itemData(i)))
        v.addWidget(self.ms_target)
        v.addSpacing(6)
        v.addWidget(_section("Comparer"))
        self.ms_ab = ABSwitch(("Avant", "Après"))
        self.ms_ab.setFixedSize(290, 42)
        self.ms_ab.toggled.connect(lambda on: setattr(self.player, "after", on))
        v.addWidget(self.ms_ab, 0, Qt.AlignHCenter)
        tip = QLabel("Touche Tab pour basculer. Écoute à volume égal.")
        tip.setObjectName("Muted")
        tip.setAlignment(Qt.AlignHCenter)
        v.addWidget(tip)
        self.ms_info = QLabel("")
        self.ms_info.setObjectName("Muted")
        self.ms_info.setAlignment(Qt.AlignHCenter)
        v.addWidget(self.ms_info)
        v.addStretch(1)
        return w

    # ================================================================ projet (ouvrir / nouveau)
    def set_project(self, project: Project, master: dict | None = None):
        """Remplace le projet en cours (ouverture d'un fichier, nouveau projet, restauration)."""
        from .engine import Mixer
        self.player.pause()
        self.project = project
        self.player.project = project
        self.player.mixer = Mixer(project)
        self.timeline.project = project
        self.timeline.sel_clip = self.timeline.sel_track = None
        self.timeline.range = None
        self.timeline.playhead = 0
        self.player.seek(0)
        self.master_params.clear()
        self.master_params.update(copy.deepcopy(MS.DEFAULT))
        if master:
            self.master_params.update(master)
        self._sync_ms()
        self.bpm_spin.blockSignals(True)
        self.bpm_spin.setValue(int(round(project.bpm)))
        self.bpm_spin.blockSignals(False)
        self.snap_chk.setChecked(project.snap_beats)
        self._last_version = -1
        self._refresh()
        self.timeline.zoom_to_fit()
        self.gain_timer.start()

    # ================================================================ adaptation à l'écran
    def apply_layout(self, mode: str):
        """normal / large : sons | ligne de temps | réglages ; portrait : réglages sous la ligne de temps,
        bibliothèque de sons rangée dans un onglet."""
        if mode == self._mode:
            return
        self._mode = mode
        portrait = mode == "portrait"
        idx = self.right.indexOf(self.lib_card)
        if portrait and idx < 0:
            self.body.removeWidget(self.lib_card)
            self.lib_card.setMinimumWidth(0)
            self.lib_card.setMaximumWidth(16777215)
            self.right.insertTab(0, self.lib_card, "🎵  Sons")
        elif not portrait and idx >= 0:
            self.right.removeTab(idx)
            self.body.insertWidget(0, self.lib_card)
            self.lib_card.show()
        self.bar.setDirection(QBoxLayout.TopToBottom if portrait else QBoxLayout.LeftToRight)
        if portrait:
            self.row_a.addStretch(0)
            self.body.setDirection(QBoxLayout.TopToBottom)
            self.right.setMinimumWidth(0)
            self.right.setMaximumWidth(16777215)
            self.right.setMaximumHeight(420)
            self.right.setCurrentWidget(self.voice_scroll)
        else:
            self.body.setDirection(QBoxLayout.LeftToRight)
            large = mode == "large"
            self.lib_card.setFixedWidth(260 if large else 220)
            self.right.setFixedWidth(380 if large else 330)
            self.right.setMaximumHeight(16777215)

    def set_compact(self, on: bool):
        """Barre d'outils en icônes seules quand la fenêtre est étroite (libellés en infobulle)."""
        if on == self._compact:
            return
        self._compact = on
        for b, text in self.tool_btns:
            if b is self.play_btn:
                continue
            b.setText(text.split("  ")[0] if on else text)
        self.play_btn.setMinimumWidth(56 if on else 120)
        self.snap_chk.setText("🧲" if on else "Aimant")

    # ================================================================ état / rafraîchissement
    def _refresh(self):
        pr = self.project
        has_clip = self.timeline.sel_clip is not None and pr.find_clip(self.timeline.sel_clip)[1] is not None
        if not has_clip:
            self.timeline.sel_clip = None
        if self.timeline.sel_track is not None and pr.track(self.timeline.sel_track) is None:
            self.timeline.sel_track = None
        if self.timeline.sel_track is None and pr.tracks:
            self.timeline.sel_track = pr.tracks[0].id
        self.dup_btn.setEnabled(has_clip)
        self.del_btn.setEnabled(has_clip)
        self.cut_range_btn.setVisible(self.timeline.range is not None)
        self.undo_btn.setEnabled(pr.can_undo())
        self.redo_btn.setEnabled(pr.can_redo())
        self.export_btn.setEnabled(not pr.is_empty())
        self._sync_voice_panel()
        self._sync_scroll()
        self._help()
        self.timeline.update()

    def _help(self):
        pr = self.project
        if pr.is_empty():
            msg = "💡 Commencez par glisser un fichier audio ou un son de la bibliothèque sur la ligne de temps."
        elif self._sel_track() is not None and self._sel_track().auto_on:
            msg = ("💡 Automatisation du volume : cliquez pour ajouter un point, glissez-le (haut = plus fort), "
                   "clic droit pour le supprimer. Recliquez sur « A » pour revenir à l'édition des morceaux.")
        elif self.timeline.sel_clip:
            msg = ("💡 Glissez le morceau pour le déplacer · tirez ses bords pour le raccourcir · "
                   "S pour couper · clic droit pour plus d'options.")
        elif self.timeline.range:
            msg = "💡 Plage sélectionnée : « Retirer la plage » pour raccourcir, ou Exporter pour n'exporter qu'elle."
        else:
            msg = ("💡 Cliquez un morceau pour le modifier · glissez dans la règle du haut pour sélectionner "
                   "une plage · ✨ Mastering pour finaliser.")
        self.help_lbl.setText(msg + "   ·   F1 : aide détaillée")

    def _on_edit(self):
        self._refresh()
        self.gain_timer.start()

    def _on_selection(self):
        self._refresh()

    def _sync_scroll(self):
        tl = self.timeline
        total = tl.total_seconds()
        vis = tl.visible_seconds()
        self.hscroll.blockSignals(True)
        self.hscroll.setRange(0, int(max(0, total - vis) * 10))
        self.hscroll.setPageStep(int(vis * 10))
        self.hscroll.setValue(int(tl.offset * 10))
        self.hscroll.blockSignals(False)

    def _on_hscroll(self, v):
        self.timeline.offset = v / 10
        self.timeline.update()

    # ================================================================ lecture
    def toggle_play(self):
        if self.player.playing:
            self.player.pause()
            if self.recorder:
                self.toggle_record()
        else:
            if self.project.is_empty() and not self.recorder:
                return
            self.player.seek(self.timeline.playhead if not self.player.playing else self.player.pos)
            self.player.play()

    def seek(self, samples):
        self.timeline.playhead = int(samples)
        self.player.seek(samples)
        self.timeline.update()

    def skip(self, seconds):
        self.seek(max(0, self.timeline.playhead + seconds * SR))

    def toggle_ab(self):
        self.ms_ab.setChecked(not self.ms_ab.isChecked())

    def preview_sound(self, name):
        import sounddevice as sd
        sd.play(sounds.get(name).T, SR)

    def animate(self):
        """Appelé ~30 fois/s par la fenêtre principale quand l'onglet est visible."""
        pl = self.player
        if pl.error:
            err, pl.error = pl.error, None
            self.status.emit(f"Erreur de lecture : {err}")
        if pl.playing:
            pos = pl.audible_pos()
            self.timeline.playhead = pos
            self.timeline.follow(pos)
            self.timeline.meters = dict(pl.mixer.meters)
        else:
            self.timeline.meters = {}
        frame = pl.visual_frame()
        self.spectrum.update_frame(frame)
        self.time_lbl.setText(fmt_time(self.timeline.playhead, precise=True))
        label = "⏸  Pause" if pl.playing else "▶  Lecture"
        if self._compact:
            label = label.split("  ")[0]
        if self.play_btn.text() != label:
            self.play_btn.setText(label)
        if self.recorder:
            lvl = self.recorder.level
            self.rec_btn.setText(f"⏹  Arrêter  {'●' if int(pl.pos / SR * 2) % 2 else '○'}")
            self.rec_btn.setStyleSheet(f"background: rgba(239,68,68,{0.35 + min(0.6, lvl * 6):.2f}); color: white;")
        if self.project.version != self._last_version:
            self._last_version = self.project.version
            self._refresh()
        self.timeline.update()

    # ================================================================ import / sons
    def choose_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Ajouter des fichiers audio", str(Path.home() / "Music"),
                                                AUDIO_FILTER)
        if paths:
            self.import_files(paths, None, None)

    def import_files(self, paths, track_id, pos):
        from ..separation import decode

        def work(status):
            out = []
            for p in paths:
                status(f"Ouverture de {Path(p).name}…")
                out.append((Path(p).stem, decode(p)))
            return out

        def done(items):
            t = self.project.track(track_id) if track_id else None
            p = pos
            for name, audio in items:
                c = self.project.import_audio(audio, name, t, p)
                p = c.end if t else None      # plusieurs fichiers sur une piste : à la suite
                self.timeline.sel_clip = c.id
            if len(self.project.tracks) == len(items) and pos is None:
                self.timeline.zoom_to_fit()
            self.status.emit(f"{len(items)} fichier(s) ajouté(s).")
            self._on_edit()
        self._run(work, done)

    def add_sound(self, name, track_id, pos):
        t = self.project.track(track_id) if track_id else None
        c = self.project.import_audio(sounds.get(name), name, t, pos if pos is not None else self.timeline.playhead)
        self.timeline.sel_clip = c.id
        self._on_edit()

    def add_audio(self, audio, name):
        """Depuis l'onglet Améliorer : ajoute le morceau sur une nouvelle piste."""
        c = self.project.import_audio(audio, name, None, 0)
        self.timeline.sel_clip = c.id
        self.timeline.zoom_to_fit()
        self._on_edit()

    # ================================================================ édition
    def split(self):
        n = self.project.split_at(self.timeline.playhead)
        self.status.emit("Coupé." if n else "Placez la tête de lecture sur un morceau pour le couper.")
        self._on_edit()

    def delete(self):
        if self.timeline.sel_clip:
            self.project.delete_clip(self.timeline.sel_clip)
            self.timeline.sel_clip = None
            self._on_edit()

    def duplicate(self):
        if self.timeline.sel_clip:
            d = self.project.duplicate_clip(self.timeline.sel_clip)
            if d:
                self.timeline.sel_clip = d.id
            self._on_edit()

    def remove_range(self):
        if self.timeline.range:
            a, b = self.timeline.range
            self.project.remove_range(a, b)
            self.timeline.range = None
            self.status.emit(f"{(b - a) / SR:.1f} s retirées.")
            self._on_edit()

    def undo(self):
        self.project.undo()
        self._on_edit()

    def redo(self):
        self.project.redo()
        self._on_edit()

    def merge_dialog(self):
        tracks = [t for t in self.project.tracks if t.clips]
        if len(tracks) < 2:
            QMessageBox.information(self, "Fusionner", "Il faut au moins deux pistes avec du son pour fusionner.")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Fusionner des pistes")
        v = QVBoxLayout(dlg)
        v.addWidget(QLabel("Cochez les pistes à réunir en une seule (effets compris) :"))
        boxes = []
        for t in tracks:
            cb = QCheckBox(t.name)
            cb.setChecked(True)
            boxes.append((cb, t.id))
            v.addWidget(cb)
        ok = QPushButton("🔗  Fusionner")
        ok.setObjectName("Primary")
        ok.clicked.connect(dlg.accept)
        v.addWidget(ok)
        if dlg.exec():
            ids = [tid for cb, tid in boxes if cb.isChecked()]
            if len(ids) >= 2:
                self.merge(ids)

    def merge(self, ids):
        self.player.pause()
        new = bounce_tracks(self.project, ids, name="Fusion")
        if new:
            self.timeline.sel_track = new.id
            self.status.emit(f"{len(ids)} pistes fusionnées.")
        self._on_edit()

    # ================================================================ tempo
    def _set_bpm(self, v):
        if self.project.bpm != float(v):
            self.project.bpm = float(v)
            self.project._changed()
            self.timeline.update()

    def stretch_dialog(self, clip_id):
        """Changer le tempo et/ou la hauteur d'un morceau, ou le caler sur le tempo du projet."""
        from PySide6.QtWidgets import QDoubleSpinBox, QFormLayout
        _, c = self.project.find_clip(clip_id)
        if not c:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Tempo et hauteur du morceau")
        v = QVBoxLayout(dlg)
        f = QFormLayout()
        speed = QDoubleSpinBox()
        speed.setRange(25, 400)
        speed.setDecimals(1)
        speed.setSuffix(" %")
        speed.setValue(100)
        speed.setToolTip("Vitesse : 110 % = 10 % plus rapide (la hauteur ne change pas)")
        semis = QSpinBox()
        semis.setRange(-12, 12)
        semis.setSuffix(" demi-tons")
        semis.setToolTip("Hauteur : sans changer la vitesse")
        f.addRow("Vitesse", speed)
        f.addRow("Hauteur", semis)
        if self.project.bpm > 0:
            orig = QDoubleSpinBox()
            orig.setRange(40, 250)
            orig.setDecimals(1)
            orig.setSuffix(" BPM")
            orig.setValue(self.project.bpm)
            orig.setToolTip("Indiquez le tempo d'origine du morceau : il sera calé sur le tempo du projet")
            orig.valueChanged.connect(lambda x: speed.setValue(self.project.bpm / x * 100))
            f.addRow(f"Tempo d'origine (projet : {self.project.bpm:.0f})", orig)
        v.addLayout(f)
        note = QLabel("Traitement haute qualité : la voix garde son timbre. Ctrl+Z pour annuler.")
        note.setObjectName("Muted")
        v.addWidget(note)
        ok = QPushButton("⏱  Appliquer")
        ok.setObjectName("Primary")
        ok.clicked.connect(dlg.accept)
        v.addWidget(ok)
        if dlg.exec():
            self.apply_stretch(clip_id, speed.value() / 100, float(semis.value()))

    def apply_stretch(self, clip_id, speed, semitones):
        from .model import stretch_audio
        _, c = self.project.find_clip(clip_id)
        if not c or (abs(speed - 1) < 1e-6 and abs(semitones) < 1e-6):
            return
        seg = self.project.sources[c.source].audio[:, c.start:c.start + c.length]

        def work(status):
            status("Changement de tempo / hauteur…")
            return stretch_audio(seg, speed, semitones)

        def done(y):
            self.project.replace_clip_audio(clip_id, y, speed, semitones)
            self.status.emit("Tempo / hauteur appliqués. Ctrl+Z pour revenir.")
            self._on_edit()
        self._run(work, done)

    def apply_restore(self, clip_id):
        """Restauration IA (Apollo) d'un morceau : recrée les aigus et détails perdus par la compression."""
        _, c = self.project.find_clip(clip_id)
        if not c:
            return
        seg = self.project.sources[c.source].audio[:, c.start:c.start + c.length]

        def work(status):
            from app.restore import restore
            return restore(seg, status)

        def done(y):
            self.project.replace_clip_audio(clip_id, y[:, :seg.shape[1]], label="restauré IA")
            self.status.emit("Restauration IA appliquée. Ctrl+Z pour revenir à l'original.")
            self._on_edit()
        self._run(work, done)

    # ================================================================ voix
    def _sel_track(self):
        return self.project.track(self.timeline.sel_track) if self.timeline.sel_track else None

    def _sync_voice_panel(self):
        t = self._sel_track()
        enabled = t is not None
        for w in self.voice_page.findChildren(QWidget):
            if w is not self.voice_track_lbl:
                w.setEnabled(enabled)
        if not t:
            self.voice_track_lbl.setText("Sélectionnez une piste")
            return
        self.voice_track_lbl.setText(f"Piste : {t.name}")
        self._applying = True
        for k, (s, sc) in self.fx_widgets.items():
            s.setValue(int(round(t.fx[k] * sc)))
        self.fx_clean.setChecked(bool(t.fx["nettoyage"]))
        self.fx_creative.setCurrentText(t.fx["creatif"])
        match = next((n for n in VOICE_PRESETS if preset_fx(n) == t.fx), None)
        self.voice_preset.setCurrentText(match or "Aucun effet")
        self._applying = False

    def _set_fx(self, key, val):
        t = self._sel_track()
        if self._applying or not t:
            return
        t.fx = dict(t.fx)
        t.fx[key] = val
        self.timeline.update()

    def _voice_preset(self, name):
        t = self._sel_track()
        if self._applying or not t:
            return
        self.project.checkpoint()
        t.fx = preset_fx(name)
        self._sync_voice_panel()
        self.timeline.update()

    def apply_autotune(self):
        t = self._sel_track()
        if not t or not t.clips:
            QMessageBox.information(self, "Autotune", "Sélectionnez une piste qui contient une voix.")
            return
        key = self.at_key.currentData()
        scale = self.at_scale.currentText()
        amount = self.at_amount.value() / 100
        speed = self.at_speed.value() / 100
        transpose = float(self.at_transpose.value())
        pr = self.project
        clips = [(c.id, pr.sources[c.source].audio[:, c.start:c.start + c.length]) for c in t.clips]

        def work(status):
            k = key
            if k < 0:
                status("Détection de la tonalité…")
                k, sc = detect_key(np.concatenate([a.mean(0) for _, a in clips]))
            res = []
            for i, (cid, audio) in enumerate(clips):
                status(f"Autotune : morceau {i + 1}/{len(clips)}…")
                res.append((cid, autotune(audio, k, scale, amount, speed, transpose)))
            return k, res

        def done(out):
            k, res = out
            pr.checkpoint()
            for cid, audio in res:
                _, c = pr.find_clip(cid)
                if c:
                    src = pr.add_source(audio, c.name + " (autotune)")
                    c.source, c.start = src.id, 0
                    c.length = min(c.length, src.length)
            pr._changed()
            self.status.emit(f"Autotune appliqué en {NOTES[k]} {scale.split(' ')[0].lower()}. "
                             "Ctrl+Z pour annuler.")
            self._on_edit()
        self._run(work, done)

    # ================================================================ mastering
    def _set_ms(self, key, val):
        if self._applying:
            return
        self.master_params[key] = val
        self.gain_timer.start()

    def _sync_ms(self):
        self._applying = True
        for k, (s, sc) in self.ms_widgets.items():
            s.setValue(int(round(self.master_params[k] * sc)))
        i = self.ms_target.findData(self.master_params["cible"])
        if i >= 0:
            self.ms_target.setCurrentIndex(i)
        self.ms_on.setChecked(self.master_params["actif"])
        self._applying = False

    def auto_master(self):
        if self.project.is_empty():
            return
        cible = self.master_params["cible"]

        def work(status):
            status("Analyse du morceau…")
            mix = mixdown(self.project, tail=False)
            return MS.auto_params(mix, cible)

        def done(out):
            p, a = out
            p["gain"] = self.master_params.get("gain", 1.0)
            self.master_params.update(p)
            self._sync_ms()
            self.auto_lbl.setText(
                f"Analyse : graves {a['graves']:+.0f} dB, aigus {a['aigus']:+.0f} dB, dynamique {a['crete']:.0f} dB, "
                f"largeur {a['largeur'] * 100:.0f} %. Réglages appliqués — comparez avec Avant / Après.")
            self.ms_ab.setChecked(True)
            self._recompute_gain()
        self._run(work, done)

    def _recompute_gain(self):
        if self.project.is_empty():
            self.ms_info.setText("")
            return
        params = copy.deepcopy(self.master_params)

        def work(status):
            mix = mixdown(self.project, tail=False)
            return MS.compute_gain(mix, params)

        def done(out):
            gain, before, final = out
            self.master_params["gain"] = gain
            self.player.before_gain = before
            if np.isfinite(final):
                txt = f"Volume final : {final:.1f} LUFS · crête réelle ≤ −1 dBTP"
                if abs(final - params["cible"]) > 1.0:
                    # qualité d'abord : on n'écrase pas la musique pour atteindre une cible extrême
                    txt += (f"\n⚠ Cible de {params['cible']:.0f} LUFS non atteignable sans distorsion : "
                            "augmentez le Punch ou choisissez une cible plus basse.")
                self.ms_info.setText(txt)
        self._run(work, done, quiet=True)

    # ================================================================ enregistrement
    def toggle_record(self):
        if self.recorder is None:
            if not Recorder.available():
                QMessageBox.warning(self, "Micro introuvable",
                                    "Aucun micro n'est disponible.\nBranchez-en un, ou autorisez l'accès dans "
                                    "Paramètres Windows › Confidentialité › Microphone.")
                return
            t = self._sel_track()
            if t is None or t.clips:
                # on enregistre sur une nouvelle piste « Voix », déjà réglée pour la voix
                n = sum(1 for x in self.project.tracks if x.name.startswith("Voix")) + 1
                t = self.project.add_track(f"Voix {n}")
                t.fx = preset_fx("Voix pop claire")
            self.timeline.sel_track = t.id
            self.timeline.recording_track = t.id
            self.rec_start = self.timeline.playhead
            self.recorder = Recorder()
            try:
                self.recorder.start()
            except Exception as exc:
                self.recorder = None
                self.timeline.recording_track = None
                QMessageBox.warning(self, "Micro", f"Impossible d'ouvrir le micro :\n{exc}\n\n"
                                    "Vérifiez Paramètres Windows › Confidentialité › Microphone.")
                return
            self.player.recorder = self.recorder
            self.player.seek(self.rec_start)
            self.player.play()
            self.status.emit("● Enregistrement… Cliquez sur Arrêter (ou R) pour terminer.")
            self._refresh()
        else:
            audio = self.recorder.stop()
            self.player.recorder = None
            self.player.pause()
            self.rec_btn.setText("⏺  Enregistrer")
            self.rec_btn.setStyleSheet("")
            tid = self.timeline.recording_track
            self.timeline.recording_track = None
            self.recorder = None
            if audio.shape[1] > SR // 4:
                t = self.project.track(tid)
                c = self.project.import_audio(audio, f"Prise {len(t.clips) + 1}" if t else "Prise", t, self.rec_start)
                self.timeline.sel_clip = c.id
                self.status.emit(f"Enregistrement ajouté ({audio.shape[1] / SR:.1f} s). Essayez l'onglet 🎤 Voix !")
            self._on_edit()

    # ================================================================ export
    def export(self):
        if self.project.is_empty():
            return
        from ..export_dialog import ExportDialog
        from ..formats import write_audio
        rng = self.timeline.range
        dur = (rng[1] - rng[0]) if rng else self.project.duration()
        dlg = ExportDialog(self, "Mon morceau", dur / SR)
        sel = None
        if rng:
            sel = QCheckBox("Exporter seulement la plage sélectionnée")
            sel.setChecked(True)
            dlg.layout().insertWidget(dlg.layout().count() - 1, sel)
        if not (dlg.exec() and dlg.result_values):
            return
        fmt, path, _ = dlg.result_values
        rate = dlg.sample_rate
        only = rng if sel is not None and sel.isChecked() else None
        params = copy.deepcopy(self.master_params)

        def work(status):
            status("Mixage des pistes…")
            a, b = only if only else (0, None)
            mix = mixdown(self.project, a, b, tail=only is None)
            status("Mastering…")
            gain, _, _ = MS.compute_gain(mix, params)
            params["gain"] = gain
            y = MS.render(mix, params)
            status("Encodage…")
            return write_audio(y, path, fmt, rate=rate)

        def done(out):
            self.status.emit(f"✔ Exporté : {Path(out).name}")
            from ..quality_report import show_report
            show_report(self, out, fmt, params["cible"] if params["actif"] else None)
        self._run(work, done)

    # ================================================================ tâches de fond
    def _run(self, work, done, quiet=False):
        if getattr(self, "_closing", False):
            return
        if self.job and self.job.isRunning():
            # une tâche à la fois : celle-ci attend son tour (rien n'est perdu)
            QTimer.singleShot(250, lambda: self._run(work, done, quiet))
            return
        self.job = Job(work)
        if not quiet:
            self.job.status.connect(self.status.emit)
        self.job.done.connect(done)
        self.job.failed.connect(lambda m: QMessageBox.critical(self, "Erreur", m))
        self.job.start()

    def close(self):
        self._closing = True
        self.gain_timer.stop()
        self.player.close()
        if self.job is not None and self.job.isRunning():
            self.job.wait(15000)


def detect_key(mono: np.ndarray):
    """Devine la tonalité d'une voix (histogramme des notes chantées)."""
    f0 = detect_pitch(mono[: SR * 120])
    v = f0[f0 > 0]
    if len(v) < 20:
        return 0, "Majeure"
    pcs = np.round(69 + 12 * np.log2(v / 440)).astype(int) % 12
    hist = np.bincount(pcs, minlength=12).astype(float)
    best, best_k, best_s = -1, 0, "Majeure"
    for s in ("Majeure", "Mineure"):
        deg = np.array(SCALES[s])
        for k in range(12):
            score = hist[(deg + k) % 12].sum() + 0.5 * hist[k]
            if score > best:
                best, best_k, best_s = score, k, s
    return best_k, best_s
