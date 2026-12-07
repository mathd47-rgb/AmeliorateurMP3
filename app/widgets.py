"""Composants visuels animés : scène stéréo, spectre, forme d'onde, cartes, interrupteur A/B."""
from __future__ import annotations

import math
import time

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import (
    QBrush, QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import QAbstractButton, QSizePolicy, QWidget

from .engine import SR
from .theme import ACCENT, ACCENT_2, BG, BORDER, MUTED, ON_ACCENT, ON_BRIGHT, PANEL, PANEL_2, STEM_COLORS, STEM_ICONS, TEXT, qc


def level_01(rms: float) -> float:
    """RMS -> 0..1 sur une échelle en dB (-50 dB .. -6 dB)."""
    if rms <= 1e-7:
        return 0.0
    return float(min(1.0, max(0.0, (20 * math.log10(rms) + 50) / 44)))


def _font(size: float, weight=QFont.Normal) -> QFont:
    f = QFont("Segoe UI Variable Text")
    f.setPointSizeF(size)
    f.setWeight(weight)
    return f


# Profondeur de chaque instrument sur la scène (0 = fond, 1 = devant l'auditeur)
ROWS = {"drums": 0.12, "piano": 0.27, "guitar": 0.42, "other": 0.57, "bass": 0.72, "vocals": 0.86}


class _Stage:
    """Vue de dessus de la scène : l'auditeur en bas, les instruments placés gauche/droite.

    Glisser une bulle = position ; molette = largeur ; double-clic = recentrer.
    (Logique commune aux deux versions : dessin par le processeur ou par la carte graphique.)
    """

    def __init__(self):
        super().__init__()
        self.setMinimumSize(340, 260)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMouseTracking(True)
        self.mode = "empty"          # empty | loading | ready
        self.status = ""
        self.params = None
        self.stems: list[str] = []
        self.labels: dict[str, str] = {}
        self.levels: dict[str, float] = {}
        self.energy = 0.0
        self.bass = 0.0
        self.trails: list[np.ndarray] = []
        self.width_value = 0.0
        self.mode_b = True
        self.phase = 0.0
        self._last_t = time.perf_counter()
        self._rects: dict[str, QRectF] = {}
        self._text_w: dict[str, float] = {}
        self._cache_key = None
        self._sprites: dict[str, QPixmap] = {}
        self._bg_pm = self._halo_pm = None
        self.quality = 2          # 2 complètes, 1 réduites, 0 désactivées
        self.paint_ms = 0.0       # coût moyen d'une image (pour l'adaptation automatique)
        self._drag = None
        self._hover = None

    # ----- données -----
    def set_stems(self, names, labels, params):
        self.stems = list(names)
        self.labels = labels
        self.params = params
        self.levels = {n: 0.0 for n in names}
        font = _font(9.5, QFont.Bold)
        fm = QFontMetricsF(font)
        self._text_w, self._label_pm = {}, {}
        for n in names:
            txt = f"{STEM_ICONS.get(n, '')} {labels.get(n, n)}"
            tw = fm.horizontalAdvance(txt)
            self._text_w[n] = tw + 30
            # Étiquette pré-dessinée : le rendu des emojis à chaque image coûte cher
            pm = self._pm(tw + 4, fm.height() + 4)
            q = QPainter(pm)
            q.setRenderHint(QPainter.TextAntialiasing)
            q.setFont(font)
            q.setPen(QColor(ON_BRIGHT))
            q.drawText(QRectF(0, 0, tw + 4, fm.height() + 4), Qt.AlignCenter, txt)
            q.end()
            self._label_pm[n] = pm
        self.mode = "ready"
        self.update()

    def set_loading(self, msg: str):
        self.mode = "loading"
        self.status = msg
        self.update()

    def set_empty(self):
        self.mode = "empty"
        self.update()

    def update_frame(self, frame):
        now = time.perf_counter()
        dt = min(0.1, now - self._last_t)
        self._last_t = now
        meters = frame[1] if frame else {}
        for n in self.stems:
            target = level_01(meters.get(n, 0.0))
            cur = self.levels.get(n, 0.0)
            k = 0.55 if target > cur else 0.12
            self.levels[n] = cur + (target - cur) * k
        vals = list(self.levels.values()) or [0.0]
        self.energy = self.energy * 0.8 + 0.2 * (sum(vals) / len(vals))
        low = (self.levels.get("bass", 0.0) + self.levels.get("drums", 0.0)) / 2
        self.bass = max(low, self.bass * 0.9)
        self.phase = (self.phase + dt * (0.12 + self.energy * 0.9)) % 1.0

        if frame is not None:
            blk = frame[0][:, -1536::6]
            m = (blk[0] + blk[1]) * 0.5
            s = (blk[0] - blk[1]) * 0.5
            self.trails.append(np.stack([s, m]))
            self.trails = self.trails[-3:]
            mm, ss = float(np.sqrt(np.mean(m * m))), float(np.sqrt(np.mean(s * s)))
            target_w = ss / mm if mm > 1e-5 else 0.0
            self.width_value = self.width_value * 0.85 + 0.15 * target_w
        elif self.trails:
            self.trails = self.trails[1:]
        self.update()

    # ----- géométrie -----
    def _stage(self) -> QRectF:
        return QRectF(self.rect()).adjusted(24, 56, -24, -40)

    def _bubble_rect(self, name: str) -> QRectF:
        st = self._stage()
        sp = self.params["stems"][name]
        cx = st.center().x() + sp["pan"] * st.width() * 0.40
        cy = st.top() + ROWS.get(name, 0.5) * st.height() * 0.88
        spread = sp["largeur"] * 0.6 + sp["espace"] * 1.2
        lvl = self.levels.get(name, 0.0)
        w = max(self._text_w.get(name, 80), 48 + spread * 70) * (1 + lvl * 0.35)
        h = 38 * (1 + lvl * 0.35)
        return QRectF(cx - w / 2, cy - h / 2, w, h)

    # ----- dessin -----
    def paintEvent(self, e):
        t0 = time.perf_counter()
        self._paint(e)
        self.paint_ms = self.paint_ms * 0.9 + 0.1 * (time.perf_counter() - t0) * 1000

    def _paint(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())

        path = QPainterPath()
        path.addRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 18, 18)
        p.setClipPath(path)
        self._ensure_cache()
        st = self._stage()
        lx, ly = st.center().x(), st.bottom() + 18

        # Fond pré-dessiné + halo pré-dessiné dont seule l'opacité pulse sur les basses
        # fond + halo pré-fusionnés sur 8 niveaux : une seule copie d'image par trame (au lieu de deux
        # mélanges plein écran avec transparence, coûteux sur un écran à 200 %)
        level = min(7, int((self.bass if self.quality else 0.18) * 8))
        p.drawPixmap(0, 0, self._bg_levels[level])

        # Ondes qui partent de l'auditeur (moins nombreuses en qualité réduite, absentes si désactivées)
        spacing = r.height() / 4.5
        n_waves = (0, 3, 6)[self.quality]
        for k in range(n_waves):
            rad = (k + self.phase) * spacing
            a = max(0, int((70 + self.energy * 90) * (1 - rad / (spacing * 6))))
            p.setPen(QPen(qc(ACCENT_2, a), 1.2))
            p.drawArc(QRectF(lx - rad * 1.4, ly - rad, rad * 2.8, rad * 2), 0, 180 * 16)

        if self.mode == "ready" and self.params:
            self._paint_bubbles(p)
            self._paint_scope(p, r)
            self._paint_listener(p, lx, ly)
            self._paint_badge(p)
            hint = ("Glissez une bulle pour la déplacer · molette pour l'élargir · double-clic pour recentrer"
                    if self._hover or self._drag else "")
            if hint:
                p.setFont(_font(9))
                p.setPen(qc(TEXT, 200))
                p.drawText(QRectF(r.left(), 14, r.width(), 20), Qt.AlignHCenter, hint)
        elif self.mode == "loading":
            self._paint_loading(p, r)
        else:
            self._paint_empty(p, r)
        p.end()

    # ----- caches (les dégradés plein écran coûtent cher sur un écran à 200 %) -----
    def _pm(self, w, h) -> QPixmap:
        dpr = self.devicePixelRatioF()
        pm = QPixmap(max(1, int(w * dpr)), max(1, int(h * dpr)))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.transparent)
        return pm

    def _ensure_cache(self):
        key = (self.width(), self.height(), self.devicePixelRatioF())
        if key == self._cache_key:
            return
        self._cache_key = key
        self._sprites = {}
        r = QRectF(self.rect())
        st = self._stage()
        lx, ly = st.center().x(), st.bottom() + 18

        bg = self._pm(r.width(), r.height())
        q = QPainter(bg)
        q.setRenderHint(QPainter.Antialiasing)
        q.fillRect(r, QColor(PANEL))
        q.setPen(QPen(qc(BORDER, 200), 1, Qt.DashLine))
        q.drawLine(QPointF(lx, st.top()), QPointF(lx, st.bottom()))
        q.setFont(_font(9, QFont.DemiBold))
        q.setPen(qc(MUTED))
        q.drawText(QRectF(st.left(), st.bottom() + 6, 80, 20), Qt.AlignLeft, "◀ GAUCHE")
        q.drawText(QRectF(st.right() - 80, st.bottom() + 6, 80, 20), Qt.AlignRight, "DROITE ▶")
        q.end()

        halo = self._pm(r.width(), r.height())
        q = QPainter(halo)
        g = QRadialGradient(QPointF(lx, ly), r.height() * 1.1)
        g.setColorAt(0.0, qc(ACCENT, 150))
        g.setColorAt(0.5, qc(ACCENT_2, 40))
        g.setColorAt(1.0, qc(PANEL, 0))
        q.fillRect(r, g)
        q.end()
        self._bg_pm, self._halo_pm = bg, halo
        self._bg_levels = []
        for k in range(8):
            pm = self._pm(r.width(), r.height())
            q = QPainter(pm)
            q.drawPixmap(0, 0, bg)
            q.setOpacity(0.27 + 0.73 * (k + 0.5) / 8)
            q.drawPixmap(0, 0, halo)
            q.end()
            self._bg_levels.append(pm)

    def _sprite(self, col: str) -> QPixmap:
        """Lueur radiale pré-dessinée, étirée et rendue plus ou moins opaque à chaque image."""
        if col not in self._sprites:
            pm = self._pm(128, 128)
            q = QPainter(pm)
            q.setRenderHint(QPainter.Antialiasing)
            g = QRadialGradient(QPointF(64, 64), 64)
            g.setColorAt(0.0, qc(col, 255))
            g.setColorAt(1.0, qc(col, 0))
            q.setPen(Qt.NoPen)
            q.setBrush(g)
            q.drawEllipse(QRectF(0, 0, 128, 128))
            q.end()
            self._sprites[col] = pm
        return self._sprites[col]

    def _paint_listener(self, p, lx, ly):
        p.setPen(Qt.NoPen)
        p.setBrush(qc(TEXT, 230))
        p.drawEllipse(QPointF(lx, ly - 4), 9, 9)
        p.setBrush(qc(TEXT, 160))
        p.drawEllipse(QPointF(lx - 11, ly - 4), 3, 5)
        p.drawEllipse(QPointF(lx + 11, ly - 4), 3, 5)

    def _paint_bubbles(self, p):
        self._rects = {}
        order = sorted(self.stems, key=lambda n: ROWS.get(n, 0.5))
        for name in order:
            rect = self._bubble_rect(name)
            self._rects[name] = rect
            col = STEM_COLORS.get(name, ACCENT)
            lvl = self.levels.get(name, 0.0)
            sp = self.params["stems"][name]
            c = rect.center()

            # Halo de réverb
            sprite = self._sprite(col)
            rv = sp["reverb"]
            if rv > 0.005 and self.quality >= 2:
                d = rect.width() * 0.55 + rv * 260
                p.setOpacity((35 + 70 * lvl) / 255)
                p.drawPixmap(QRectF(c.x() - d, c.y() - d * 0.5, 2 * d, d), sprite, QRectF(sprite.rect()))

            # Lueur
            if self.quality >= 1:
                gw, gh = rect.width() * 0.75, rect.height() * 0.95
                p.setOpacity((60 + 170 * lvl) / 255)
                p.drawPixmap(QRectF(c.x() - gw, c.y() - gh, 2 * gw, 2 * gh), sprite, QRectF(sprite.rect()))
                p.setOpacity(1.0)

            # Bulle
            body = QLinearGradient(rect.topLeft(), rect.bottomLeft())
            body.setColorAt(0.0, qc(col, 255))
            body.setColorAt(1.0, qc(col, 150))
            p.setBrush(body)
            sel = name in (self._hover, self._drag)
            p.setPen(QPen(QColor(TEXT), 2) if sel else Qt.NoPen)
            p.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)

            lp = self._label_pm[name]
            lw, lh = lp.width() / lp.devicePixelRatio(), lp.height() / lp.devicePixelRatio()
            p.drawPixmap(QPointF(c.x() - lw / 2, c.y() - lh / 2), lp)

    def _paint_scope(self, p, r):
        size = 120
        box = QRectF(r.right() - size - 18, 18, size, size)
        p.setPen(QPen(qc(BORDER), 1))
        p.setBrush(qc(BG, 160))
        p.drawRoundedRect(box, 12, 12)
        c = box.center()
        p.setPen(QPen(qc(BORDER, 160), 1, Qt.DotLine))
        p.drawLine(QPointF(c.x(), box.top() + 8), QPointF(c.x(), box.bottom() - 8))
        p.drawLine(QPointF(box.left() + 8, c.y()), QPointF(box.right() - 8, c.y()))
        half = size / 2 - 8
        trails = self.trails if self.quality >= 2 else self.trails[-1:]
        for i, tr in enumerate(trails):
            a = int(60 + 180 * (i + 1) / len(trails))
            pts = np.clip(tr * half * 1.4, -half, half)
            poly = QPolygonF([QPointF(c.x() + x, c.y() - y) for x, y in zip(pts[0], pts[1])])
            p.setPen(QPen(qc(ACCENT_2, a), 1.6))
            p.drawPoints(poly)
        p.setFont(_font(8, QFont.DemiBold))
        p.setPen(qc(MUTED))
        p.drawText(QRectF(box.left(), box.bottom() + 4, size, 16), Qt.AlignHCenter,
                   f"LARGEUR STÉRÉO  {min(self.width_value, 2) * 100:.0f} %")

    def _paint_badge(self, p):
        txt = "B · Amélioré" if self.mode_b else "A · Original"
        rect = QRectF(18, 18, 128, 30)
        if self.mode_b:
            g = QLinearGradient(rect.topLeft(), rect.topRight())
            g.setColorAt(0, QColor(ACCENT))
            g.setColorAt(1, QColor(ACCENT_2))
            p.setBrush(g)
        else:
            p.setBrush(QColor(BORDER))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(rect, 15, 15)
        p.setPen(QColor(ON_ACCENT if self.mode_b else TEXT))
        p.setFont(_font(9.5, QFont.Bold))
        p.drawText(rect, Qt.AlignCenter, txt)

    def _paint_empty(self, p, r):
        t = time.perf_counter()
        box = r.adjusted(40, 40, -40, -60)
        p.setPen(QPen(qc(MUTED, 120), 1.5, Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(box, 18, 18)
        c = QPointF(box.center().x(), box.center().y() - 30)
        for k in range(3):
            ph = ((t * 0.5) + k / 3) % 1
            p.setPen(QPen(qc(ACCENT_2, int(160 * (1 - ph))), 2))
            p.drawEllipse(c, 30 + ph * 50, 30 + ph * 50)
        g = QLinearGradient(c.x() - 30, c.y() - 30, c.x() + 30, c.y() + 30)
        g.setColorAt(0, QColor(ACCENT))
        g.setColorAt(1, QColor(ACCENT_2))
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawEllipse(c, 30, 30)
        p.setPen(QColor(ON_ACCENT))
        p.setFont(_font(20, QFont.Bold))
        p.drawText(QRectF(c.x() - 30, c.y() - 30, 60, 60), Qt.AlignCenter, "♪")
        p.setFont(_font(14, QFont.DemiBold))
        p.setPen(QColor(TEXT))
        p.drawText(QRectF(box.left(), c.y() + 70, box.width(), 30), Qt.AlignHCenter, "Glissez un MP3 ici")
        p.setFont(_font(10))
        p.setPen(QColor(MUTED))
        p.drawText(QRectF(box.left(), c.y() + 100, box.width(), 24), Qt.AlignHCenter,
                   "ou cliquez pour choisir un morceau")

    def _paint_loading(self, p, r):
        t = time.perf_counter()
        c = QPointF(r.center().x(), r.center().y() - 30)
        p.setPen(QPen(qc(BORDER), 6, Qt.SolidLine, Qt.RoundCap))
        p.drawEllipse(c, 34, 34)
        g = QLinearGradient(c.x() - 34, c.y(), c.x() + 34, c.y())
        g.setColorAt(0, QColor(ACCENT))
        g.setColorAt(1, QColor(ACCENT_2))
        p.setPen(QPen(QBrush(g), 6, Qt.SolidLine, Qt.RoundCap))
        start = int(-(t * 300) % 360 * 16)
        p.drawArc(QRectF(c.x() - 34, c.y() - 34, 68, 68), start, 100 * 16)
        # petites bulles d'instruments qui tournent
        for i, col in enumerate(STEM_COLORS.values()):
            a = t * 1.3 + i * math.tau / 6
            p.setPen(Qt.NoPen)
            p.setBrush(qc(col, 220))
            p.drawEllipse(QPointF(c.x() + math.cos(a) * 64, c.y() + math.sin(a) * 64), 6, 6)
        p.setFont(_font(12, QFont.DemiBold))
        p.setPen(QColor(TEXT))
        p.drawText(QRectF(r.left(), c.y() + 90, r.width(), 26), Qt.AlignHCenter, self.status)
        p.setFont(_font(9.5))
        p.setPen(QColor(MUTED))
        p.drawText(QRectF(r.left(), c.y() + 116, r.width(), 22), Qt.AlignHCenter,
                   "La première ouverture d'un morceau prend environ une minute, ensuite c'est instantané.")

    # ----- souris -----
    def _hit(self, pos):
        for name in sorted(self._rects, key=lambda n: -ROWS.get(n, 0.5)):
            if self._rects[name].adjusted(-6, -6, 6, 6).contains(pos):
                return name
        return None

    def mousePressEvent(self, e):
        if self.mode == "empty":
            self.clicked_empty.emit()
            return
        if self.mode == "ready" and e.button() == Qt.LeftButton:
            self._drag = self._hit(e.position())
            if self._drag:
                self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        if self.mode != "ready":
            self.setCursor(Qt.PointingHandCursor if self.mode == "empty" else Qt.ArrowCursor)
            return
        if self._drag:
            st = self._stage()
            pan = (e.position().x() - st.center().x()) / (st.width() * 0.40)
            self.pan_changed.emit(self._drag, float(max(-1.0, min(1.0, pan))))
        else:
            self._hover = self._hit(e.position())
            self.setCursor(Qt.OpenHandCursor if self._hover else Qt.ArrowCursor)
        self.update()

    def mouseReleaseEvent(self, e):
        if self._drag:
            self._drag = None
            self.setCursor(Qt.OpenHandCursor)
            self.update()

    def mouseDoubleClickEvent(self, e):
        name = self._hit(e.position()) if self.mode == "ready" else None
        if name:
            self.pan_changed.emit(name, 0.0)

    def leaveEvent(self, e):
        self._hover = None
        self.update()

    def wheelEvent(self, e):
        name = self._hit(e.position()) if self.mode == "ready" else None
        if name:
            step = e.angleDelta().y() / 120 * 0.1
            cur = self.params["stems"][name]["largeur"]
            self.width_changed.emit(name, float(max(0.0, min(2.0, cur + step))))
            e.accept()


class StageView(_Stage, QWidget):
    """Scène dessinée par le processeur (fonctionne partout)."""
    pan_changed = Signal(str, float)
    width_changed = Signal(str, float)
    clicked_empty = Signal()


# Note (mesure du tour 3) : une version dessinée par la carte graphique (QOpenGLWidget) a été essayée ;
# elle était plus lente (16,3 ms/image contre 13,7 ms) car les dégradés et images sont renvoyés à la carte à
# chaque image. Le dessin par le processeur, avec mise en cache, est conservé.


class Spectrum(QWidget):
    """Analyseur de fréquences animé (barres + crêtes qui retombent)."""
    BANDS = 64
    N = 2048

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(84)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        edges = np.geomspace(40, 16000, self.BANDS + 1)
        self.freqs = np.fft.rfftfreq(self.N, 1 / SR)
        self.centers = np.sqrt(edges[:-1] * edges[1:])
        # Bandes larges : max des raies ; bandes étroites (graves) : interpolation, sinon elles
        # partageraient toutes la même raie et s'afficheraient identiques.
        self.bins = []
        for lo, hi in zip(edges[:-1], edges[1:]):
            idx = np.where((self.freqs >= lo) & (self.freqs < hi))[0]
            self.bins.append(idx if len(idx) >= 2 else None)
        self.win = np.hanning(self.N).astype(np.float32)
        self.levels = np.zeros(self.BANDS)
        self.peaks = np.zeros(self.BANDS)

    def update_frame(self, frame):
        target = np.zeros(self.BANDS)
        if frame is not None:
            mono = frame[0].mean(axis=0)[-self.N:]
            if len(mono) < self.N:
                mono = np.pad(mono, (self.N - len(mono), 0))
            mag = np.abs(np.fft.rfft(mono * self.win)) / (self.N / 4)
            interp = np.interp(self.centers, self.freqs, mag)
            vals = np.array([mag[idx].max() if idx is not None else interp[k] for k, idx in enumerate(self.bins)])
            # légère pente pour que les aigus soient aussi visibles que les graves
            tilt = np.linspace(0, 12, self.BANDS)
            dbv = 20 * np.log10(vals + 1e-9) + tilt
            target = np.clip((dbv + 66) / 60, 0, 1)
        up = target > self.levels
        self.levels = np.where(up, self.levels * 0.35 + target * 0.65, self.levels * 0.86 + target * 0.14)
        self.peaks = np.maximum(self.peaks - 0.012, self.levels)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        r = QRectF(self.rect()).adjusted(4, 4, -4, -4)
        n = self.BANDS
        gap = 3
        bw = (r.width() - gap * (n - 1)) / n
        key = (self.width(), self.height(), self.devicePixelRatioF())
        if key != getattr(self, "_bg_key", None):
            # Fond des barres pré-dessiné une seule fois
            self._bg_key = key
            dpr = self.devicePixelRatioF()
            self._bg = QPixmap(int(self.width() * dpr), int(self.height() * dpr))
            self._bg.setDevicePixelRatio(dpr)
            self._bg.fill(Qt.transparent)
            q = QPainter(self._bg)
            q.setRenderHint(QPainter.Antialiasing)
            q.setPen(Qt.NoPen)
            q.setBrush(qc(BORDER, 120))
            for i in range(n):
                q.drawRoundedRect(QRectF(r.left() + i * (bw + gap), r.top(), bw, r.height()), 2, 2)
            q.end()
            self._grad = QLinearGradient(0, r.bottom(), 0, r.top())
            self._grad.setColorAt(0, QColor(ACCENT))
            self._grad.setColorAt(1, QColor(ACCENT_2))
        p.drawPixmap(0, 0, self._bg)
        p.setPen(Qt.NoPen)
        white = qc(TEXT, 190)
        for i in range(n):
            x = r.left() + i * (bw + gap)
            h = max(2.0, self.levels[i] * r.height())
            p.fillRect(QRectF(x, r.bottom() - h, bw, h), self._grad)
            if self.peaks[i] > 0.02:
                y = r.bottom() - self.peaks[i] * r.height()
                p.fillRect(QRectF(x, y - 2, bw, 2), white)
        p.end()


class WaveformBar(QWidget):
    """Forme d'onde du morceau, sert de barre de lecture (cliquer/glisser pour se déplacer)."""
    seek = Signal(float)

    def __init__(self):
        super().__init__()
        self.setFixedHeight(64)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.peaks = None
        self.frac = 0.0
        self.duration = 0.0
        self._drag = None
        self._hover = None
        self._cache_key = None

    def set_audio(self, audio: np.ndarray):
        mono = np.abs(audio).max(axis=0)
        nb = 400
        usable = len(mono) // nb * nb
        pk = mono[:usable].reshape(nb, -1).max(axis=1)
        self.peaks = pk / (pk.max() + 1e-9)
        self.duration = audio.shape[1] / SR
        self.update()

    def set_position(self, frac: float):
        if self._drag is None:
            self.frac = frac
            self.update()

    @staticmethod
    def _t(sec: float) -> str:
        return f"{int(sec // 60)}:{int(sec % 60):02d}"

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(52, 6, -52, -6)
        p.setFont(_font(9))
        p.setPen(QColor(MUTED))
        shown = self._drag if self._drag is not None else self.frac
        p.drawText(QRectF(0, 0, 48, self.height()), Qt.AlignVCenter | Qt.AlignRight, self._t(shown * self.duration))
        p.drawText(QRectF(self.width() - 48, 0, 48, self.height()), Qt.AlignVCenter | Qt.AlignLeft,
                   self._t(self.duration))
        if self.peaks is None:
            p.setPen(QPen(qc(BORDER), 2))
            p.drawLine(QPointF(r.left(), r.center().y()), QPointF(r.right(), r.center().y()))
            p.end()
            return
        self._ensure_cache(r)
        x = r.left() + shown * r.width()
        # Partie restante (thème : la ligne de position suit la couleur du texte) (grise) puis partie jouée (dégradé), toutes deux pré-dessinées
        p.drawPixmap(0, 0, self._rest_pm)
        p.save()
        p.setClipRect(QRectF(0, 0, x, self.height()))
        p.drawPixmap(0, 0, self._played_pm)
        p.restore()
        p.setPen(QPen(QColor(TEXT), 2))
        p.drawLine(QPointF(x, r.top() - 2), QPointF(x, r.bottom() + 2))
        if self._hover is not None and self._drag is None:
            hx = r.left() + self._hover * r.width()
            p.setPen(QPen(qc(TEXT, 90), 1))
            p.drawLine(QPointF(hx, r.top()), QPointF(hx, r.bottom()))
        p.end()

    def _ensure_cache(self, r: QRectF):
        key = (self.width(), self.height(), self.devicePixelRatioF(), id(self.peaks))
        if key == self._cache_key:
            return
        self._cache_key = key
        dpr = self.devicePixelRatioF()
        n = max(1, int(r.width() / 4))
        idx = (np.arange(n) * len(self.peaks) / n).astype(int)
        vals = self.peaks[idx]
        bw = r.width() / n
        g = QLinearGradient(r.topLeft(), r.topRight())
        g.setColorAt(0, QColor(ACCENT))
        g.setColorAt(1, QColor(ACCENT_2))
        pms = []
        for brush in (g, qc(MUTED, 90)):
            pm = QPixmap(int(self.width() * dpr), int(self.height() * dpr))
            pm.setDevicePixelRatio(dpr)
            pm.fill(Qt.transparent)
            q = QPainter(pm)
            q.setRenderHint(QPainter.Antialiasing)
            q.setPen(Qt.NoPen)
            q.setBrush(brush)
            for i, v in enumerate(vals):
                h = max(2.0, v * r.height())
                q.drawRoundedRect(QRectF(r.left() + i * bw + 0.5, r.center().y() - h / 2, bw - 1.5, h), 1.2, 1.2)
            q.end()
            pms.append(pm)
        self._played_pm, self._rest_pm = pms

    def _frac_at(self, x: float) -> float:
        r = QRectF(self.rect()).adjusted(52, 6, -52, -6)
        return float(max(0.0, min(1.0, (x - r.left()) / r.width())))

    def mousePressEvent(self, e):
        if self.peaks is not None:
            self._drag = self._frac_at(e.position().x())
            self.update()

    def mouseMoveEvent(self, e):
        f = self._frac_at(e.position().x())
        if self._drag is not None:
            self._drag = f
        self._hover = f
        self.update()

    def mouseReleaseEvent(self, e):
        if self._drag is not None:
            self.frac = self._drag
            self._drag = None
            self.seek.emit(self.frac)
            self.update()

    def leaveEvent(self, e):
        self._hover = None
        self.update()


class PresetCard(QAbstractButton):
    def __init__(self, icon: str, title: str, desc: str):
        super().__init__()
        self.icon, self.title, self.desc = icon, title, desc
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(66)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._hover = False

    def sizeHint(self):
        return QSize(230, 66)

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        on = self.isChecked()
        p.setBrush(QColor(PANEL_2) if not on else qc(ACCENT, 40))
        if on:
            g = QLinearGradient(r.topLeft(), r.topRight())
            g.setColorAt(0, QColor(ACCENT))
            g.setColorAt(1, QColor(ACCENT_2))
            p.setPen(QPen(QBrush(g), 2))
        else:
            p.setPen(QPen(qc(ACCENT if self._hover else BORDER), 1))
        p.drawRoundedRect(r, 12, 12)
        if not self.isEnabled():
            p.setOpacity(0.4)
        p.setFont(_font(18))
        p.setPen(QColor(TEXT))
        p.drawText(QRectF(r.left() + 12, r.top(), 40, r.height()), Qt.AlignVCenter | Qt.AlignLeft, self.icon)
        p.setFont(_font(10.5, QFont.Bold))
        p.drawText(QRectF(r.left() + 56, r.top() + 12, r.width() - 64, 20), Qt.AlignLeft, self.title)
        p.setFont(_font(8.5))
        p.setPen(QColor(MUTED))
        p.drawText(QRectF(r.left() + 56, r.top() + 33, r.width() - 64, 22), Qt.AlignLeft, self.desc)
        p.end()


class ABSwitch(QAbstractButton):
    """Interrupteur A (original) / B (amélioré), avec curseur animé. Coché = B."""

    def __init__(self, labels=("A · Original", "B · Amélioré")):
        super().__init__()
        self.labels = labels
        self.setCheckable(True)
        self.setChecked(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(270, 46)
        self._pos = 1.0
        self.anim = QVariantAnimation(self, duration=180)
        self.anim.valueChanged.connect(self._set_pos)
        self.toggled.connect(self._animate)

    def _set_pos(self, v):
        self._pos = float(v)
        self.update()

    def _animate(self, on):
        self.anim.stop()
        self.anim.setStartValue(self._pos)
        self.anim.setEndValue(1.0 if on else 0.0)
        self.anim.start()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if not self.isEnabled():
            p.setOpacity(0.4)
        p.setPen(QPen(qc(BORDER), 1))
        p.setBrush(QColor(PANEL_2))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        half = r.width() / 2
        knob = QRectF(r.left() + 3 + self._pos * (half - 3), r.top() + 3, half - 3, r.height() - 6)
        g = QLinearGradient(knob.topLeft(), knob.topRight())
        g.setColorAt(0, QColor(BORDER) if self._pos < 0.5 else QColor(ACCENT))
        g.setColorAt(1, QColor(MUTED) if self._pos < 0.5 else QColor(ACCENT_2))
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawRoundedRect(knob, knob.height() / 2, knob.height() / 2)
        p.setFont(_font(10, QFont.Bold))
        for i, txt in enumerate(self.labels):
            active = (i == 1) == (self._pos >= 0.5)
            p.setPen(QColor(ON_ACCENT) if active else QColor(MUTED))
            p.drawText(QRectF(r.left() + i * half, r.top(), half, r.height()), Qt.AlignCenter, txt)
        p.end()


class PlayButton(QAbstractButton):
    """Gros bouton lecture/pause rond, avec un anneau qui respire au rythme de la musique."""

    def __init__(self):
        super().__init__()
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(76, 76)
        self.playing = False
        self.level = 0.0

    def set_state(self, playing: bool, level: float = 0.0):
        self.playing = playing
        self.level = level
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            p.setOpacity(0.4)
        c = QPointF(self.width() / 2, self.height() / 2)
        ring = 30 + self.level * 7
        p.setPen(QPen(qc(ACCENT_2, int(50 + self.level * 150)), 2))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(c, ring, ring)
        g = QLinearGradient(c.x() - 28, c.y() - 28, c.x() + 28, c.y() + 28)
        g.setColorAt(0, QColor(ACCENT))
        g.setColorAt(1, QColor(ACCENT_2))
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawEllipse(c, 27, 27)
        p.setBrush(QColor(ON_ACCENT))
        if self.playing:
            p.drawRoundedRect(QRectF(c.x() - 9, c.y() - 10, 6, 20), 2, 2)
            p.drawRoundedRect(QRectF(c.x() + 3, c.y() - 10, 6, 20), 2, 2)
        else:
            tri = QPolygonF([QPointF(c.x() - 6, c.y() - 11), QPointF(c.x() - 6, c.y() + 11),
                             QPointF(c.x() + 11, c.y())])
            p.drawPolygon(tri)
        p.end()
