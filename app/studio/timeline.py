"""Ligne de temps multipiste : affichage et édition à la souris.

- Glisser un morceau : le déplacer (aimanté aux autres morceaux et à la tête de lecture ;
  Maj = sans aimant). Le glisser sur une autre piste pour l'y déplacer.
- Glisser un bord : raccourcir / rallonger. Poignées rondes en haut : fondus.
- Règle du haut : cliquer = se placer ; glisser = sélectionner une plage.
- Molette = défiler ; Ctrl + molette = zoom ; Maj + molette = pistes.
"""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QInputDialog, QMenu, QWidget

from ..theme import ACCENT, ACCENT_2, BG, BORDER, MUTED, PANEL, PANEL_2, TEXT, qc
from .model import PEAK_LEVELS, SR, Project, db
from .voice import FX_DEFAULT

MIME_SOUND = "application/x-ameliorateur-son"


def fmt_time(samples: float, precise=False) -> str:
    s = max(0.0, samples / SR)
    if precise:
        return f"{int(s // 60)}:{s % 60:04.1f}"
    return f"{int(s // 60)}:{int(s % 60):02d}"


def _font(size, bold=False):
    f = QFont("Segoe UI Variable Text")
    f.setPointSizeF(size)
    f.setBold(bold)
    return f


