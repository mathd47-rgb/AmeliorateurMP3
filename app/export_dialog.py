"""Fenêtre d'export commune : choix du format (standards, sans perte, atypiques)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton,
    QVBoxLayout,
)

from .formats import BY_KEY, FORMATS, GROUPS, estimate_size_mb
from .theme import SELECT, TEXT

GROUP_HINTS = {
    "Standards": "Pour écouter et partager",
    "Sans perte": "Qualité intégrale, pour archiver ou retravailler",
    "Hi-Res": "24 bits / 96 kHz et plus (norme Hi-Res Audio)",
    "Atypiques": "Pour la vidéo, la radio, ou pour le fun",
}


class ExportDialog(QDialog):
    """Retourne (clé du format, chemin choisi, option de volume) via .result_values."""

    def __init__(self, parent, default_name: str, duration_s: float, loudness_options=None, directory=None,
                 folder_mode=False):
        super().__init__(parent)
        self.folder_mode = folder_mode      # traitement par lot : on choisit un dossier, pas un fichier
        self.setWindowTitle("Exporter")
        self.setMinimumSize(720, 520)
        self.duration = duration_s
        self.default_name = default_name
        self.directory = directory or str(Path.home() / "Music")
        self.result_values = None
        settings = QSettings("AmeliorateurMP3", "app")
        last = settings.value("export/format", "mp3_320")

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        title = QLabel("Choisissez un format")
        title.setObjectName("Title")
        root.addWidget(title)

        body = QHBoxLayout()
        self.list = QListWidget()
        self.list.setMinimumWidth(330)
        self.list.setStyleSheet("QListWidget { background: transparent; border: none; }"
                                "QListWidget::item { padding: 7px 8px; border-radius: 8px; }"
                                f"QListWidget::item:selected {{ background: {SELECT}; color: {TEXT}; }}")
        for g in GROUPS:
            head = QListWidgetItem(f"{g.upper()}  ·  {GROUP_HINTS[g]}")
            head.setFlags(Qt.NoItemFlags)
            f = head.font()
            f.setBold(True)
            f.setPointSizeF(8.5)
            head.setFont(f)
            self.list.addItem(head)
            for fmt in (x for x in FORMATS if x.group == g):
                it = QListWidgetItem("   " + fmt.label)
                it.setData(Qt.UserRole, fmt.key)
                self.list.addItem(it)
                if fmt.key == last:
                    self.list.setCurrentItem(it)
        self.list.currentItemChanged.connect(self._update_info)
        self.list.itemDoubleClicked.connect(lambda *_: self._go())
        body.addWidget(self.list, 3)

        side = QVBoxLayout()
        self.info_title = QLabel()
        self.info_title.setStyleSheet("font-size: 13pt; font-weight: 700;")
        self.info_title.setWordWrap(True)
        self.info_desc = QLabel()
        self.info_desc.setWordWrap(True)
        self.info_desc.setObjectName("Muted")
        self.info_size = QLabel()
        self.info_size.setWordWrap(True)
        side.addWidget(self.info_title)
        side.addWidget(self.info_desc)
        side.addSpacing(8)
        side.addWidget(self.info_size)
        side.addSpacing(16)
        side.addWidget(QLabel("Fréquence d'échantillonnage"))
        self.rate = QComboBox()
        self.rate.addItem("44,1 kHz — musique, CD, streaming", None)
        self.rate.addItem("48 kHz — vidéo (YouTube, montage, TikTok…)", 48000)
        self.rate.addItem("88,2 kHz — haute résolution (multiple du CD)", 88200)
        self.rate.addItem("96 kHz — haute résolution (Hi-Res)", 96000)
        self.rate.setToolTip("Les formats Hi-Res imposent leur fréquence. Le traitement interne est en 32 bits "
                             "flottants ; le rééchantillonnage est fait par SoX (qualité studio).")
        self.rate.setCurrentIndex(max(0, self.rate.findData(settings.value("export/rate", None, type=int) or None)))
        side.addWidget(self.rate)
        side.addSpacing(8)
        self.sample_rate = None
        self.loud = None
        if loudness_options:
            side.addWidget(QLabel("Volume du fichier"))
            self.loud = QComboBox()
            self.loud.addItems(loudness_options)
            side.addWidget(self.loud)
        side.addStretch(1)
        body.addLayout(side, 2)
        root.addLayout(body, 1)

        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel = QPushButton("Annuler")
        cancel.clicked.connect(self.reject)
        self.ok = QPushButton("⬇  Exporter…")
        self.ok.setObjectName("Primary")
        self.ok.setMinimumHeight(40)
        self.ok.clicked.connect(self._go)
        btns.addWidget(cancel)
        btns.addWidget(self.ok)
        root.addLayout(btns)
        if self.list.currentItem() is None:
            self.list.setCurrentRow(1)
        self._update_info()

    def _current(self):
        it = self.list.currentItem()
        key = it.data(Qt.UserRole) if it else None
        return BY_KEY.get(key)

    def _update_info(self, *_):
        fmt = self._current()
        self.ok.setEnabled(fmt is not None)
        if not fmt:
            return
        self.info_title.setText(fmt.label)
        self.info_desc.setText(fmt.desc)
        size = estimate_size_mb(fmt, self.duration)
        extra = []
        if fmt.cover:
            extra.append("titre, artiste et pochette conservés")
        elif fmt.tags:
            extra.append("titre et artiste conservés")
        self.info_size.setText(f"Taille estimée : ~{size:.1f} Mo  ·  extension {fmt.ext}"
                               + (f"\n{extra[0]}" if extra else ""))

    def _go(self):
        fmt = self._current()
        if not fmt:
            return
        if self.folder_mode:
            path = QFileDialog.getExistingDirectory(self, "Dossier où enregistrer les morceaux améliorés",
                                                    self.directory)
            if not path:
                return
        else:
            default = str(Path(self.directory) / (self.default_name + fmt.ext))
            path, _ = QFileDialog.getSaveFileName(self, "Enregistrer sous", default, f"{fmt.label} (*{fmt.ext})")
            if not path:
                return
            if not path.lower().endswith(fmt.ext):
                path += fmt.ext
        st = QSettings("AmeliorateurMP3", "app")
        st.setValue("export/format", fmt.key)
        self.sample_rate = self.rate.currentData()
        st.setValue("export/rate", self.sample_rate or 0)
        self.result_values = (fmt.key, path, self.loud.currentIndex() if self.loud else 0)
        self.accept()
