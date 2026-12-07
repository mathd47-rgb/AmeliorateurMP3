"""Thèmes visuels et feuille de style.

Le thème est choisi dans ⚙ Paramètres et appliqué au démarrage (les couleurs sont lues une fois par
tous les écrans). Chaque thème respecte un contraste texte/fond d'au moins 4,5:1 (WCAG AA).
"""
from PySide6.QtCore import QSettings
from PySide6.QtGui import QColor

#            fond      panneau   panneau 2  bordure   texte     discret   accent    accent 2   sélection survol    désactivé clair
THEMES = {
    "Nuit": ("#0d0f16", "#151824", "#1c2030", "#262b3d", "#e8eaf2", "#8a90a6", "#8b5cf6", "#22d3ee", "#2a2f45", "#22273a", "#555b70", False),
    "Clair": ("#eef0f6", "#ffffff", "#f3f4f9", "#d6d9e4", "#161a26", "#555b70", "#6d4aff", "#0b8fb0", "#e3e0ff", "#eceef5", "#a3a8b8", True),
    "Néon": ("#07060d", "#110d1f", "#1a1430", "#30255a", "#f4ecff", "#a597cc", "#ff2bd6", "#00e5ff", "#2c1f4d", "#1f1838", "#5c5080", False),
    "Studio analogique": ("#14110d", "#1d1914", "#27211a", "#3b3227", "#f3e9da", "#ab9d87", "#e0892b", "#e8c547", "#3a2f22", "#2c251c", "#6a5d4c", False),
    "Océan": ("#061217", "#0c1e26", "#122a34", "#1e3d4a", "#e2f4f8", "#88aab5", "#1fb5a8", "#5ec8ff", "#183846", "#14303b", "#4b6873", False),
    "Contraste élevé": ("#000000", "#000000", "#121212", "#ffffff", "#ffffff", "#e6e6e6", "#ffd400", "#00e5ff", "#333333", "#1f1f1f", "#9a9a9a", False),
}
THEME_DESC = {
    "Nuit": "Sombre et doux pour les yeux (par défaut)",
    "Clair": "Fond clair, pour les pièces lumineuses",
    "Néon": "Rose et cyan électriques, ambiance club",
    "Studio analogique": "Tons chauds d'une console vintage",
    "Océan": "Bleus et turquoises apaisants",
    "Contraste élevé": "Lisibilité maximale (malvoyance, plein soleil)",
}
DEFAULT_THEME = "Nuit"


def current_theme() -> str:
    name = QSettings("AmeliorateurMP3", "app").value("theme", DEFAULT_THEME)
    return name if name in THEMES else DEFAULT_THEME


THEME = current_theme()
(BG, PANEL, PANEL_2, BORDER, TEXT, MUTED, ACCENT, ACCENT_2, SELECT, HOVER, DISABLED, LIGHT) = THEMES[THEME]
ON_BRIGHT = "#0d0f16"      # texte posé sur une couleur vive (bulles, notes) : toujours sombre


def contrast_ratio(a: str, b: str) -> float:
    """Rapport de contraste WCAG 2 entre deux couleurs (1 à 21)."""
    def lum(h):
        c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


# texte sur les boutons colorés (accent) : blanc ou sombre, le plus lisible des deux pour ce thème
ON_ACCENT = "#ffffff" if contrast_ratio("#ffffff", ACCENT) >= contrast_ratio(ON_BRIGHT, ACCENT) else ON_BRIGHT

STEM_COLORS = {
    "vocals": "#f472b6",
    "drums": "#fb923c",
    "bass": "#a78bfa",
    "guitar": "#4ade80",
    "piano": "#38bdf8",
    "other": "#facc15",
}

STEM_ICONS = {
    "vocals": "🎤",
    "drums": "🥁",
    "bass": "🎸",
    "guitar": "🎸",
    "piano": "🎹",
    "other": "🎻",
}


def qc(hex_color: str, alpha: int = 255) -> QColor:
    c = QColor(hex_color)
    c.setAlpha(alpha)
    return c


