"""Rapport qualité affiché après un export : mesures normalisées et verdict de conformité."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QLabel, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout

from . import hardware as H
from .formats import BY_KEY, true_peak_ceiling
from .hifi import analyze_file, compliance


def build_report(path, fmt_key: str, target_lufs=None):
    rep = analyze_file(path)
    rows = compliance(rep, target_lufs, true_peak_ceiling(BY_KEY[fmt_key]))
    ok = all(r[3] is not False for r in rows if r[0] != "Format")
    return rep, rows, ok


class QualityReportDialog(QDialog):
    def __init__(self, parent, path, rows, ok):
        super().__init__(parent)
        self.setWindowTitle("Rapport qualité")
        self.setMinimumWidth(620)
        v = QVBoxLayout(self)
        v.setContentsMargins(20, 18, 20, 16)
        head = QLabel(("✔  Conforme aux normes" if ok else "⚠  À vérifier") + f" — {Path(path).name}")
        head.setObjectName("Title")
        v.addWidget(head)
        sub = QLabel("Mesures faites sur le fichier réellement écrit (après encodage), selon ITU-R BS.1770-5, "
                     "EBU R128 et la définition Hi-Res Audio de la Japan Audio Society.")
        sub.setObjectName("Muted")
        sub.setWordWrap(True)
        v.addWidget(sub)
        t = QTableWidget(len(rows), 4)
        t.setHorizontalHeaderLabels(["Critère", "Mesure", "Exigence", ""])
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QTableWidget.NoEditTriggers)
        t.setSelectionMode(QTableWidget.NoSelection)
        for i, (name, val, req, good) in enumerate(rows):
            for j, txt in enumerate((name, val, req, "✔" if good else ("—" if good is None else "✖"))):
                it = QTableWidgetItem(txt)
                if j == 3:
                    it.setTextAlignment(Qt.AlignCenter)
                t.setItem(i, j, it)
        t.resizeColumnsToContents()
        t.horizontalHeader().setStretchLastSection(True)
        t.setMinimumHeight(40 + 30 * len(rows))
        v.addWidget(t)
        close = QPushButton("Fermer")
        close.clicked.connect(self.accept)
        v.addWidget(close, 0, Qt.AlignRight)


def show_report(parent, path, fmt_key, target_lufs=None):
    """Affiche le rapport (si activé dans les Paramètres). Retourne le verdict."""
    rep, rows, ok = build_report(path, fmt_key, target_lufs)
    if H.settings().value("rapport_qualite", True, type=bool):
        dlg = QualityReportDialog(parent, path, rows, ok)
        dlg.setAttribute(Qt.WA_DeleteOnClose)
        dlg.show()
        parent._last_report = dlg
    return ok, rows