class Timeline(QWidget):
    HEAD, RULER, ROW = 210, 34, 86

    seek_requested = Signal(int)
    selection_changed = Signal()
    edited = Signal()
    dropped_sound = Signal(str, object, int)       # nom, id de piste (None = nouvelle), position
    dropped_files = Signal(list, object, int)
    track_menu_voice = Signal(int)                  # ouvrir les effets de voix de cette piste
    view_changed = Signal()

    def __init__(self, project: Project):
        super().__init__()
        self.project = project
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumHeight(200)
        self.pps = 40.0          # pixels par seconde (zoom)
        self.offset = 0.0        # secondes affichées au bord gauche
        self.voff = 0            # défilement vertical (px)
        self.playhead = 0
        self.sel_clip = None
        self.sel_track = None
        self.range = None        # (début, fin) en échantillons
        self.meters: dict[int, float] = {}
        self.recording_track = None
        self._drag = None
        self._drop = None
        self._hit = {}           # zones cliquables des en-têtes

    # ================================================================ géométrie
    def x_of(self, samples) -> float:
        return self.HEAD + (samples / SR - self.offset) * self.pps

    def t_of(self, x) -> int:
        return int(max(0.0, (self.offset + (x - self.HEAD) / self.pps) * SR))

    def row_top(self, i) -> float:
        return self.RULER + i * self.ROW - self.voff

    def row_at(self, y):
        if y < self.RULER:
            return None
        i = int((y + self.voff - self.RULER) // self.ROW)
        return i if i >= 0 else None

    def content_height(self):
        return self.RULER + (len(self.project.tracks) + 1) * self.ROW

    def visible_seconds(self):
        return (self.width() - self.HEAD) / self.pps

    def total_seconds(self):
        return max(self.project.duration() / SR + 30, self.visible_seconds())

    def set_zoom(self, pps, anchor_x=None):
        anchor_x = anchor_x if anchor_x is not None else self.HEAD + (self.width() - self.HEAD) / 2
        t = self.offset + (anchor_x - self.HEAD) / self.pps
        self.pps = float(np.clip(pps, 4, 600))
        self.offset = max(0.0, t - (anchor_x - self.HEAD) / self.pps)
        self.view_changed.emit()
        self.update()

    def zoom_to_fit(self):
        dur = self.project.duration() / SR
        if dur > 0:
            self.pps = float(np.clip((self.width() - self.HEAD - 40) / dur, 4, 600))
            self.offset = 0.0
            self.view_changed.emit()
            self.update()

    def follow(self, samples):
        """Fait défiler la vue pour garder la tête de lecture visible."""
        x = self.x_of(samples)
        if x > self.width() - 40 or x < self.HEAD:
            self.offset = max(0.0, samples / SR - 0.1 * self.visible_seconds())
            self.view_changed.emit()

    def clip_rect(self, row, clip) -> QRectF:
        top = self.row_top(row)
        x0, x1 = self.x_of(clip.pos), self.x_of(clip.end)
        return QRectF(x0, top + 6, max(2.0, x1 - x0), self.ROW - 12)

    # ================================================================ dessin
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        W, H = self.width(), self.height()
        p.fillRect(self.rect(), QColor(PANEL))
        pr = self.project
        self._hit = {}

        # pistes
        p.save()
        p.setClipRect(QRectF(0, self.RULER, W, H - self.RULER))
        for i, t in enumerate(pr.tracks):
            top = self.row_top(i)
            if top > H or top + self.ROW < self.RULER:
                continue
            lane = QRectF(self.HEAD, top, W - self.HEAD, self.ROW)
            p.fillRect(lane, qc(BG, 120) if i % 2 else qc(BG, 60))
            if t.id == self.sel_track:
                p.fillRect(lane, qc(ACCENT, 18))
            self._paint_header(p, i, t, top)
            p.save()
            p.setClipRect(QRectF(self.HEAD, max(top, self.RULER), W - self.HEAD, self.ROW))
            for c in sorted(t.clips, key=lambda c: c.id == self.sel_clip):
                self._paint_clip(p, i, t, c)
            if t.auto_on or t.auto:
                self._paint_auto(p, i, t)
            p.restore()
            p.setPen(QPen(qc(BORDER), 1))
            p.drawLine(QPointF(0, top + self.ROW), QPointF(W, top + self.ROW))

        # zone « nouvelle piste »
        top = self.row_top(len(pr.tracks))
        if top < H:
            z = QRectF(8, top + 8, W - 16, self.ROW - 16)
            hot = self._drop is not None and self._drop[0] is None
            p.setPen(QPen(qc(ACCENT_2 if hot else MUTED, 200 if hot else 90), 1.5, Qt.DashLine))
            p.setBrush(qc(ACCENT_2, 25) if hot else Qt.NoBrush)
            p.drawRoundedRect(z, 12, 12)
            p.setPen(qc(MUTED))
            p.setFont(_font(10))
            p.drawText(z, Qt.AlignCenter, "＋  Nouvelle piste  ·  déposez un fichier ou un son ici, ou cliquez")
            self._hit["new_track"] = z
        p.restore()

        # plage sélectionnée
        if self.range:
            a, b = self.x_of(self.range[0]), self.x_of(self.range[1])
            p.fillRect(QRectF(max(a, self.HEAD), self.RULER, max(0, b - max(a, self.HEAD)), H), qc(ACCENT_2, 28))
            p.setPen(QPen(qc(ACCENT_2, 200), 1))
            for x in (a, b):
                if x >= self.HEAD:
                    p.drawLine(QPointF(x, 0), QPointF(x, H))

        self._paint_ruler(p, W)

        # aide quand le projet est vide
        if pr.is_empty():
            r = QRectF(self.HEAD, self.RULER, W - self.HEAD, max(self.ROW * 2, H - self.RULER - self.ROW))
            p.setPen(QColor(TEXT))
            p.setFont(_font(13, True))
            p.drawText(r.adjusted(0, -20, 0, -20), Qt.AlignCenter, "Glissez ici vos fichiers audio")
            p.setPen(QColor(MUTED))
            p.setFont(_font(10))
            p.drawText(r.adjusted(0, 30, 0, 30), Qt.AlignCenter,
                       "ou un son de la bibliothèque à gauche  ·  ou cliquez sur 📂 Importer  ·  ou ⏺ pour vous enregistrer")

        # aperçu du dépôt
        if self._drop is not None and self._drop[2]:
            row = len(pr.tracks) if self._drop[0] is None else next(
                (i for i, t in enumerate(pr.tracks) if t.id == self._drop[0]), 0)
            x = self.x_of(self._drop[1])
            w = max(30.0, self._drop[2] / SR * self.pps)
            top = self.row_top(row)
            p.setPen(QPen(qc(ACCENT_2), 1.5, Qt.DashLine))
            p.setBrush(qc(ACCENT_2, 40))
            p.drawRoundedRect(QRectF(x, top + 6, w, self.ROW - 12), 8, 8)

        # tête de lecture
        x = self.x_of(self.playhead)
        if x >= self.HEAD:
            col = QColor("#ef4444") if self.recording_track is not None else QColor(TEXT)
            p.setPen(QPen(col, 2))
            p.drawLine(QPointF(x, self.RULER - 6), QPointF(x, H))
            p.setBrush(col)
            p.setPen(Qt.NoPen)
            p.drawPolygon(QPolygonF([QPointF(x - 7, self.RULER - 14), QPointF(x + 7, self.RULER - 14),
                                     QPointF(x, self.RULER - 4)]))
        p.end()

    def _paint_ruler(self, p, W):
        p.fillRect(QRectF(0, 0, W, self.RULER), QColor(PANEL_2))
        p.setPen(QPen(qc(BORDER), 1))
        p.drawLine(QPointF(0, self.RULER), QPointF(W, self.RULER))
        p.setFont(_font(8.5))
        beat = self.project.beat_len() / SR if self.project.bpm > 0 else 0
        if beat:
            # grille de tempo : mesures (4 temps) numérotées, temps marqués
            per = beat if beat * self.pps >= 14 else beat * 4
            k = int(np.floor(self.offset / per))
            while True:
                t = k * per
                x = self.HEAD + (t - self.offset) * self.pps
                if x > W:
                    break
                if x >= self.HEAD - 1:
                    bar = abs((t / beat) % 4) < 1e-6 or per > beat
                    p.setPen(QPen(qc(ACCENT_2 if bar else MUTED, 170 if bar else 90), 1))
                    p.drawLine(QPointF(x, self.RULER - (12 if bar else 6)), QPointF(x, self.RULER))
                    if bar and (per > beat or (beat * 4 * self.pps) >= 34):
                        p.setPen(qc(TEXT))
                        p.drawText(QRectF(x + 4, 4, 60, 16), Qt.AlignLeft, str(int(round(t / beat)) // 4 + 1))
                    p.setPen(QPen(qc(ACCENT_2 if bar else BORDER, 70 if bar else 45), 1))
                    p.drawLine(QPointF(x, self.RULER), QPointF(x, self.height()))
                k += 1
            p.fillRect(QRectF(0, 0, self.HEAD, self.RULER), QColor(PANEL_2))
            p.setPen(qc(MUTED))
            p.setFont(_font(8.5, True))
            p.drawText(QRectF(14, 0, self.HEAD, self.RULER), Qt.AlignVCenter,
                       f"PISTES  ·  ♩ {self.project.bpm:.0f}  ·  MESURES")
            return
        steps = [0.1, 0.25, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300]
        step = next((s for s in steps if s * self.pps >= 80), 600)
        t = np.floor(self.offset / step) * step
        while True:
            x = self.HEAD + (t - self.offset) * self.pps
            if x > W:
                break
            if x >= self.HEAD - 1:
                p.setPen(QPen(qc(MUTED, 150), 1))
                p.drawLine(QPointF(x, self.RULER - 10), QPointF(x, self.RULER))
                p.setPen(qc(MUTED))
                lab = fmt_time(t * SR, precise=step < 1)
                p.drawText(QRectF(x + 4, 4, 80, 16), Qt.AlignLeft, lab)
                p.setPen(QPen(qc(BORDER, 90), 1))
                p.drawLine(QPointF(x, self.RULER), QPointF(x, self.height()))
            t += step
        p.fillRect(QRectF(0, 0, self.HEAD, self.RULER), QColor(PANEL_2))
        p.setPen(qc(MUTED))
        p.setFont(_font(8.5, True))
        p.drawText(QRectF(14, 0, self.HEAD, self.RULER), Qt.AlignVCenter, "PISTES")

    def _paint_header(self, p, i, t, top):
        h = QRectF(0, top, self.HEAD, self.ROW)
        p.fillRect(h, QColor(PANEL_2))
        p.fillRect(QRectF(0, top, 5, self.ROW), QColor(t.color))
        p.setPen(QColor(TEXT))
        p.setFont(_font(10, True))
        name = t.name if len(t.name) < 20 else t.name[:19] + "…"
        p.drawText(QRectF(14, top + 8, self.HEAD - 60, 20), Qt.AlignLeft | Qt.AlignVCenter, name)
        if t.fx != FX_DEFAULT:
            p.setFont(_font(9))
            p.drawText(QRectF(self.HEAD - 44, top + 8, 30, 20), Qt.AlignRight, "🎤")
        # M / S / A (automatisation)
        for k, (lab, on, col, key) in enumerate((("M", t.mute, "#f59e0b", "mute"), ("S", t.solo, "#22c55e", "solo"),
                                                 ("A", t.auto_on, "#facc15", "auto"))):
            r = QRectF(14 + k * 30, top + 34, 26, 22)
            p.setPen(QPen(qc(col if on else BORDER), 1))
            p.setBrush(qc(col, 200) if on else QColor(PANEL))
            p.drawRoundedRect(r, 6, 6)
            p.setPen(QColor("white") if on else QColor(MUTED if key != "auto" or not t.auto else "#facc15"))
            p.setFont(_font(8.5, True))
            p.drawText(r, Qt.AlignCenter, lab)
            self._hit[(key, t.id)] = r
        # volume
        vr = QRectF(108, top + 40, self.HEAD - 124, 10)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(BORDER))
        p.drawRoundedRect(vr, 5, 5)
        frac = (t.gain_db + 24) / 30
        g = QLinearGradient(vr.topLeft(), vr.topRight())
        g.setColorAt(0, QColor(ACCENT))
        g.setColorAt(1, QColor(ACCENT_2))
        p.setBrush(g)
        p.drawRoundedRect(QRectF(vr.left(), vr.top(), vr.width() * frac, vr.height()), 5, 5)
        p.setBrush(QColor("white"))
        p.drawEllipse(QPointF(vr.left() + vr.width() * frac, vr.center().y()), 7, 7)
        self._hit[("vol", t.id)] = vr
        p.setPen(qc(MUTED))
        p.setFont(_font(8))
        p.drawText(QRectF(108, top + 56, self.HEAD - 124, 16), Qt.AlignLeft, f"{t.gain_db:+.1f} dB")
        # niveau (animé)
        lvl = self.meters.get(t.id, 0.0)
        if lvl > 1e-5:
            frac = min(1.0, max(0.0, (20 * np.log10(lvl) + 50) / 44))
            mr = QRectF(self.HEAD - 10, top + self.ROW - 8 - (self.ROW - 16) * frac, 4, (self.ROW - 16) * frac)
            p.setBrush(QColor("#22c55e") if frac < 0.85 else QColor("#f59e0b"))
            p.drawRoundedRect(mr, 2, 2)
        if self.recording_track == t.id:
            p.setBrush(QColor("#ef4444"))
            p.drawEllipse(QPointF(self.HEAD - 30, top + 18), 6, 6)

    # ---------------------------------------------------------------- automatisation du volume
    AUTO_MAX, AUTO_MIN = 6.0, -40.0

    def auto_y(self, row, d):
        top = self.row_top(row)
        frac = (self.AUTO_MAX - d) / (self.AUTO_MAX - self.AUTO_MIN)
        return top + 8 + frac * (self.ROW - 16)

    def auto_db(self, row, y):
        top = self.row_top(row)
        frac = (y - top - 8) / (self.ROW - 16)
        return float(np.clip(self.AUTO_MAX - frac * (self.AUTO_MAX - self.AUTO_MIN), self.AUTO_MIN, self.AUTO_MAX))

    def _paint_auto(self, p, row, t):
        """Courbe jaune : volume relatif de la piste dans le temps (0 dB = inchangé)."""
        edit = t.auto_on
        col = QColor("#facc15")
        col.setAlpha(255 if edit else 110)
        pts = sorted(t.auto)
        W = self.width()
        if not pts:
            y = self.auto_y(row, 0.0)
            p.setPen(QPen(col, 1.5, Qt.DashLine))
            p.drawLine(QPointF(self.HEAD, y), QPointF(W, y))
            return
        path_pts = [QPointF(self.HEAD, self.auto_y(row, pts[0][1]))]
        path_pts += [QPointF(self.x_of(s), self.auto_y(row, d)) for s, d in pts]
        path_pts.append(QPointF(W, self.auto_y(row, pts[-1][1])))
        p.setPen(QPen(col, 2))
        p.drawPolyline(QPolygonF(path_pts))
        if edit:
            p.setBrush(col)
            p.setPen(QPen(QColor(BG), 1.5))
            for s, d in pts:
                p.drawEllipse(QPointF(self.x_of(s), self.auto_y(row, d)), 5, 5)

    def _auto_point_at(self, row, t, pos):
        for i, (s, d) in enumerate(sorted(t.auto)):
            if abs(self.x_of(s) - pos.x()) < 8 and abs(self.auto_y(row, d) - pos.y()) < 8:
                return sorted(t.auto)[i]
        return None

    def _paint_clip(self, p, row, t, c):
        r = self.clip_rect(row, c)
        if r.right() < self.HEAD or r.left() > self.width():
            return
        col = QColor(t.color)
        sel = c.id == self.sel_clip
        p.setPen(QPen(QColor(TEXT) if sel else col.darker(110), 2 if sel else 1))
        p.setBrush(qc(t.color, 70 if not sel else 95))
        p.drawRoundedRect(r, 8, 8)
        # forme d'onde
        src = self.project.sources.get(c.source)
        if src is not None:
            x0, x1 = max(r.left(), self.HEAD), min(r.right(), self.width())
            if x1 - x0 > 2:
                xs = np.arange(x0, x1, 2.0)
                t_s = (self.offset + (xs - self.HEAD) / self.pps) * SR
                rel = t_s - c.pos
                spp = SR / self.pps * 2
                step = next((s for s in reversed(PEAK_LEVELS) if s <= spp), PEAK_LEVELS[0])
                peaks = src.peaks[step]
                idx = np.clip(((c.start + rel) / step).astype(int), 0, len(peaks) - 1)
                env = np.ones_like(rel)
                if c.fade_in:
                    env *= np.clip(rel / c.fade_in, 0, 1)
                if c.fade_out:
                    env *= np.clip((c.length - rel) / c.fade_out, 0, 1)
                amp = np.minimum(1.0, peaks[idx] * db(c.gain_db) * env)
                cy, hh = r.center().y() + 6, (r.height() - 22) / 2
                p.setPen(QPen(col.lighter(130), 1.6))
                pts = []
                for x, a in zip(xs, amp):
                    pts.append(QPointF(x, cy - a * hh))
                    pts.append(QPointF(x, cy + a * hh + 0.5))
                p.drawLines(pts)
        # fondus
        p.setPen(QPen(qc(TEXT, 160), 1))
        if c.fade_in:
            fx = r.left() + c.fade_in / SR * self.pps
            p.drawLine(QPointF(r.left(), r.bottom()), QPointF(fx, r.top() + 2))
        if c.fade_out:
            fx = r.right() - c.fade_out / SR * self.pps
            p.drawLine(QPointF(fx, r.top() + 2), QPointF(r.right(), r.bottom()))
        if sel:
            p.setBrush(QColor(TEXT))
            p.setPen(Qt.NoPen)
            for hx in (r.left() + c.fade_in / SR * self.pps, r.right() - c.fade_out / SR * self.pps):
                p.drawEllipse(QPointF(hx, r.top() + 2), 5, 5)
        # titre
        p.setPen(QColor(TEXT))
        p.setFont(_font(8.5, True))
        label = c.name + (f"  ({c.gain_db:+.1f} dB)" if abs(c.gain_db) > 0.05 else "")
        p.drawText(QRectF(max(r.left(), self.HEAD) + 8, r.top() + 2, max(10, r.width() - 12), 16),
                   Qt.AlignLeft | Qt.AlignVCenter, label)

    # ================================================================ souris
    def _clip_at(self, pos):
        row = self.row_at(pos.y())
        if row is None or row >= len(self.project.tracks) or pos.x() < self.HEAD:
            return None, None, None
        t = self.project.tracks[row]
        for c in sorted(t.clips, key=lambda c: c.id != self.sel_clip):
            if self.clip_rect(row, c).adjusted(-3, 0, 3, 0).contains(pos):
                return row, t, c
        return row, t, None

    def _zone(self, row, c, pos):
        r = self.clip_rect(row, c)
        if c.id == self.sel_clip and pos.y() < r.top() + 12:
            if abs(pos.x() - (r.left() + c.fade_in / SR * self.pps)) < 9:
                return "fade_in"
            if abs(pos.x() - (r.right() - c.fade_out / SR * self.pps)) < 9:
                return "fade_out"
        if pos.x() - r.left() < 8:
            return "trim_l"
        if r.right() - pos.x() < 8:
            return "trim_r"
        return "move"

    def _snap(self, t, exclude=None, shift=False):
        if shift:
            return t
        cands = [0, self.playhead] + [v for tr in self.project.tracks for c in tr.clips if c.id != exclude
                                      for v in (c.pos, c.end)]
        if self.range:
            cands += list(self.range)
        bl = self.project.beat_len()
        if bl and self.project.snap_beats:
            # aimant sur le temps le plus proche (et sur la double-croche si on est très zoomé)
            unit = bl / 4 if bl / 4 / SR * self.pps >= 12 else bl
            cands.append(round(t / unit) * unit)
            tol = max(8 / self.pps * SR, unit / 2.01) if bl / SR * self.pps >= 12 else 8 / self.pps * SR
            best = min(cands, key=lambda v: abs(v - t))
            return int(best) if abs(best - t) <= tol else t
        tol = 8 / self.pps * SR
        best = min(cands, key=lambda v: abs(v - t))
        return best if abs(best - t) <= tol else t

    def mousePressEvent(self, e):
        pos = e.position()
        self.setFocus()
        if e.button() == Qt.RightButton:
            return self._context(e)
        if pos.y() < self.RULER:
            self._drag = {"kind": "ruler", "x": pos.x(), "t": self.t_of(pos.x())}
            if pos.x() >= self.HEAD:
                self.seek_requested.emit(self._drag["t"])
            return
        if "new_track" in self._hit and self._hit["new_track"].contains(pos):
            self.project.add_track()
            self.sel_track = self.project.tracks[-1].id
            self.edited.emit()
            self.update()
            return
        if pos.x() < self.HEAD:
            for key, r in self._hit.items():
                if isinstance(key, tuple) and r.adjusted(-2, -6, 2, 6).contains(pos):
                    kind, tid = key
                    t = self.project.track(tid)
                    if kind == "mute":
                        t.mute = not t.mute
                    elif kind == "solo":
                        t.solo = not t.solo
                    elif kind == "auto":
                        t.auto_on = not t.auto_on
                        self.selection_changed.emit()
                    elif kind == "vol":
                        self.project.checkpoint()
                        self._drag = {"kind": "vol", "track": tid, "rect": r}
                        self._set_vol(pos.x())
                    self.sel_track = tid
                    self.selection_changed.emit()
                    self.update()
                    return
            row = self.row_at(pos.y())
            if row is not None and row < len(self.project.tracks):
                self.sel_track = self.project.tracks[row].id
                self.selection_changed.emit()
                self.update()
            return
        row, t, c = self._clip_at(pos)
        if t is not None and t.auto_on:
            # piste en mode automatisation : la souris modifie la courbe de volume, pas les morceaux
            self.sel_track = t.id
            pt = self._auto_point_at(row, t, pos)
            if e.button() == Qt.RightButton or (pt is not None and e.modifiers() & Qt.AltModifier):
                if pt is not None:
                    self.project.checkpoint()
                    t.auto.remove(pt)
                    self.project._changed()
                    self.edited.emit()
                self.update()
                return
            self.project.checkpoint()
            if pt is None:
                pt = (self.t_of(pos.x()), round(self.auto_db(row, pos.y()), 1))
                t.auto.append(pt)
                self.project._changed()
            self._drag = {"kind": "auto", "track": t.id, "row": row, "pt": pt, "done": True}
            self.update()
            return
        if t is not None:
            self.sel_track = t.id
        if c is None:
            self.sel_clip = None
            self.selection_changed.emit()
            self.seek_requested.emit(self.t_of(pos.x()))
            self.update()
            return
        self.sel_clip = c.id
        self.selection_changed.emit()
        zone = self._zone(row, c, pos)
        self._drag = {"kind": zone, "clip": c.id, "grab": self.t_of(pos.x()) - c.pos, "done": False}
        self.setCursor(Qt.ClosedHandCursor if zone == "move" else Qt.SizeHorCursor)
        self.update()

    def _set_vol(self, x):
        d = self._drag
        r = d["rect"]
        frac = min(1.0, max(0.0, (x - r.left()) / r.width()))
        t = self.project.track(d["track"])
        if t:
            t.gain_db = round(-24 + 30 * frac, 1)
            self.project._changed()

    def mouseMoveEvent(self, e):
        pos = e.position()
        d = self._drag
        shift = bool(e.modifiers() & Qt.ShiftModifier)
        if d is None:
            row, t, c = self._clip_at(pos)
            if c is not None:
                z = self._zone(row, c, pos)
                self.setCursor(Qt.OpenHandCursor if z == "move" else Qt.SizeHorCursor)
            elif pos.x() < self.HEAD and any(isinstance(k, tuple) and r.contains(pos) for k, r in self._hit.items()):
                self.setCursor(Qt.PointingHandCursor)
            else:
                self.setCursor(Qt.ArrowCursor)
            return
        kind = d["kind"]
        if kind == "ruler":
            if abs(pos.x() - d["x"]) > 4:
                a, b = d["t"], self.t_of(pos.x())
                self.range = (min(a, b), max(a, b))
                self.selection_changed.emit()
            self.update()
            return
        if kind == "vol":
            self._set_vol(pos.x())
            self.update()
            return
        if kind == "auto":
            t = self.project.track(d["track"])
            if t is not None and d["pt"] in t.auto:
                new = (self._snap(self.t_of(pos.x()), shift=shift), round(self.auto_db(d["row"], pos.y()), 1))
                t.auto[t.auto.index(d["pt"])] = new
                d["pt"] = new
                self.project._changed()
            self.update()
            return
        if not d["done"]:
            self.project.checkpoint()
            d["done"] = True
        t_now = self.t_of(pos.x())
        cid = d["clip"]
        if kind == "move":
            raw = t_now - d["grab"]
            _, c = self.project.find_clip(cid)
            by_start = self._snap(raw, cid, shift)                       # aimanter le début…
            by_end = self._snap(raw + c.length, cid, shift) - c.length   # …ou la fin du morceau
            new_pos = by_start if by_start != raw or by_end == raw else by_end
            row = self.row_at(pos.y())
            tid = self.project.tracks[row].id if row is not None and row < len(self.project.tracks) else None
            self.project.move_clip(cid, new_pos, tid)
            if tid:
                self.sel_track = tid
        elif kind == "trim_l":
            self.project.trim_clip(cid, "left", self._snap(t_now, cid, shift))
        elif kind == "trim_r":
            self.project.trim_clip(cid, "right", self._snap(t_now, cid, shift))
        elif kind == "fade_in":
            _, c = self.project.find_clip(cid)
            self.project.set_fade(cid, "in", t_now - c.pos)
        elif kind == "fade_out":
            _, c = self.project.find_clip(cid)
            self.project.set_fade(cid, "out", c.end - t_now)
        self.update()

    def mouseReleaseEvent(self, e):
        d = self._drag
        self._drag = None
        self.setCursor(Qt.ArrowCursor)
        if d and (d.get("done") or d["kind"] == "vol"):
            self.edited.emit()
        self.update()

    def mouseDoubleClickEvent(self, e):
        pos = e.position()
        if pos.x() < self.HEAD:
            row = self.row_at(pos.y())
            if row is not None and row < len(self.project.tracks):
                self._rename(self.project.tracks[row])

    def _rename(self, t):
        name, ok = QInputDialog.getText(self, "Renommer la piste", "Nom :", text=t.name)
        if ok and name.strip():
            self.project.checkpoint()
            t.name = name.strip()
            self.project._changed()
            self.edited.emit()
            self.update()

    def wheelEvent(self, e):
        dy = e.angleDelta().y() or e.angleDelta().x()
        if e.modifiers() & Qt.ControlModifier:
            self.set_zoom(self.pps * (1.25 if dy > 0 else 0.8), e.position().x())
        elif e.modifiers() & Qt.ShiftModifier:
            maxv = max(0, self.content_height() - self.height())
            self.voff = int(np.clip(self.voff - dy / 2, 0, maxv))
            self.update()
        else:
            self.offset = max(0.0, self.offset - dy / 120 * self.visible_seconds() * 0.1)
            self.view_changed.emit()
            self.update()
        e.accept()

    def _context(self, e):
        pos = e.position()
        gp = e.globalPosition().toPoint()
        row = self.row_at(pos.y())
        if pos.x() >= self.HEAD and row is not None and row < len(self.project.tracks):
            t = self.project.tracks[row]
            if t.auto_on:
                # clic droit sur un point de la courbe : le supprimer
                pt = self._auto_point_at(row, t, pos)
                if pt is not None:
                    self.project.checkpoint()
                    t.auto.remove(pt)
                    self.project._changed()
                    self.edited.emit()
                    self.update()
                return
        m = QMenu(self)
        if pos.x() < self.HEAD:
            row = self.row_at(pos.y())
            if row is None or row >= len(self.project.tracks):
                return
            t = self.project.tracks[row]
            self.sel_track = t.id
            self.selection_changed.emit()
            m.addAction("🎤  Effets de voix et autotune…", lambda: self.track_menu_voice.emit(t.id))
            m.addAction("✏  Renommer", lambda: self._rename(t))
            if row + 1 < len(self.project.tracks):
                m.addAction("🔗  Fusionner avec la piste suivante",
                            lambda: self._emit_merge([t.id, self.project.tracks[row + 1].id]))
            m.addSeparator()
            m.addAction("🗑  Supprimer la piste", lambda: (self.project.delete_track(t.id), self.edited.emit()))
            m.exec(gp)
            return
        row, t, c = self._clip_at(pos)
        if c is None:
            return
        self.sel_clip, self.sel_track = c.id, t.id
        self.selection_changed.emit()
        self.update()
        at = self.t_of(pos.x())
        m.addAction("✂  Couper ici", lambda: (self.project.split_clip(c.id, at), self.edited.emit()))
        m.addAction("⧉  Dupliquer", lambda: (self.project.duplicate_clip(c.id), self.edited.emit()))
        m.addAction("📈  Normaliser le volume", lambda: (self.project.normalize_clip(c.id), self.edited.emit()))
        gm = m.addMenu("🔊  Volume du morceau")
        for v in (-6, -3, 0, 3, 6):
            gm.addAction(f"{v:+d} dB", lambda v=v: self._clip_gain(c.id, v))
        m.addAction("〰  Fondus doux (début et fin)", lambda: self._soft_fades(c.id))
        m.addAction("⏱  Tempo / hauteur…", lambda: self.stretch_requested.emit(c.id))
        m.addAction("✨  Restauration IA (son de MP3)", lambda: self.restore_requested.emit(c.id))
        m.addSeparator()
        m.addAction("🗑  Supprimer", lambda: (self.project.delete_clip(c.id), self.edited.emit()))
        m.exec(gp)

    merge_requested = Signal(list)
    stretch_requested = Signal(int)
    restore_requested = Signal(int)

    def _emit_merge(self, ids):
        self.merge_requested.emit(ids)

    def _clip_gain(self, cid, v):
        self.project.checkpoint()
        self.project.set_clip_gain(cid, v)
        self.edited.emit()

    def _soft_fades(self, cid):
        self.project.checkpoint()
        _, c = self.project.find_clip(cid)
        f = min(int(0.5 * SR), c.length // 4)
        self.project.set_fade(cid, "in", f)
        self.project.set_fade(cid, "out", f)
        self.edited.emit()

    # ================================================================ glisser-déposer
    def _drop_target(self, pos, length=0):
        row = self.row_at(pos.y())
        tid = self.project.tracks[row].id if row is not None and row < len(self.project.tracks) else None
        t = self._snap(self.t_of(pos.x()))
        return (tid, t, length)

    def dragEnterEvent(self, e):
        md = e.mimeData()
        if md.hasFormat(MIME_SOUND) or md.hasUrls():
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        md = e.mimeData()
        length = 0
        if md.hasFormat(MIME_SOUND):
            from . import sounds
            length = sounds.get(bytes(md.data(MIME_SOUND)).decode()).shape[1]
        else:
            length = int(3 * SR)
        self._drop = self._drop_target(e.position(), length)
        e.acceptProposedAction()
        self.update()

    def dragLeaveEvent(self, e):
        self._drop = None
        self.update()

    def dropEvent(self, e):
        md = e.mimeData()
        tid, t, _ = self._drop_target(e.position())
        self._drop = None
        if md.hasFormat(MIME_SOUND):
            self.dropped_sound.emit(bytes(md.data(MIME_SOUND)).decode(), tid, t)
        elif md.hasUrls():
            paths = [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
            if paths:
                self.dropped_files.emit(paths, tid, t)
        e.acceptProposedAction()
        self.update()
