"""Grille de batterie et piano-roll, animés par la tête de lecture."""
from __future__ import annotations

import time

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from ..theme import ACCENT, ACCENT_2, BG, BORDER, MUTED, ON_BRIGHT, PANEL, PANEL_2, TEXT, qc
from .compose import DRUM_ROWS, NOTE_NAMES, STEPS, Pattern, snap_to_scale

DRUM_COLORS = ["#fb923c", "#f472b6", "#facc15", "#22d3ee", "#38bdf8", "#a78bfa", "#4ade80", "#e879f9"]


def _font(size, bold=False):
    f = QFont("Segoe UI Variable Text")
    f.setPointSizeF(size)
    f.setBold(bold)
    return f


class DrumGrid(QWidget):
    """Clic = poser / retirer un coup ; clic droit = accent (coup fort) ; glisser = peindre."""
    changed = Signal()
    editing = Signal()             # juste avant une modification (pour pouvoir l'annuler)
    preview = Signal(str)          # rangée cliquée sur son nom : écouter le son
    LABEL = 150

    def __init__(self, pattern: Pattern):
        super().__init__()
        self.pattern = pattern
        self.play_step = -1.0
        self.flash = {}            # (rangée, pas) -> instant de la dernière frappe (animation)
        self._paint_val = None
        self._last_cell = None
        self.setMinimumHeight(len(DRUM_ROWS) * 30 + 30)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMouseTracking(True)

    def _geom(self):
        n = self.pattern.steps
        top = 26
        rh = max(26.0, (self.height() - top - 4) / len(DRUM_ROWS))
        cw = (self.width() - self.LABEL - 8) / n
        return top, rh, cw

    def cell_rect(self, r, s) -> QRectF:
        top, rh, cw = self._geom()
        return QRectF(self.LABEL + s * cw + 1.5, top + r * rh + 2, cw - 3, rh - 4)

    def set_play_step(self, step: float):
        old = int(self.play_step)
        self.play_step = step
        cur = int(step)
        if cur != old and cur >= 0:
            now = time.perf_counter()
            for r, (key, _, _) in enumerate(DRUM_ROWS):
                if self.pattern.drums[key][cur % self.pattern.steps]:
                    self.flash[(r, cur)] = now
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(PANEL))
        top, rh, cw = self._geom()
        n = self.pattern.steps
        now = time.perf_counter()
        # numéros de temps
        p.setFont(_font(8.5, True))
        for s in range(0, n, 4):
            x = self.LABEL + s * cw
            p.setPen(qc(TEXT if s % STEPS == 0 else MUTED))
            p.drawText(QRectF(x + 3, 2, cw * 4, 20), Qt.AlignLeft | Qt.AlignVCenter,
                       f"{s // STEPS + 1}.{(s % STEPS) // 4 + 1}")
        cur = int(self.play_step) if self.play_step >= 0 else -1
        for r, (key, label, _) in enumerate(DRUM_ROWS):
            y = top + r * rh
            col = DRUM_COLORS[r % len(DRUM_COLORS)]
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(col))
            p.drawRoundedRect(QRectF(8, y + rh / 2 - 5, 10, 10), 3, 3)
            p.setPen(QColor(TEXT))
            p.setFont(_font(9.5, True))
            p.drawText(QRectF(26, y, self.LABEL - 30, rh), Qt.AlignVCenter | Qt.AlignLeft, label)
            hits = self.pattern.drums[key]
            for s in range(n):
                cr = self.cell_rect(r, s)
                v = int(hits[s])
                beat_group = (s // 4) % 2 == 0
                if v:
                    c = QColor(col)
                    if v == 1:
                        c.setAlpha(170)
                    p.setBrush(c)
                    p.setPen(QPen(QColor(TEXT), 1.5) if v == 2 else Qt.NoPen)
                else:
                    p.setBrush(qc(PANEL_2 if beat_group else BG, 255))
                    p.setPen(QPen(qc(BORDER), 1))
                p.drawRoundedRect(cr, 5, 5)
                t0 = self.flash.get((r, s))
                if t0 is not None:
                    a = 1 - (now - t0) / 0.35
                    if a > 0:
                        p.setPen(Qt.NoPen)
                        p.setBrush(qc(TEXT, int(150 * a)))
                        p.drawRoundedRect(cr.adjusted(-2 * a, -2 * a, 2 * a, 2 * a), 6, 6)
                    else:
                        del self.flash[(r, s)]
        if cur >= 0:
            x = self.LABEL + (self.play_step % n) * cw
            p.fillRect(QRectF(self.LABEL + cur * cw, top - 2, cw, len(DRUM_ROWS) * rh + 2), qc(ACCENT_2, 35))
            p.setPen(QPen(QColor(TEXT), 2))
            p.drawLine(QPointF(x, top - 4), QPointF(x, top + len(DRUM_ROWS) * rh))
        p.end()

    def _cell_at(self, pos):
        top, rh, cw = self._geom()
        if pos.x() < self.LABEL or pos.y() < top:
            return None
        r = int((pos.y() - top) // rh)
        s = int((pos.x() - self.LABEL) // cw)
        if 0 <= r < len(DRUM_ROWS) and 0 <= s < self.pattern.steps:
            return r, s
        return None

    def mousePressEvent(self, e):
        pos = e.position()
        top, rh, _ = self._geom()
        if pos.x() < self.LABEL and pos.y() >= top:
            r = int((pos.y() - top) // rh)
            if 0 <= r < len(DRUM_ROWS):
                self.preview.emit(DRUM_ROWS[r][0])
            return
        c = self._cell_at(pos)
        if not c:
            return
        self.editing.emit()
        r, s = c
        arr = self.pattern.drums[DRUM_ROWS[r][0]]
        if e.button() == Qt.RightButton:
            arr[s] = 1 if arr[s] == 2 else 2
            self._paint_val = None
        else:
            self._paint_val = 0 if arr[s] else 1
            arr[s] = self._paint_val
        self._last_cell = c
        self.changed.emit()
        self.update()

    def mouseMoveEvent(self, e):
        if self._paint_val is None or not (e.buttons() & Qt.LeftButton):
            self.setCursor(Qt.PointingHandCursor if self._cell_at(e.position()) or
                           e.position().x() < self.LABEL else Qt.ArrowCursor)
            return
        c = self._cell_at(e.position())
        if c and c != self._last_cell:
            r, s = c
            self.pattern.drums[DRUM_ROWS[r][0]][s] = self._paint_val
            self._last_cell = c
            self.changed.emit()
            self.update()

    def mouseReleaseEvent(self, e):
        self._paint_val = None
        self._last_cell = None


class PianoRoll(QWidget):
    """Clic dans le vide = ajouter une note (glisser à droite pour l'allonger) ;
    glisser une note = la déplacer ; tirer son bord droit = changer sa durée ;
    clic droit ou double-clic sur une note = la supprimer."""
    changed = Signal()
    editing = Signal()
    preview = Signal(int)          # note MIDI à écouter
    KEYS = 64

    def __init__(self, pattern: Pattern):
        super().__init__()
        self.pattern = pattern
        self.lane = pattern.bass
        self.lo, self.hi = 24, 60
        self.color = ACCENT
        self.only_scale = True
        self.play_step = -1.0
        self.last_len = 2
        self._drag = None
        self.setMinimumHeight(300)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMouseTracking(True)

    def set_lane(self, lane, lo, hi, color):
        self.lane, self.lo, self.hi, self.color = lane, lo, hi, color
        self.update()

    def set_play_step(self, step):
        self.play_step = step
        self.update()

    def _geom(self):
        rows = self.hi - self.lo + 1
        top = 22
        rh = max(9.0, (self.height() - top - 2) / rows)
        cw = (self.width() - self.KEYS - 6) / self.pattern.steps
        return top, rh, cw, rows

    def y_of(self, midi):
        top, rh, _, _ = self._geom()
        return top + (self.hi - midi) * rh

    def note_rect(self, s, ln, m) -> QRectF:
        top, rh, cw, _ = self._geom()
        return QRectF(self.KEYS + s * cw + 1, self.y_of(m) + 1, ln * cw - 2, rh - 2)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(PANEL))
        top, rh, cw, rows = self._geom()
        W = self.width()
        scale = set(self.pattern.scale_notes())
        p.setFont(_font(8))
        for m in range(self.lo, self.hi + 1):
            y = self.y_of(m)
            pc = m % 12
            in_scale = pc in scale
            lane_bg = qc(PANEL_2, 255) if in_scale else qc(BG, 255)
            p.fillRect(QRectF(self.KEYS, y, W - self.KEYS, rh), lane_bg)
            if pc == self.pattern.key:
                p.fillRect(QRectF(self.KEYS, y, W - self.KEYS, rh), qc(ACCENT, 28))
            black = pc in (1, 3, 6, 8, 10)
            p.fillRect(QRectF(0, y, self.KEYS - 4, rh - 0.5), QColor("#1a1d29" if black else "#d9dbe4"))
            if pc == 0 or pc == self.pattern.key:
                p.setPen(QColor("#111" if not black else TEXT))
                lab = f"{NOTE_NAMES[pc]}{m // 12 - 1}"
                p.drawText(QRectF(4, y, self.KEYS - 10, rh), Qt.AlignVCenter | Qt.AlignRight, lab)
            p.setPen(QPen(qc(BORDER, 120), 0.5))
            p.drawLine(QPointF(self.KEYS, y + rh), QPointF(W, y + rh))
        for s in range(self.pattern.steps + 1):
            x = self.KEYS + s * cw
            strong = s % STEPS == 0
            p.setPen(QPen(qc(BORDER if s % 4 else MUTED, 230 if strong else (150 if s % 4 == 0 else 60)),
                          1.5 if strong else 1))
            p.drawLine(QPointF(x, top), QPointF(x, top + rows * rh))
        p.setPen(QColor(MUTED))
        p.setFont(_font(8.5, True))
        for s in range(0, self.pattern.steps, 4):
            p.drawText(QRectF(self.KEYS + s * cw + 3, 2, 60, 18), Qt.AlignLeft | Qt.AlignVCenter,
                       f"{s // STEPS + 1}.{(s % STEPS) // 4 + 1}")
        cur = self.play_step % self.pattern.steps if self.play_step >= 0 else -1
        for s, ln, m in self.lane.notes:
            if not self.lo <= m <= self.hi:
                continue
            r = self.note_rect(s, ln, m)
            playing = cur >= 0 and s <= cur < s + ln
            c = QColor(self.color)
            if playing:
                c = c.lighter(140)
            p.setBrush(c)
            p.setPen(QPen(QColor(TEXT), 1.5) if playing else QPen(c.darker(130), 1))
            p.drawRoundedRect(r, 4, 4)
            if r.width() > 30 and rh >= 11:
                p.setPen(QColor(ON_BRIGHT))
                p.setFont(_font(7.5, True))
                p.drawText(r.adjusted(4, 0, 0, 0), Qt.AlignVCenter | Qt.AlignLeft, NOTE_NAMES[m % 12])
        if cur >= 0:
            x = self.KEYS + cur * cw
            p.setPen(QPen(QColor(TEXT), 2))
            p.drawLine(QPointF(x, top), QPointF(x, top + rows * rh))
        p.end()

    # ---------------------------------------------------------------- souris
    def _pos_to(self, pos):
        top, rh, cw, rows = self._geom()
        s = int((pos.x() - self.KEYS) // cw)
        m = self.hi - int((pos.y() - top) // rh)
        return s, m

    def _note_at(self, pos):
        for i, (s, ln, m) in enumerate(self.lane.notes):
            if self.note_rect(s, ln, m).adjusted(-1, -1, 1, 1).contains(pos):
                return i
        return None

    def mousePressEvent(self, e):
        pos = e.position()
        if pos.x() < self.KEYS:
            s, m = self._pos_to(pos)
            if self.lo <= m <= self.hi:
                self.preview.emit(m)
            return
        i = self._note_at(pos)
        if pos.x() >= self.KEYS:
            self.editing.emit()
        if e.button() == Qt.RightButton:
            if i is not None:
                del self.lane.notes[i]
                self.changed.emit()
                self.update()
            return
        s, m = self._pos_to(pos)
        if not (0 <= s < self.pattern.steps and self.lo <= m <= self.hi):
            return
        if i is None:
            if self.only_scale:
                m = snap_to_scale(self.pattern, m)
            ln = min(self.last_len, self.pattern.steps - s)
            self.lane.notes.append((s, ln, m))
            i = len(self.lane.notes) - 1
            self.preview.emit(m)
            self._drag = {"i": i, "kind": "resize", "s0": s}
            self._just_created = (s, ln, m)
            self.changed.emit()
        else:
            self._just_created = None
            ns, ln, nm = self.lane.notes[i]
            r = self.note_rect(ns, ln, nm)
            kind = "resize" if r.right() - pos.x() < 8 else "move"
            self._drag = {"i": i, "kind": kind, "grab": s - ns, "s0": ns}
        self.update()

    def mouseMoveEvent(self, e):
        pos = e.position()
        d = self._drag
        if d is None:
            i = self._note_at(pos)
            if i is not None:
                s, ln, m = self.lane.notes[i]
                near = self.note_rect(s, ln, m).right() - pos.x() < 8
                self.setCursor(Qt.SizeHorCursor if near else Qt.OpenHandCursor)
            else:
                self.setCursor(Qt.CrossCursor if pos.x() > self.KEYS else Qt.PointingHandCursor)
            return
        s, m = self._pos_to(pos)
        ns, ln, nm = self.lane.notes[d["i"]]
        if d["kind"] == "resize":
            ln = int(np.clip(s - ns + 1, 1, self.pattern.steps - ns))
            self.last_len = ln
        else:
            ns = int(np.clip(s - d["grab"], 0, self.pattern.steps - ln))
            m = int(np.clip(m, self.lo, self.hi))
            if self.only_scale:
                m = snap_to_scale(self.pattern, m)
            if m != nm:
                self.preview.emit(m)
            nm = m
        if (ns, ln, nm) != self.lane.notes[d["i"]]:
            self.lane.notes[d["i"]] = (ns, ln, nm)
            self.changed.emit()
            self.update()

    def mouseReleaseEvent(self, e):
        self._drag = None

    def mouseDoubleClickEvent(self, e):
        i = self._note_at(e.position())
        created = getattr(self, "_just_created", None)
        self._just_created = None
        if i is not None and self.lane.notes[i] != created:   # ne supprime pas la note qu'on vient de poser
            del self.lane.notes[i]
            self.changed.emit()
            self.update()
