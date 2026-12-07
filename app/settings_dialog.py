"""⚙ Paramètres : calcul IA (GPU / processeur), animations, sortie audio, matériel détecté."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFormLayout, QFrame, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout,
)

from . import hardware as H


class ThemeCard(QPushButton):
    """Miniature d'un thème : fond, panneau, bouton dégradé, texte et bulles dans ses vraies couleurs."""

    def __init__(self, name):
        super().__init__()
        from .theme import THEMES
        self.name = name
        self.pal = THEMES[name]
        self.setCheckable(True)
        self.setFixedSize(168, 104)
        self.setCursor(Qt.PointingHandCursor)
        from .theme import THEME_DESC
        self.setToolTip(THEME_DESC.get(name, ""))

    def paintEvent(self, _):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen
        bg, panel, panel2, border, text, muted, acc, acc2 = self.pal[:8]
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        p.setPen(QPen(QColor(acc2 if self.isChecked() else border), 3 if self.isChecked() else 1))
        p.setBrush(QColor(bg))
        p.drawRoundedRect(r, 12, 12)
        card = QRectF(r.left() + 10, r.top() + 10, r.width() - 20, 46)
        p.setPen(QPen(QColor(border), 1))
        p.setBrush(QColor(panel))
        p.drawRoundedRect(card, 8, 8)
        g = QLinearGradient(card.left(), 0, card.right(), 0)
        g.setColorAt(0, QColor(acc))
        g.setColorAt(1, QColor(acc2))
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawRoundedRect(QRectF(card.left() + 8, card.bottom() - 16, card.width() * 0.55, 9), 4, 4)
        for k, col in enumerate(("#f472b6", "#fb923c", "#4ade80")):
            p.setBrush(QColor(col))
            p.drawEllipse(QRectF(card.right() - 16 - k * 14, card.top() + 8, 10, 10))
        f = QFont("Segoe UI Variable Text")
        f.setPointSizeF(8)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(text))
        p.drawText(QRectF(card.left() + 8, card.top() + 4, 60, 18), Qt.AlignVCenter, "Aa  ♪")
        p.setPen(QColor(text))
        f.setPointSizeF(8.5)
        p.setFont(f)
        p.drawText(QRectF(r.left(), r.bottom() - 36, r.width(), 18), Qt.AlignCenter, self.name)
        f.setBold(False)
        f.setPointSizeF(7)
        p.setFont(f)
        p.setPen(QColor(muted))
        p.drawText(QRectF(r.left(), r.bottom() - 20, r.width(), 16), Qt.AlignCenter,
                   "✔ actif" if self.isChecked() else "choisir")
        p.end()


class SettingsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Paramètres")
        self.setMinimumWidth(560)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 18)
        t = QLabel("⚙  Paramètres")
        t.setObjectName("Title")
        root.addWidget(t)

        hw = H.info()
        box = QFrame()
        box.setObjectName("Card")
        bl = QVBoxLayout(box)
        gpu = (f"{hw['gpu']}" + (f" ({hw['vram_go']:.0f} Go)" if hw["vram_go"] else "")) if hw["gpu"] else \
            "aucune carte graphique utilisable (le processeur fait les calculs)"
        pf = H.profile()
        from .player import BLOCK, OUTPUT_INFO
        audio = (f"{OUTPUT_INFO['api']} {OUTPUT_INFO['mode']} · {OUTPUT_INFO['latence_ms']:.0f} ms · "
                 f"{OUTPUT_INFO['peripherique']}") if OUTPUT_INFO["api"] else "pas encore ouverte"
        bl.addWidget(QLabel(f"<b>Ce PC — profil « {pf['niveau']} »</b><br>"
                            f"Processeur : {pf['coeurs']} cœurs physiques ({pf['threads']} fils) · "
                            f"Mémoire : {hw.get('ram_go', 0):.0f} Go<br>"
                            f"Carte graphique pour l'IA : {gpu}<br>"
                            f"Séparation : <b>{H.device_label('separation')}</b> · restauration : "
                            f"<b>{H.device_label('restauration')}</b> · calculs parallèles : {pf['workers']}<br>"
                            f"Sortie audio : {audio} · blocs de {BLOCK} échantillons"))
        root.addWidget(box)

        form = QFormLayout()
        form.setVerticalSpacing(12)
        from . import ia
        self.calc = QComboBox()
        self.calc.addItem("Automatique (recommandé : la plus rapide parmi les cartes validées)", "auto")
        for b in ia.backends():
            if b["cle"] != "cpu":
                self.calc.addItem(f"Carte graphique : {ia.label(b)}", b["cle"])
        self.calc.addItem(f"Processeur ({pf['coeurs']} cœurs)", "cpu")
        cur = H.get("calcul", "auto")
        self.calc.setCurrentIndex(max(0, self.calc.findData("cuda" if cur == "gpu" else cur)))
        form.addRow("Calcul de l'IA", self.calc)
        # État de chaque carte : validée (même son que le processeur, et plus rapide) ou non, par tâche
        self.engines = QLabel()
        self.engines.setWordWrap(True)
        self.engines.setObjectName("Muted")
        self._show_engines()
        test_btn = QPushButton("🧪  Tester les cartes graphiques")
        test_btn.setToolTip("Vérifie sur ce PC que chaque carte produit le même son que le processeur, et plus vite.\n"
                            "Une carte n'est utilisée que si elle réussit ce test (1 à 3 min par carte).")
        test_btn.clicked.connect(self._test_engines)
        test_btn.setVisible(any(b["cle"] != "cpu" for b in ia.backends()))
        self.test_btn = test_btn
        form.addRow("", self.engines)
        form.addRow("", test_btn)

        self.sep = QComboBox()
        self.sep.addItem("Automatique (maximale sur carte graphique)", "auto")
        self.sep.addItem("Maximale — moins d'artefacts, 2× plus lent", "max")
        self.sep.addItem("Standard — plus rapide", "standard")
        self.sep.setCurrentIndex(max(0, self.sep.findData(H.settings().value("separation", "auto"))))
        form.addRow("Qualité de la séparation", self.sep)

        self.anim = QComboBox()
        for k, v in H.ANIM_CHOICES.items():
            self.anim.addItem(v, k)
        self.anim.setCurrentIndex(max(0, self.anim.findData(H.anim_setting())))
        form.addRow("Animations", self.anim)

        self.out = QComboBox()
        self.out.addItem("Sortie par défaut de Windows", None)
        try:
            import sounddevice as sd
            seen = set()
            hostapis = sd.query_hostapis()
            # périphériques WASAPI (meilleure qualité) ; MME seulement s'il n'y a pas de WASAPI
            has_wasapi = any("WASAPI" in h["name"] for h in hostapis)
            for i, d in enumerate(sd.query_devices()):
                api = hostapis[d["hostapi"]]["name"]
                wanted = "WASAPI" in api if has_wasapi else api == "MME"
                if d["max_output_channels"] >= 2 and wanted and d["name"] not in seen:
                    seen.add(d["name"])
                    self.out.addItem(f"{d['name']}  ({int(d['default_samplerate'] / 1000)} kHz)", i)
        except Exception:
            pass
        cur = H.output_device()
        if cur is not None:
            self.out.setCurrentIndex(max(0, self.out.findData(cur)))
        form.addRow("Sortie audio", self.out)
        self.mode = QComboBox()
        for k, v in H.AUDIO_MODES.items():
            self.mode.addItem(v, k)
        self.mode.setCurrentIndex(max(0, self.mode.findData(H.audio_mode())))
        self.mode.setToolTip("Bit-perfect : le son arrive à la carte son sans aucune modification par Windows "
                             "(mais les autres applications ne peuvent plus jouer de son pendant la lecture).")
        form.addRow("Pilote audio", self.mode)
        # ---- thèmes visuels ----
        from PySide6.QtWidgets import QButtonGroup, QGridLayout, QWidget
        from .theme import THEME, THEMES
        tw = QWidget()
        tg = QGridLayout(tw)
        tg.setContentsMargins(0, 0, 0, 0)
        tg.setSpacing(8)
        self.theme_group = QButtonGroup(self)
        self.theme_cards = {}
        for i, name in enumerate(THEMES):
            c = ThemeCard(name)
            c.setChecked(name == THEME)
            self.theme_group.addButton(c)
            self.theme_cards[name] = c
            tg.addWidget(c, i // 3, i % 3)
        form.addRow("Thème", tw)

        from PySide6.QtWidgets import QCheckBox
        self.report = QCheckBox("Afficher le rapport qualité (normes Hi-Fi) après chaque export")
        self.report.setChecked(H.settings().value("rapport_qualite", True, type=bool))
        form.addRow("", self.report)

        from app import VERSION
        self.maj = QCheckBox("Rechercher les mises à jour de l'application et de ses outils au démarrage "
                             "(si Internet est disponible)")
        self.maj.setToolTip("Une fois par semaine au plus. Rien n'est installé sans votre accord ; une mise à jour qui\n"
                            "changerait le son est automatiquement annulée.")
        self.maj.setChecked(H.get("maj/auto", True))
        maj_now = QPushButton("⬆  Rechercher maintenant")
        maj_now.clicked.connect(self._check_now)
        form.addRow("Mises à jour", self.maj)
        form.addRow(f"Version {VERSION}", maj_now)
        root.addLayout(form)

        note = QLabel("Les changements de calcul s'appliquent au prochain morceau ouvert ; "
                      "la sortie audio au prochain redémarrage de l'application.")
        note.setObjectName("Muted")
        note.setWordWrap(True)
        root.addWidget(note)

        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel = QPushButton("Annuler")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("Enregistrer")
        ok.setObjectName("Primary")
        ok.clicked.connect(self._save)
        btns.addWidget(cancel)
        btns.addWidget(ok)
        root.addLayout(btns)

    def _show_engines(self):
        from . import ia
        rows = []
        for b in ia.backends():
            if b["cle"] == "cpu":
                continue
            parts = []
            for t, nom in (("separation", "séparation"), ("restauration", "restauration")):
                v = ia.qualification(b, t)
                sym = {"ok": "✔", "lent": "≈", "echec": "✖", "": "?"}.get(v, "?")
                parts.append(f"{sym} {nom} : {ia.VERDICTS.get(v, v)}")
            rows.append(f"<b>{ia.label(b)}</b><br>" + "<br>".join(parts))
        self.engines.setText("<br>".join(rows) if rows else
                             "Aucune carte graphique utilisable pour l'IA : le processeur fait les calculs "
                             "(bibliothèques optimisées Intel oneDNN/MKL, valables aussi pour les processeurs AMD).")

    def _test_engines(self):
        """Qualification des cartes dans un fil de fond (la fenêtre reste utilisable)."""
        import threading

        from PySide6.QtCore import QTimer

        from . import ia
        self.test_btn.setEnabled(False)
        self.test_btn.setText("🧪  Test en cours (1 à 3 min par carte)…")
        done = {"fini": False}

        def run():
            for b in ia.backends():
                if b["famille"] not in ("cuda", "cpu"):
                    ia.qualify(b)
            done["fini"] = True

        def poll():
            if done["fini"]:
                self._show_engines()
                self.test_btn.setText("🧪  Tester les cartes graphiques")
                self.test_btn.setEnabled(True)
            else:
                QTimer.singleShot(500, poll)
        threading.Thread(target=run, daemon=True).start()
        poll()

    def _check_now(self):
        p = self.parent()
        if p is not None and hasattr(p, "check_updates"):
            p.check_updates(force=True)
            QMessageBox.information(self, "Mises à jour", "Recherche lancée en arrière-plan : le résultat s'affichera "
                                                           "en haut de la fenêtre.")

    def _save(self):
        H.set_("maj/auto", self.maj.isChecked())
        H.set_("calcul", self.calc.currentData())
        H.set_("separation", self.sep.currentData())
        H.set_("rapport_qualite", self.report.isChecked())
        H.set_("audio/mode", self.mode.currentData())
        chosen = next((n for n, c in self.theme_cards.items() if c.isChecked()), None)
        from .theme import THEME
        self.theme_changed = bool(chosen and chosen != THEME)
        if chosen:
            H.set_("theme", chosen)
        H.set_("animations", self.anim.currentData())
        H.set_("sortie_audio", "default" if self.out.currentData() is None else self.out.currentData())
        self.accept()
