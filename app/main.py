"""Interface de l'Améliorateur MP3 (PySide6) — version visuelle et animée."""
from __future__ import annotations

import copy
import os

import numpy as np
import sys
import threading
import traceback
from pathlib import Path

# Lancé avec pythonw (sans console) : les erreurs vont dans journal.txt (remplacé au-delà de 2 Mo)
if sys.stderr is None or sys.stdout is None:
    _log = Path(__file__).resolve().parent.parent / "journal.txt"
    try:
        if _log.exists() and _log.stat().st_size > 2_000_000:
            _log.replace(_log.with_name("journal.ancien.txt"))
    except OSError:
        pass
    sys.stdout = sys.stderr = open(_log, "a", encoding="utf-8", buffering=1)

from PySide6.QtCore import QObject, QThread, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QBoxLayout, QButtonGroup, QCheckBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QMainWindow, QMenu, QMessageBox, QPushButton, QScrollArea, QSlider, QTabWidget, QVBoxLayout, QWidget,
)

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "app"

from app.engine import SR, blend_preset, make_params  # noqa: E402
from app.separation import STEM_LABELS  # noqa: E402
from app.theme import STEM_COLORS, STYLE  # noqa: E402
from app.widgets import ABSwitch, PlayButton, PresetCard, Spectrum, StageView, WaveformBar  # noqa: E402

PRESET_CARDS = [
    ("Naturel", "🌿", "Naturel", "Plus large et vivant, reste fidèle"),
    ("Large / immersif", "🌌", "Immersif", "Effet spatial marqué, enveloppant"),
    ("Neutre", "⚪", "Original", "Aucun effet, pour comparer"),
]

# (clé, titre, min, max, diviseur, format)
STEM_CONTROLS = [
    ("volume", "Volume", -24, 12, 2, lambda v: f"{v:+.1f} dB"),
    ("pan", "Position", -100, 100, 100,
     lambda v: "centre" if abs(v) < 0.01 else (f"G {abs(v)*100:.0f}" if v < 0 else f"D {v*100:.0f}")),
    ("largeur", "Largeur", 0, 200, 100, lambda v: f"{v*100:.0f} %"),
    ("espace", "Espace", 0, 100, 100, lambda v: f"{v*100:.0f} %"),
    ("reverb", "Réverb", 0, 40, 100, lambda v: f"{v*100:.0f} %"),
]
MASTER_CONTROLS = [
    ("grave", "Grave", -12, 12, 2, lambda v: f"{v:+.1f} dB"),
    ("brillance", "Brillance", -12, 12, 2, lambda v: f"{v:+.1f} dB"),
    ("largeur", "Largeur globale", 50, 150, 100, lambda v: f"{v*100:.0f} %"),
]


class Worker(QThread):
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


class _Bridge(QObject):
    gain_ready = Signal(int, float, float)
    updates_ready = Signal(list)


def card(widget=None, margins=(16, 16, 16, 16)) -> QFrame:
    f = QFrame()
    f.setObjectName("Card")
    if widget is not None:
        lay = QVBoxLayout(f)
        lay.setContentsMargins(*margins)
        lay.addWidget(widget)
    return f


def _page_scroll(page: QWidget) -> QScrollArea:
    """Onglet qui défile verticalement si la fenêtre est trop basse : rien n'est écrasé ni superposé."""
    s = QScrollArea()
    s.setWidgetResizable(True)
    s.setFrameShape(QFrame.NoFrame)
    s.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    s.setWidget(page)
    return s