STYLE = f"""
QWidget {{
    background: {BG};
    color: {TEXT};
    font-family: "Segoe UI Variable Text", "Segoe UI";
    font-size: 10pt;
}}
QLabel {{ background: transparent; }}
QLabel#Title {{ font-size: 15pt; font-weight: 700; }}
QLabel#Muted {{ color: {MUTED}; }}
QLabel#Section {{ color: {MUTED}; font-size: 8.5pt; font-weight: 700; letter-spacing: 1px; }}
QFrame#Card {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 16px; }}
QPushButton {{
    background: {PANEL_2}; border: 1px solid {BORDER}; border-radius: 10px;
    padding: 8px 16px; color: {TEXT};
}}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton:pressed {{ background: {BORDER}; }}
QPushButton:disabled {{ color: {DISABLED}; border-color: {PANEL_2}; }}
QPushButton#Primary {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {ACCENT}, stop:1 {ACCENT_2});
    border: none; color: {ON_ACCENT}; font-weight: 600;
}}
QPushButton#Primary:disabled {{ background: {PANEL_2}; color: {DISABLED}; }}
QPushButton#Play {{
    background: {PANEL_2}; border: 2px solid {ACCENT}; border-radius: 12px;
    font-size: 12pt; font-weight: 700; color: {TEXT};
}}
QPushButton#Play:hover {{ border-color: {ACCENT_2}; background: {BORDER}; }}
QPushButton#Play:disabled {{ border-color: {BORDER}; color: {DISABLED}; }}
QPushButton#Lane {{ padding: 8px 18px; font-weight: 600; border-radius: 10px; }}
QPushButton#Lane:checked {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {ACCENT}, stop:1 {ACCENT_2});
    border: none; color: {ON_ACCENT};
}}
QPushButton#Link {{ background: transparent; border: none; color: {MUTED}; padding: 4px 6px; }}
QPushButton#Link:hover {{ color: {TEXT}; }}
QSlider::groove:horizontal {{ height: 6px; background: {BORDER}; border-radius: 3px; }}
QSlider::sub-page:horizontal {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {ACCENT}, stop:1 {ACCENT_2});
    border-radius: 3px;
}}
QSlider::handle:horizontal {{
    background: white; width: 16px; height: 16px; margin: -5px 0; border-radius: 8px;
}}
QSlider::handle:horizontal:hover {{ background: {ACCENT_2}; }}
QSlider:disabled {{ opacity: 0.4; }}
QSlider::sub-page:horizontal:disabled {{ background: {BORDER}; }}
QSlider::handle:horizontal:disabled {{ background: {DISABLED}; }}
QCheckBox {{ background: transparent; spacing: 8px; }}
QCheckBox::indicator {{ width: 18px; height: 18px; border-radius: 5px; border: 1px solid {BORDER}; background: {PANEL_2}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 5px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QMenu {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 10px; padding: 6px; }}
QMenu::item {{ padding: 8px 22px; border-radius: 6px; }}
QMenu::item:selected {{ background: {PANEL_2}; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 6px 8px; }}
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{
    background: transparent; color: {MUTED}; padding: 9px 22px; margin-right: 6px;
    border: 1px solid transparent; border-radius: 10px; font-size: 11pt; font-weight: 600;
}}
QTabBar::tab:selected {{ background: {PANEL_2}; color: {TEXT}; border-color: {BORDER}; }}
QTabBar::tab:hover:!selected {{ color: {TEXT}; }}
QTabWidget#Small QTabBar::tab, QTabWidget QTabWidget QTabBar::tab {{ padding: 6px 12px; font-size: 9.5pt; }}
QComboBox {{ background: {PANEL_2}; border: 1px solid {BORDER}; border-radius: 8px; padding: 5px 10px; }}
QComboBox:hover {{ border-color: {ACCENT}; }}
QComboBox QAbstractItemView {{ background: {PANEL}; border: 1px solid {BORDER}; selection-background-color: {PANEL_2}; }}
QSpinBox {{ background: {PANEL_2}; border: 1px solid {BORDER}; border-radius: 8px; padding: 4px 8px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; }}
QScrollBar::handle:horizontal {{ background: {BORDER}; border-radius: 5px; min-width: 40px; }}
QListWidget, QTreeWidget {{ outline: none; }}
QProgressBar {{ background: {PANEL_2}; border: none; border-radius: 4px; }}
QProgressBar::chunk {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {ACCENT}, stop:1 {ACCENT_2}); border-radius: 4px;
}}
QToolTip {{ background: {PANEL_2}; color: {TEXT}; border: 1px solid {BORDER}; padding: 6px; border-radius: 6px; }}
QMessageBox {{ background: {PANEL}; }}
"""
