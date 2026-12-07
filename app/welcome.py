"""Accueil au premier lancement : « Que voulez-vous faire ? » en trois grandes cartes."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from . import hardware as H

CHOICES = [
    (0, "✨", "Améliorer un morceau", "Rendre un MP3 plus large et plus vivant, en un clic."),
    (1, "🎛", "Retoucher, ajouter ma voix", "Couper, assembler, ajouter des sons, chanter, remasteriser."),
    (2, "🥁", "Composer ma musique", "Créer un rythme, une basse et une mélodie, sans connaître la musique."),
]


class WelcomeDialog(QDialog):
    chosen = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Bienvenue")
        self.setMinimumWidth(640)
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 22, 26, 20)
        root.setSpacing(12)
        t = QLabel("♪  Bienvenue dans l'Améliorateur MP3")
        t.setObjectName("Title")
        root.addWidget(t)
        sub = QLabel("Que voulez-vous faire ? Vous pourrez changer à tout moment avec les onglets en haut.")
        sub.setObjectName("Muted")
        sub.setWordWrap(True)
        root.addWidget(sub)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.buttons = []
        for tab, icon, title, desc in CHOICES:
            b = QPushButton(f"{icon}\n\n{title}\n\n{desc}")
            b.setMinimumSize(190, 170)
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet("QPushButton { text-align: center; padding: 14px; font-size: 10.5pt; "
                            "border-radius: 14px; }")
            b.clicked.connect(lambda _=False, k=tab: self._choose(k))
            row.addWidget(b)
            self.buttons.append(b)
        root.addLayout(row)
        tip = QLabel("💡 Besoin d'aide à tout moment : touche <b>F1</b> ou bouton <b>❓ Aide</b>. "
                     "Laissez la souris sur un bouton pour savoir à quoi il sert.")
        tip.setWordWrap(True)
        root.addWidget(tip)
        bottom = QHBoxLayout()
        self.never = QCheckBox("Ne plus afficher cet accueil")
        self.never.setChecked(True)
        bottom.addWidget(self.never)
        bottom.addStretch(1)
        close = QPushButton("Plus tard")
        close.clicked.connect(self.accept)
        bottom.addWidget(close)
        root.addLayout(bottom)
        self.finished.connect(self._remember)

    def _choose(self, tab):
        self.chosen.emit(tab)
        self.accept()

    def _remember(self, *_):
        if self.never.isChecked():
            H.set_("accueil/vu", True)