def section(text: str) -> QLabel:
    lbl = QLabel(text.upper())
    lbl.setObjectName("Section")
    return lbl


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Améliorateur MP3")
        self.setAcceptDrops(True)
        self.setMinimumSize(640, 560)
        self.layout_mode = None

        from app.player import Player
        self.player = Player()
        self.path: Path | None = None
        self.original = None
        self.stems = None
        self.params = None
        self.worker = None
        self.preset_name = "Naturel"
        self.intensity = 1.0
        self.custom = False
        self._applying = False
        self._gain_job = 0
        self.bridge = _Bridge()
        self.bridge.gain_ready.connect(self._on_gain)

        central = QWidget()
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(20, 14, 20, 14)
        outer.setSpacing(10)

        # ---- En-tête commun : titre, messages, paramètres ----
        top = QHBoxLayout()
        title = QLabel("♪ Améliorateur MP3")
        title.setObjectName("Title")
        self.status_lbl = QLabel("")
        self.status_lbl.setObjectName("Muted")
        self.settings_btn = QPushButton("⚙  Paramètres")
        self.settings_btn.setObjectName("Link")
        self.settings_btn.clicked.connect(self.open_settings)
        self.help_btn = QPushButton("❓  Aide")
        self.help_btn.setObjectName("Link")
        self.help_btn.setToolTip("Comment faire… (F1)")
        self.help_btn.clicked.connect(lambda: self.open_help())
        self.help_dlg = None
        self.project_btn = QPushButton("🗂  Projet")
        self.project_btn.setObjectName("Link")
        self.project_btn.setToolTip("Nouveau, ouvrir, enregistrer le projet (Studio + Composer)")
        pm = QMenu(self)
        pm.addAction("📄  Nouveau projet", self.new_project)
        pm.addAction("📂  Ouvrir un projet…   Ctrl+O", self.open_project)
        pm.addAction("💾  Enregistrer   Ctrl+S", self.save_project)
        pm.addAction("💾  Enregistrer sous…", lambda: self.save_project(ask=True))
        self.project_btn.setMenu(pm)
        self.project_path = None
        self.updates = []
        self.update_btn = QPushButton("⬆  Mises à jour")
        self.update_btn.setObjectName("Link")
        self.update_btn.setToolTip("Des mises à jour des outils sont disponibles (appliquées seulement si vous le décidez)")
        self.update_btn.clicked.connect(self.open_updates)
        self.update_btn.setFocusPolicy(Qt.NoFocus)
        self.update_btn.hide()
        # indicateur d'activité : visible pendant toute opération longue (séparation, autotune, export…)
        from PySide6.QtWidgets import QProgressBar
        self.busy_bar = QProgressBar()
        self.busy_bar.setRange(0, 0)
        self.busy_bar.setFixedWidth(110)
        self.busy_bar.setMaximumHeight(8)
        self.busy_bar.setTextVisible(False)
        self.busy_bar.setToolTip("Calcul en cours…")
        self.busy_bar.hide()
        top.addWidget(title)
        top.addStretch(1)
        top.addWidget(self.busy_bar)
        top.addWidget(self.status_lbl)
        top.addSpacing(10)
        top.addWidget(self.update_btn)
        top.addWidget(self.project_btn)
        top.addWidget(self.help_btn)
        top.addWidget(self.settings_btn)
        outer.addLayout(top)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        # la barre d'onglets ne doit pas capter les flèches / Espace (réservés à la lecture)
        self.tabs.setFocusPolicy(Qt.NoFocus)
        self.tabs.tabBar().setFocusPolicy(Qt.NoFocus)
        outer.addWidget(self.tabs, 1)
        enhance = QWidget()
        self.enhance_page = enhance
        root = QVBoxLayout(enhance)
        root.setContentsMargins(0, 12, 0, 0)
        root.setSpacing(14)
        self.tabs.addTab(_page_scroll(enhance), "✨  Améliorer")
        from app.studio.panel import StudioPanel
        self.studio = StudioPanel()
        self.studio.status.connect(self.status_lbl.setText)
        studio_wrap = QWidget()
        self.studio_page = studio_wrap
        sw = QVBoxLayout(studio_wrap)
        sw.setContentsMargins(0, 12, 0, 0)
        sw.addWidget(self.studio)
        self.tabs.addTab(_page_scroll(studio_wrap), "🎛  Studio")
        from app.studio.composer_panel import ComposerPanel
        self.composer = ComposerPanel()
        self.composer.status.connect(self.status_lbl.setText)
        self.composer.send_to_studio.connect(self._composer_to_studio)
        comp_wrap = QWidget()
        self.composer_page = comp_wrap
        cw_ = QVBoxLayout(comp_wrap)
        cw_.setContentsMargins(0, 12, 0, 0)
        cw_.addWidget(self.composer)
        self.tabs.addTab(_page_scroll(comp_wrap), "🥁  Composer")
        self.tabs.currentChanged.connect(self._tab_changed)

        # ---- Onglet Améliorer : fichier ----
        head = QHBoxLayout()
        self.file_lbl = QLabel("Aucun morceau chargé")
        self.file_lbl.setStyleSheet("font-weight: 600; font-size: 11pt;")
        self.open_btn = QPushButton("📂  Ouvrir un morceau")
        self.open_btn.clicked.connect(self.choose_file)
        self.to_studio_btn = QPushButton("➜  Envoyer vers le Studio")
        self.to_studio_btn.setToolTip("Retravailler le morceau amélioré : couper, ajouter des sons, une voix…")
        self.to_studio_btn.clicked.connect(self.send_to_studio)
        self.batch_btn = QPushButton("📚  Plusieurs fichiers")
        self.batch_btn.setToolTip("Améliorer tout un album ou un dossier avec les réglages actuels")
        self.batch_btn.clicked.connect(self.batch_process)
        from app.hardware import get as _hw_get
        from app.restore import CREDIT
        self.restore_chk = QCheckBox("✨ Restauration IA")
        self.restore_chk.setChecked(bool(_hw_get("restauration_ia", False)))
        self.restore_chk.setToolTip(
            "Pour les MP3, AAC, OGG… : l'IA Apollo recrée les aigus et le détail enlevés par la compression,\n"
            "avant la séparation des instruments. Comparez avec A/B (même volume).\n"
            "Sans effet sur les fichiers sans perte (WAV, FLAC) : ils sont déjà complets.\n"
            "1re utilisation : téléchargement du modèle (66 Mo). Rapide sur carte graphique,\n"
            "environ 2× la durée du morceau sur processeur. Résultat mis en cache.\n\n" + CREDIT)
        self.restore_chk.toggled.connect(self._restore_toggled)
        head.addWidget(self.file_lbl, 1)
        head.addWidget(self.restore_chk)
        head.addWidget(self.to_studio_btn)
        head.addWidget(self.batch_btn)
        head.addWidget(self.open_btn)
        root.addLayout(head)

        # ---- Corps : scène + panneau de réglages (côte à côte, ou empilés en portrait) ----
        body = QBoxLayout(QBoxLayout.LeftToRight)
        body.setSpacing(14)
        self.body = body
        self.stage = StageView()
        self.stage.pan_changed.connect(lambda n, v: self._set_stem(n, "pan", v))
        self.stage.width_changed.connect(lambda n, v: self._set_stem(n, "largeur", v))
        self.stage.clicked_empty.connect(self.choose_file)
        body.addWidget(self.stage, 1)

        side = QFrame()
        side.setObjectName("Card")
        side.setFixedWidth(310)
        self.side = side
        self.side_layout = QBoxLayout(QBoxLayout.TopToBottom, side)
        self.side_layout.setContentsMargins(18, 18, 18, 18)
        self.side_layout.setSpacing(18)
        col_a, col_b = QWidget(), QWidget()
        sl = QVBoxLayout(col_a)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(10)
        self.side_layout.addWidget(col_a)
        self.side_layout.addWidget(col_b, 1)
        sl.addWidget(section("Ambiance"))
        self.cards = {}
        self.card_group = QButtonGroup(self)
        for key, icon, title_txt, desc in PRESET_CARDS:
            c = PresetCard(icon, title_txt, desc)
            c.clicked.connect(lambda _=False, k=key: self._choose_preset(k))
            self.card_group.addButton(c)
            self.cards[key] = c
            sl.addWidget(c)
        self.cards["Naturel"].setChecked(True)

        sl.addSpacing(8)
        ih = QHBoxLayout()
        ih.addWidget(section("Intensité"))
        ih.addStretch(1)
        self.int_lbl = QLabel("100 %")
        self.int_lbl.setObjectName("Muted")
        ih.addWidget(self.int_lbl)
        sl.addLayout(ih)
        self.int_slider = QSlider(Qt.Horizontal)
        self.int_slider.setRange(0, 150)
        self.int_slider.setValue(100)
        self.int_slider.valueChanged.connect(self._intensity_changed)
        sl.addWidget(self.int_slider)

        sl = QVBoxLayout(col_b)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(10)
        sl.addWidget(section("Écouter"))
        self.play_big = QPushButton("▶   Lecture")
        self.play_big.setObjectName("Play")
        self.play_big.setMinimumHeight(48)
        self.play_big.setCursor(Qt.PointingHandCursor)
        self.play_big.setToolTip("Lecture / pause (touche Espace)")
        self.play_big.clicked.connect(self.toggle_play)
        sl.addWidget(self.play_big)

        sl.addSpacing(8)
        sl.addWidget(section("Comparer"))
        self.ab = ABSwitch()
        self.ab.toggled.connect(self._ab_changed)
        sl.addWidget(self.ab, 0, Qt.AlignHCenter)
        hint = QLabel("Touche Tab pour basculer.\nA et B sont joués au même volume.")
        hint.setObjectName("Muted")
        hint.setAlignment(Qt.AlignHCenter)
        sl.addWidget(hint)

        sl.addStretch(1)
        self.export_btn = QPushButton("⬇  Exporter le morceau")
        self.export_btn.setObjectName("Primary")
        self.export_btn.setMinimumHeight(44)
        self.export_btn.clicked.connect(self.open_export)
        sl.addWidget(self.export_btn)
        self.adv_btn = QPushButton("⚙  Réglages avancés  ▾")
        self.adv_btn.setObjectName("Link")
        self.adv_btn.clicked.connect(self._toggle_advanced)
        sl.addWidget(self.adv_btn, 0, Qt.AlignHCenter)
        body.addWidget(side)
        root.addLayout(body, 1)

        # ---- Spectre ----
        self.spectrum = Spectrum()
        root.addWidget(card(self.spectrum, (12, 10, 12, 10)))

        # ---- Lecture ----
        tr = QHBoxLayout()
        tr.setSpacing(14)
        self.play_btn = PlayButton()
        self.play_btn.clicked.connect(self.toggle_play)
        self.wave = WaveformBar()
        self.wave.seek.connect(self._seek_frac)
        tr.addWidget(self.play_btn)
        tr.addWidget(self.wave, 1)
        root.addLayout(tr)

        # ---- Réglages avancés (repliés) ----
        self.adv = QScrollArea()
        self.adv.setWidgetResizable(True)
        self.adv.setMinimumHeight(290)
        self.adv.setMaximumHeight(330)
        self.adv_inner = QWidget()
        self.adv_layout = QVBoxLayout(self.adv_inner)
        self.adv.setWidget(self.adv_inner)
        self.adv_card = card(self.adv, (10, 10, 10, 10))
        self.adv_card.hide()
        root.addWidget(self.adv_card)
        self.stem_sliders = {}
        self.master_sliders = {}
        self.comp_chk = None

        for b in (self.open_btn, self.export_btn, self.adv_btn, self.play_btn, self.play_big, self.ab,
                  *self.cards.values()):
            b.setFocusPolicy(Qt.NoFocus)
        self.int_slider.setFocusPolicy(Qt.NoFocus)

        self.to_studio_btn.setFocusPolicy(Qt.NoFocus)
        self.settings_btn.setFocusPolicy(Qt.NoFocus)
        self.help_btn.setFocusPolicy(Qt.NoFocus)
        QShortcut(QKeySequence(Qt.Key_F1), self, activated=lambda: self.open_help(contextual=True),
                  context=Qt.WindowShortcut)

        # Raccourcis communs : ils agissent sur l'onglet affiché (WindowShortcut : pas dans les dialogues)
        for key, fn in ((Qt.Key_Space, self._key_play), (Qt.Key_Tab, self._key_ab),
                        (Qt.Key_Left, lambda: self._key_skip(-5)), (Qt.Key_Right, lambda: self._key_skip(5))):
            QShortcut(QKeySequence(key), self, activated=fn, context=Qt.WindowShortcut)

        self.gain_timer = QTimer(self, singleShot=True, interval=400, timeout=self._recompute_gain)
        # 30 images/s : fluide pour suivre la musique, et laisse de la marge au calcul audio
        self.tick = QTimer(self, interval=33, timeout=self._animate)
        self.tick.setTimerType(Qt.PreciseTimer)
        self.tick.start()
        self._frames = 0
        self._set_enabled(False)
        self._adapt()

        # ---- projet : raccourcis, sauvegarde automatique, restauration après fermeture anormale ----
        for seq, fn in ((QKeySequence.Save, self.save_project), (QKeySequence.Open, self.open_project)):
            QShortcut(QKeySequence(seq), self, activated=fn, context=Qt.WindowShortcut)
        self.confirm_close = True
        self._saved_marker = self._marker()
        self._autosaved_marker = self._saved_marker
        self._autosaving = False
        self.autosave_timer = QTimer(self, interval=120_000, timeout=self._autosave)
        self.autosave_timer.start()
        QTimer.singleShot(400, self._check_recovery)
        self.bridge.updates_ready.connect(self._on_updates)
        QTimer.singleShot(20_000, self.check_updates)

    # ================= mises à jour =================
    def check_updates(self, force=False):
        """Recherche discrète, en arrière-plan, seulement si Internet est disponible (au plus 1 fois par semaine)."""
        from app import mises_a_jour as MAJ
        if getattr(self, "_secondary", False) or not (force or MAJ.doit_verifier()):
            return

        def run():
            try:
                if not MAJ.en_ligne():
                    if force:
                        self.bridge.updates_ready.emit([{"hors_ligne": True}])
                    return              # pas de connexion : rien à faire, l'application marche telle quelle
                found = MAJ.rechercher()
                MAJ.note_verifiee(len(found))
                self.bridge.updates_ready.emit(found if (found or not force) else [{"a_jour": True}])
            except Exception:
                traceback.print_exc()
        threading.Thread(target=run, daemon=True).start()

    def _on_updates(self, found):
        if found and found[0].get("hors_ligne"):
            self.status_lbl.setText("Pas de connexion Internet : recherche de mises à jour impossible.")
            return
        if found and found[0].get("a_jour"):
            self.status_lbl.setText("✔ Tous les outils sont à jour.")
            return
        self.updates = found
        n = sum(1 for u in found if u["type"] == "auto")
        app = next((u for u in found if u["type"] == "app"), None)
        self.update_btn.setVisible(bool(found))
        self.update_btn.setText(f"⬆  Mises à jour ({len(found)})")
        if app:
            self.status_lbl.setText(f"✨ Nouvelle version {app['nouveau']} de l'Améliorateur MP3 disponible — "
                                    "bouton ⬆ Mises à jour en haut.")
        elif n:
            self.status_lbl.setText(f"{n} mise(s) à jour disponible(s) — rien n'est installé sans votre accord.")

    def open_updates(self):
        from app import mises_a_jour as MAJ
        if not self.updates:
            return
        app = next((u for u in self.updates if u["type"] == "app"), None)
        auto = [u for u in self.updates if u["type"] == "auto"]
        outils = [u for u in self.updates if u["type"] != "app"]
        lines = "".join(f"<li><b>{u['nom']}</b> : {u['actuel']} → {u['nouveau']}"
                        f"{'' if u['type'] == 'auto' else ' <i>(' + u['note'] + ')</i>'}</li>" for u in outils)
        text = ""
        if app:
            text += (f"<p><b>✨ Nouvelle version de l'Améliorateur MP3 : {app['actuel']} → {app['nouveau']}</b></p>"
                     "<p>« Télécharger la nouvelle version » ouvre la page de téléchargement. Lancez le nouvel "
                     "installateur : l'application est mise à jour en gardant vos réglages et vos projets.</p>")
        if outils:
            text += (("<p>Outils employés par l'application :</p>" if app else "") + "<ul>" + lines + "</ul>"
                     + ("<p>Mise à jour <b>sûre</b> : l'application se ferme, le son produit est mesuré avant et après ; "
                        "s'il change ou si un contrôle échoue, tout est remis comme avant. Puis l'application se "
                        "rouvre (1 à 3 min).</p>" if auto else
                        "<p>Ces éléments seront intégrés, après vérification, à la prochaine version de "
                        "l'installateur.</p>"))
        box = QMessageBox(self)
        box.setWindowTitle("Mises à jour disponibles")
        box.setTextFormat(Qt.RichText)
        box.setText(text)
        dl = box.addButton("📥 Télécharger la nouvelle version", QMessageBox.ActionRole) if app else None
        go = box.addButton("Mettre à jour les outils en sécurité" if app else "Mettre à jour en sécurité",
                           QMessageBox.AcceptRole) if auto else None
        box.addButton("Plus tard", QMessageBox.RejectRole)
        box.exec()
        if dl is not None and box.clickedButton() is dl:
            from PySide6.QtGui import QDesktopServices
            from PySide6.QtCore import QUrl
            QDesktopServices.openUrl(QUrl(app["url"]))
            return
        if go is not None and box.clickedButton() is go:
            if self.close():
                MAJ.lancer_assistant(auto)
                QApplication.instance().quit()

    # ================= onglets / raccourcis =================
    def in_studio(self) -> bool:
        return self.tabs.currentIndex() == 1

    def _key_play(self):
        i = self.tabs.currentIndex()
        (self.toggle_play, self.studio.toggle_play, self.composer.toggle_play)[i]()

    def _key_ab(self):
        i = self.tabs.currentIndex()
        if i == 0:
            self._toggle_ab()
        elif i == 1:
            self.studio.toggle_ab()

    def _key_skip(self, s):
        i = self.tabs.currentIndex()
        if i == 0:
            self._skip(s)
        elif i == 1:
            self.studio.skip(s)

    def _tab_changed(self, i):
        # une seule lecture à la fois : les autres onglets libèrent la carte son
        # (indispensable en mode bit-perfect, où Windows n'accorde la carte qu'à une seule sortie)
        if i != 0:
            self.player.release()
        if i != 1:
            self.studio.player.release()
        if i != 2:
            self.composer.player.release()
        if i == 1:
            self.studio.timeline.setFocus()

    def _composer_to_studio(self, parts, name):
        """Ajoute la composition au Studio : une piste par partie (batterie, basse, mélodie)."""
        labels = {"batterie": "Batterie", "basse": "Basse", "melodie": "Mélodie"}
        n = 0
        if self.studio.project.bpm <= 0:
            # le Studio prend le tempo de la composition : grille en mesures, aimant sur les temps
            self.studio.bpm_spin.setValue(int(round(self.composer.pattern.bpm)))
        for key, label in labels.items():
            audio = parts.get(key)
            if audio is not None and float(np.max(np.abs(audio))) > 1e-4:
                self.studio.add_audio(audio, f"{label} ({name})")
                n += 1
        self.tabs.setCurrentIndex(1)
        self.status_lbl.setText(f"{n} pistes ajoutées au Studio : ajoutez votre voix, coupez, remasterisez.")

    # ================= adaptation à l'écran =================
    @staticmethod
    def layout_for(w: int, h: int) -> str:
        """portrait (écran vertical ou fenêtre étroite), large (ultra-large) ou normal."""
        if h > w * 1.05 or w < 980:
            return "portrait"
        if w / max(h, 1) >= 2.0 and w >= 1700:
            return "large"
        return "normal"

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.apply_layout()

    def apply_layout(self, force=False):
        mode = self.layout_for(self.width(), self.height())
        compact = self.width() < 1320
        if mode != self.layout_mode or force:
            self.layout_mode = mode
            if mode == "portrait":
                # réglages sous la scène, sur deux colonnes ; la scène garde une hauteur confortable
                self.body.setDirection(QBoxLayout.TopToBottom)
                self.side.setMinimumWidth(0)
                self.side.setMaximumWidth(16777215)
                self.side_layout.setDirection(QBoxLayout.LeftToRight)
                self.stage.setMinimumHeight(320)
            else:
                self.body.setDirection(QBoxLayout.LeftToRight)
                self.side.setFixedWidth(380 if mode == "large" else 310)
                self.side_layout.setDirection(QBoxLayout.TopToBottom)
                self.stage.setMinimumHeight(260)
            self.studio.apply_layout(mode)
            self.composer.apply_layout(mode)
        self.studio.set_compact(compact or mode == "portrait")
        # le Composer a une barre plus chargée : il passe en mode compact plus tôt
        self.composer.set_compact(self.width() < 1750 or mode == "portrait")

    def fit_to_screen(self):
        """Taille de départ adaptée à l'écran (petit portable, écran large, écran vertical)."""
        scr = self.screen().availableGeometry()
        w = min(1500, int(scr.width() * 0.92))
        h = min(980, int(scr.height() * 0.9))
        if scr.height() > scr.width():          # écran en portrait : on occupe la hauteur
            h = int(scr.height() * 0.88)
        self.resize(max(w, self.minimumWidth()), max(h, self.minimumHeight()))
        self.move(scr.left() + (scr.width() - self.width()) // 2, scr.top() + (scr.height() - self.height()) // 2)
        self.apply_layout(force=True)

    def open_help(self, topic=None, contextual=False):
        """Ouvre l'aide (fenêtre non bloquante : on peut suivre les étapes en même temps)."""
        from app.help import TAB_TOPIC, HelpDialog
        if self.help_dlg is None:
            self.help_dlg = HelpDialog(self)
        if contextual and topic is None:
            topic = TAB_TOPIC.get(self.tabs.currentIndex())
        if topic:
            self.help_dlg.show_topic(topic)
        self.help_dlg.show()
        self.help_dlg.raise_()
        self.help_dlg.activateWindow()

    def show_welcome(self, force=False):
        """Accueil au premier lancement (non bloquant)."""
        from app import hardware as H
        if not force and H.settings().value("accueil/vu", False, type=bool):
            return
        from app.welcome import WelcomeDialog
        self.welcome = WelcomeDialog(self)
        self.welcome.chosen.connect(self._welcome_choice)
        self.welcome.show()

    def _welcome_choice(self, tab):
        self.tabs.setCurrentIndex(tab)
        if tab == 0:
            QTimer.singleShot(150, self.choose_file)

    # ================= projets =================
    def _marker(self):
        """Empreinte de l'état du travail : différente dès qu'une modification a eu lieu."""
        import json
        return (self.studio.project.version, self.composer.edits,
                json.dumps(self.studio.master_params, sort_keys=True, default=str))

    def is_dirty(self) -> bool:
        return self._marker() != self._saved_marker

    def _update_title(self):
        name = Path(self.project_path).stem if self.project_path else "Nouveau projet"
        self.setWindowTitle(f"Améliorateur MP3 — {name}{' •' if self.is_dirty() else ''}")

    def save_project(self, ask=False):
        from app import project_io as PIO
        path = self.project_path
        if ask or not path:
            default = str(Path(path) if path else Path.home() / "Music" / ("Mon projet" + PIO.EXT))
            path, _ = QFileDialog.getSaveFileName(self, "Enregistrer le projet", default,
                                                  f"Projet Améliorateur MP3 (*{PIO.EXT})")
            if not path:
                return False
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            out = PIO.save(path, self.studio.project, self.studio.master_params, self.composer.pattern)
        except Exception as exc:
            QMessageBox.critical(self, "Erreur", f"Enregistrement impossible :\n{exc}")
            return False
        finally:
            QApplication.restoreOverrideCursor()
        self.project_path = str(out)
        self._saved_marker = self._autosaved_marker = self._marker()
        self._update_title()
        self.status_lbl.setText(f"💾 Projet enregistré : {out.name}")
        return True

    def _maybe_save(self) -> bool:
        """Avant de remplacer ou fermer le travail : propose d'enregistrer. False = annuler."""
        if not self.is_dirty() or (self.studio.project.is_empty() and self.composer.edits == 0):
            return True
        r = QMessageBox.question(self, "Modifications non enregistrées",
                                 "Voulez-vous enregistrer le projet avant de continuer ?",
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Save)
        if r == QMessageBox.Save:
            return self.save_project()
        return r == QMessageBox.Discard

    def new_project(self):
        if not self._maybe_save():
            return
        from app.studio import compose as CP
        from app.studio.model import Project
        self.studio.set_project(Project())
        p = CP.Pattern(bars=2)
        CP.apply_style(p, "Drum & bass (174)")
        self.composer.set_pattern(p)
        self.project_path = None
        self._saved_marker = self._marker()
        self._update_title()

    def open_project(self, path=None):
        from app import project_io as PIO
        if not self._maybe_save():
            return
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Ouvrir un projet", str(Path.home() / "Music"),
                                                  f"Projet Améliorateur MP3 (*{PIO.EXT})")
            if not path:
                return
        self._load_project_file(path)
        self.project_path = str(path)
        self._saved_marker = self._marker()
        self._update_title()
        self.tabs.setCurrentIndex(1)

    def _load_project_file(self, path):
        from app import project_io as PIO
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            pr, master, pattern = PIO.load(path)
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "Erreur", f"Ce projet ne peut pas être ouvert :\n{exc}")
            return False
        self.studio.set_project(pr, master)
        if pattern is not None:
            self.composer.set_pattern(pattern)
        QApplication.restoreOverrideCursor()
        self.status_lbl.setText(f"📂 Projet ouvert : {Path(path).stem}")
        return True

    def _autosave(self):
        """Sauvegarde de secours en arrière-plan (ne remplace pas le fichier de l'utilisateur)."""
        from app import project_io as PIO
        from app.studio.model import Project
        m = self._marker()
        if getattr(self, "_secondary", False):
            return            # seconde fenêtre : ne pas écraser la sauvegarde de secours de la première
        if self._autosaving or m == self._autosaved_marker or \
                (self.studio.project.is_empty() and self.composer.edits == 0):
            return
        snap = Project()
        snap.sources = dict(self.studio.project.sources)
        snap.tracks = copy.deepcopy(self.studio.project.tracks)
        master = copy.deepcopy(self.studio.master_params)
        pattern = self.composer.pattern.copy()
        self._autosaving = True

        def work():
            try:
                PIO.save(PIO.autosave_path(), snap, master, pattern)
                self._autosaved_marker = m
            except Exception:
                traceback.print_exc()
            finally:
                self._autosaving = False
        threading.Thread(target=work, daemon=True).start()

    def _check_recovery(self):
        """Au démarrage : si la dernière session s'est mal terminée, proposer de restaurer."""
        from app import project_io as PIO
        lock, auto = PIO.session_lock(), PIO.autosave_path()
        owner = PIO.lock_owner() if lock.exists() else 0
        if owner and owner != os.getpid() and PIO.process_alive(owner):
            # une autre fenêtre de l'application tourne : ce n'est pas un plantage, on ne touche à rien
            self._secondary = True
            return
        crashed = lock.exists() and auto.exists()
        try:
            lock.write_text(str(os.getpid()), encoding="utf-8")
        except OSError:
            pass
        if not crashed:
            return
        import datetime as _dt
        when = _dt.datetime.fromtimestamp(auto.stat().st_mtime).strftime("%d/%m à %H:%M")
        r = QMessageBox.question(self, "Restaurer votre travail ?",
                                 "L'application ne s'est pas fermée normalement la dernière fois.\n"
                                 f"Une sauvegarde automatique du {when} existe. Voulez-vous la restaurer ?")
        if r == QMessageBox.Yes and self._load_project_file(auto):
            self.tabs.setCurrentIndex(1)
            self._saved_marker = ()          # restauré mais pas encore enregistré par l'utilisateur
            self._update_title()

    def open_settings(self):
        from app.settings_dialog import SettingsDialog
        dlg = SettingsDialog(self)
        if dlg.exec():
            self._adapt()
            self.status_lbl.setText("Paramètres enregistrés.")
            if getattr(dlg, "theme_changed", False):
                r = QMessageBox.question(self, "Nouveau thème",
                                         "Le thème sera appliqué au redémarrage de l'application.\n"
                                         "Redémarrer maintenant ? (votre travail vous sera proposé à l'enregistrement)")
                if r == QMessageBox.Yes:
                    self.restart_app()

    def restart_app(self) -> bool:
        """Relance l'application (thème, pilote audio…) : ferme proprement puis rouvre."""
        from PySide6.QtCore import QProcess
        if not self.close():                  # l'utilisateur a annulé (travail non enregistré)
            return False
        root = str(Path(__file__).resolve().parent.parent)
        exe = sys.executable
        pyw = Path(exe).with_name("pythonw.exe")
        QProcess.startDetached(str(pyw if pyw.exists() else exe), ["-m", "app.main"], root)
        QApplication.instance().quit()
        return True

    def _adapt(self):
        """Adapte la qualité des animations au PC (ou au choix fait dans les Paramètres)."""
        from app import hardware as H
        s = H.anim_setting()
        q = self.stage.quality
        if s != "auto":
            q = int(s)
        else:
            ms = self.stage.paint_ms
            if ms > 40:
                q = 0
            elif ms > 22 and q > 1:
                q = 1
            elif ms < 8 and q < 2:
                q += 1
        self.stage.quality = q
        interval = {2: 33, 1: 40, 0: 100}[q]
        if self.tick.interval() != interval:
            self.tick.setInterval(interval)

    def batch_process(self, paths=None, folder_fmt=None):
        """Traitement par lot : mêmes réglages (ambiance + intensité, ou réglages personnalisés)."""
        if self.worker and self.worker.isRunning():
            return
        if paths is None:
            paths, _ = QFileDialog.getOpenFileNames(self, "Choisir les morceaux à améliorer",
                                                    str(Path.home() / "Music"),
                                                    "Audio (*.mp3 *.m4a *.aac *.ogg *.wav *.flac *.opus *.wma);;"
                                                    "Tous (*.*)")
            if not paths:
                return
        if folder_fmt is None:
            from app.export_dialog import ExportDialog
            from app.hifi import LOUDNESS_TARGETS
            dlg = ExportDialog(self, "", 240.0 * len(paths), list(LOUDNESS_TARGETS),
                               directory=str(Path(paths[0]).parent), folder_mode=True)
            dlg.setWindowTitle(f"Améliorer {len(paths)} fichier(s)")
            if not (dlg.exec() and dlg.result_values):
                return
            fmt, folder, loud = dlg.result_values
            folder_fmt = (folder, fmt, list(LOUDNESS_TARGETS.values())[loud], dlg.sample_rate)
        folder, fmt, target, rate = folder_fmt
        from app.exporter import batch
        template = copy.deepcopy(self.params) if (self.params and self.custom) else None
        self.player.pause()
        self._set_enabled(False)
        self.open_btn.setEnabled(False)
        self.batch_btn.setEnabled(False)
        self.worker = Worker(batch, list(paths), folder, template, self.preset_name, self.intensity, fmt, rate,
                             target)
        self.worker.status.connect(self.status_lbl.setText)
        self.worker.done.connect(self._batch_done)
        self.worker.failed.connect(self._failed)
        self.worker.start()

    def _batch_done(self, result):
        done, failed = result
        self.batch_btn.setEnabled(True)
        self.open_btn.setEnabled(True)
        if self.params:
            self._set_enabled(True)
        msg = f"✔ {len(done)} morceau(x) amélioré(s)"
        if failed:
            msg += f", {len(failed)} en erreur"
            QMessageBox.warning(self, "Traitement par lot",
                                "Ces fichiers n'ont pas pu être traités :\n\n" +
                                "\n".join(f"• {Path(p).name} : {e}" for p, e in failed))
        if done:
            msg += f" dans {Path(done[0]).parent}"
        self.status_lbl.setText(msg)
        self.last_batch = result

    def send_to_studio(self):
        """Rend le morceau amélioré et l'ajoute comme piste dans le Studio."""
        if not self.params:
            return
        from app.engine import render

        params = copy.deepcopy(self.params)
        stems = self.stems

        def work(status):
            status("Préparation du morceau pour le Studio…")
            return render(stems, params)

        self.to_studio_btn.setEnabled(False)
        self.worker = Worker(work)
        self.worker.status.connect(self._on_status)
        self.worker.done.connect(self._sent_to_studio)
        self.worker.failed.connect(self._failed)
        self.worker.start()

    def _sent_to_studio(self, audio):
        self.to_studio_btn.setEnabled(True)
        self.studio.add_audio(audio, self.path.stem + " (amélioré)")
        self.tabs.setCurrentIndex(1)
        self.status_lbl.setText("Morceau ajouté au Studio : coupez, ajoutez des sons ou votre voix.")

    # ================= animation =================
    def _animate(self):
        self._frames += 1
        if self._frames % 60 == 0:
            self._adapt()
        if self._frames % 6 == 0:
            busy = bool((self.worker is not None and self.worker.isRunning()) or
                        (self.studio.job is not None and self.studio.job.isRunning()) or self._autosaving)
            if busy != self.busy_bar.isVisible():
                self.busy_bar.setVisible(busy)
                self.setCursor(Qt.BusyCursor if busy else Qt.ArrowCursor)
        if self._frames % 15 == 0:
            self._update_title()
            from app.player import watchdog
            active = (self.player, self.studio.player, self.composer.player)[self.tabs.currentIndex()]
            if watchdog(active):
                self.status_lbl.setText("🔊 Sortie audio rétablie automatiquement.")
        if self.in_studio():
            self.studio.animate()
            return
        if self.tabs.currentIndex() == 2:
            self.composer.animate()
            return
        p = self.player
        if p.error:
            err, p.error = p.error, None
            self.status_lbl.setText(f"Erreur de lecture : {err}")
        frame = p.visual_frame() if self.params else None
        self.stage.update_frame(frame)
        self.spectrum.update_frame(frame)
        self.play_btn.set_state(p.playing, self.stage.energy if p.playing else 0.0)
        label = "⏸   Pause" if p.playing else "▶   Lecture"
        if self.play_big.text() != label:
            self.play_big.setText(label)
        if p.length:
            self.wave.set_position(p.audible_pos() / p.length)

    # ================= état =================
    def _set_enabled(self, on: bool):
        for w in (self.play_btn, self.play_big, self.ab, self.int_slider, self.export_btn, self.adv_btn,
                  self.to_studio_btn, *self.cards.values()):
            w.setEnabled(on)

    def _toggle_advanced(self):
        vis = not self.adv_card.isVisible()
        extra = 320
        if vis:
            # Agrandit la fenêtre pour faire de la place, dans la limite de l'écran
            avail = self.screen().availableGeometry()
            if not self.isMaximized():
                new_h = min(self.height() + extra, avail.height() - 40)
                self.resize(self.width(), new_h)
                if self.geometry().bottom() > avail.bottom():
                    self.move(self.x(), max(avail.top(), avail.bottom() - new_h - 30))
        self.adv_card.setVisible(vis)
        if not vis and not self.isMaximized():
            self.resize(self.width(), max(self.minimumSizeHint().height(), self.height() - extra))
        self.adv_btn.setText("⚙  Réglages avancés  " + ("▴" if vis else "▾"))

    def _build_advanced(self):
        while self.adv_layout.count():
            item = self.adv_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        holder = QWidget()
        grid = QGridLayout(holder)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        self.stem_sliders = {}
        for col, (_k, t, *_r) in enumerate(STEM_CONTROLS):
            grid.addWidget(section(t), 0, 1 + col * 2, 1, 2)
        for row, name in enumerate(self.stems, start=1):
            lbl = QLabel(f"<span style='color:{STEM_COLORS.get(name, '#fff')}; font-size:14pt'>●</span>&nbsp; "
                         f"<b>{STEM_LABELS.get(name, name)}</b>")
            grid.addWidget(lbl, row, 0)
            for col, (key, _t, lo, hi, div, f) in enumerate(STEM_CONTROLS):
                s, v = self._make_slider(lo, hi, div, f, lambda val, n=name, k=key: self._set_stem(n, k, val, False))
                grid.addWidget(s, row, 1 + col * 2)
                grid.addWidget(v, row, 2 + col * 2)
                self.stem_sliders[(name, key)] = (s, div)
        row = len(self.stems) + 1
        grid.addWidget(QLabel("<b>Mix final</b>"), row, 0)
        self.master_sliders = {}
        for col, (key, t, lo, hi, div, f) in enumerate(MASTER_CONTROLS):
            box = QVBoxLayout()
            box.addWidget(section(t))
            s, v = self._make_slider(lo, hi, div, f, lambda val, k=key: self._set_master(k, val))
            h = QHBoxLayout()
            h.addWidget(s)
            h.addWidget(v)
            box.addLayout(h)
            grid.addLayout(box, row, 1 + col * 2, 1, 2)
            self.master_sliders[key] = (s, div)
        self.comp_chk = QCheckBox("Compression douce")
        self.comp_chk.toggled.connect(lambda on: self._set_master("compression", on))
        grid.addWidget(self.comp_chk, row, 7, 1, 2)
        self.adv_layout.addWidget(holder)

    def _make_slider(self, lo, hi, div, f, on_change):
        s = QSlider(Qt.Horizontal)
        s.setRange(lo, hi)
        s.setMinimumWidth(100)
        s.setFocusPolicy(Qt.NoFocus)
        v = QLabel(f(0))
        v.setObjectName("Muted")
        v.setMinimumWidth(58)

        def changed(x):
            val = x / div
            v.setText(f(val))
            on_change(val)
        s.valueChanged.connect(changed)
        return s, v

    def _sync_controls(self):
        self._applying = True
        for (name, key), (s, div) in self.stem_sliders.items():
            s.setValue(round(self.params["stems"][name][key] * div))
        for key, (s, div) in self.master_sliders.items():
            s.setValue(round(self.params["master"][key] * div))
        if self.comp_chk:
            self.comp_chk.setChecked(bool(self.params["master"]["compression"]))
        self._applying = False
        self.stage.update()

    # ================= paramètres =================
    def _mark_custom(self):
        if self.custom:
            return
        self.custom = True
        self.card_group.setExclusive(False)
        for c in self.cards.values():
            c.setChecked(False)
        self.card_group.setExclusive(True)
        self.int_lbl.setText("personnalisé")

    def _set_stem(self, name, key, val, from_stage=True):
        if not self.params or self._applying:
            return
        self.params["stems"][name][key] = val
        if from_stage and (name, key) in self.stem_sliders:
            s, div = self.stem_sliders[(name, key)]
            self._applying = True
            s.setValue(round(val * div))
            self._applying = False
        self._mark_custom()
        self.stage.update()
        self.gain_timer.start()

    def _set_master(self, key, val):
        if not self.params or self._applying:
            return
        self.params["master"][key] = val
        self._mark_custom()
        self.gain_timer.start()

    def _apply_current(self):
        if not self.params:
            return
        blend_preset(self.params, self.preset_name, self.intensity)
        self.custom = False
        self.cards[self.preset_name].setChecked(True)
        self.int_lbl.setText(f"{self.intensity * 100:.0f} %")
        self._sync_controls()
        self.gain_timer.start()

    def _choose_preset(self, key):
        self.preset_name = key
        self._apply_current()

    def _intensity_changed(self, v):
        self.intensity = v / 100
        self.int_lbl.setText(f"{v} %")
        self._apply_current()

    def _recompute_gain(self):
        if not self.params:
            return
        self._gain_job += 1
        job = self._gain_job
        from app.exporter import compute_match_gain

        def run():
            try:
                g, a = compute_match_gain(self.original, self.stems, copy.deepcopy(self.params))
                self.bridge.gain_ready.emit(job, g, a)
            except Exception:
                traceback.print_exc()
        threading.Thread(target=run, daemon=True).start()

    def _on_gain(self, job, gain, a_gain):
        if job == self._gain_job and self.params:
            self.params["match_gain"] = gain
            self.params["a_gain"] = a_gain

    # ================= fichier =================
    def choose_file(self):
        if self.worker and self.worker.isRunning():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Ouvrir un morceau", str(Path.home() / "Music"),
                                              "Audio (*.mp3 *.m4a *.aac *.ogg *.wav *.flac);;Tous (*.*)")
        if path:
            self.load_file(path)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        urls = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if urls:
            self.load_file(urls[0])

    def load_file(self, path):
        if self.worker and self.worker.isRunning():
            return
        self.player.stop()
        self._set_enabled(False)
        self.open_btn.setEnabled(False)
        self.restore_chk.setEnabled(False)
        # Le morceau courant n'est remplacé qu'en cas de succès
        self._pending = Path(path)
        self.file_lbl.setText(self._pending.stem)
        from app.separation import separate
        self.worker = Worker(separate, str(self._pending))
        self.worker.status.connect(self._on_status)
        self.worker.done.connect(self._loaded)
        self.worker.failed.connect(self._failed)
        self._on_status("Préparation…")
        self.worker.start()

    def _restore_toggled(self, on):
        from app.hardware import set_
        set_("restauration_ia", bool(on))
        if not self.path or (self.worker and self.worker.isRunning()):
            return
        from app.separation import is_lossy
        if not is_lossy(self.path):
            self.status_lbl.setText("Fichier sans perte : la restauration IA n'est pas nécessaire.")
            return
        self.load_file(str(self.path))          # recalcule (ou relit le cache) avec / sans restauration

    def _on_status(self, msg):
        self.status_lbl.setText(msg)
        if not self.params or (self.worker and self.worker.fn.__name__ == "separate"):
            self.stage.set_loading(msg)

    def _loaded(self, result):
        from app.exporter import lufs
        self.original, self.stems = result
        self.path = self._pending
        self.params = make_params(list(self.stems), "Neutre", ref_lufs=lufs(self.original))
        self._build_advanced()
        self.stage.set_stems(list(self.stems), STEM_LABELS, self.params)
        self.wave.set_audio(self.original)
        self.player.load(self.original, self.stems, self.params)
        self._apply_current()
        self._recompute_gain()
        msg = f"{len(self.stems)} instruments détectés"
        if self.restore_chk.isChecked():
            from app.separation import is_lossy
            if is_lossy(self.path):
                msg += " · restauration IA appliquée (B) — comparez avec A"
        self.status_lbl.setText(msg)
        self._set_enabled(True)
        self.open_btn.setEnabled(True)
        self.restore_chk.setEnabled(True)

    def _failed(self, msg):
        self.status_lbl.setText("Erreur")
        self.open_btn.setEnabled(True)
        self.restore_chk.setEnabled(True)
        self.file_lbl.setText(self.path.stem if self.path else "Aucun morceau chargé")
        if self.params:
            self._set_enabled(True)
            self.stage.mode = "ready"
        else:
            self.stage.set_empty()
        QMessageBox.critical(self, "Erreur", msg)

    # ================= lecture =================
    def toggle_play(self):
        if not self.params:
            return
        if self.player.playing:
            self.player.pause()
        else:
            self.player.play()

    def _toggle_ab(self):
        if self.params:
            self.ab.setChecked(not self.ab.isChecked())

    def _ab_changed(self, b_on):
        self.player.mode_b = b_on
        self.stage.mode_b = b_on

    def _seek_frac(self, frac):
        if self.player.length:
            self.player.seek(frac * self.player.length)

    def _skip(self, seconds):
        if self.player.length:
            self.player.seek(self.player.audible_pos() + seconds * SR)

    # ================= export =================
    def open_export(self):
        if not self.params:
            return
        from app.export_dialog import ExportDialog
        from app.hifi import LOUDNESS_TARGETS
        dlg = ExportDialog(self, self.path.stem + " (amélioré)", self.player.length / SR,
                           list(LOUDNESS_TARGETS), directory=str(self.path.parent))
        if dlg.exec() and dlg.result_values:
            fmt, out, loud = dlg.result_values
            self._start_export(fmt, out, list(LOUDNESS_TARGETS.values())[loud], dlg.sample_rate)

    def do_export(self, ext):
        """Export direct (MP3 ou FLAC) avec choix du fichier — utilisé par les tests."""
        if not self.params:
            return
        default = self.path.with_name(self.path.stem + " (amélioré)" + ext)
        out, _ = QFileDialog.getSaveFileName(self, "Exporter", str(default), f"(*{ext})")
        if out:
            self._start_export("flac" if ext == ".flac" else "mp3_320", out, None)

    def _start_export(self, fmt, out, target, rate=None):
        from app.exporter import export
        self._last_export = (fmt, target)
        self.export_btn.setEnabled(False)
        self.open_btn.setEnabled(False)
        self.worker = Worker(export, str(self.path), out, self.original, self.stems,
                             copy.deepcopy(self.params), target, fmt, rate)
        self.worker.status.connect(self._on_status)
        self.worker.done.connect(self._exported)
        self.worker.failed.connect(self._failed)
        self.worker.start()

    def _exported(self, out):
        self.export_btn.setEnabled(True)
        self.open_btn.setEnabled(True)
        self.status_lbl.setText(f"✔ Exporté : {Path(out).name}")
        fmt, target = getattr(self, "_last_export", ("mp3_320", None))
        try:
            from app.quality_report import show_report
            ok, _ = show_report(self, out, fmt, target)
            self.status_lbl.setText(f"✔ Exporté : {Path(out).name} · " + ("conforme aux normes" if ok else
                                                                           "voir le rapport qualité"))
        except Exception:
            traceback.print_exc()

    def closeEvent(self, e):
        if self.confirm_close and not self._maybe_save():
            e.ignore()
            return
        try:
            from app import project_io as PIO
            if not getattr(self, "_secondary", False) and PIO.lock_owner() in (0, os.getpid()):
                PIO.session_lock().unlink(missing_ok=True)  # fermeture normale : pas de restauration
        except OSError:
            pass
        self.autosave_timer.stop()
        self.tick.stop()
        self.gain_timer.stop()
        self.player.close()
        self.studio.close()
        self.composer.close()
        # attendre la fin des tâches de fond : détruire un fil d'exécution actif fait planter Python
        if self.worker is not None and self.worker.isRunning():
            self.worker.wait(15000)
        super().closeEvent(e)


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    w = MainWindow()
    w.fit_to_screen()
    w.show()
    if len(sys.argv) > 1:
        arg = sys.argv[1]
        if arg.lower().endswith(".amp"):
            w.open_project(arg)
        else:
            w.load_file(arg)
    else:
        QTimer.singleShot(700, w.show_welcome)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
