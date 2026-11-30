"""
JogSlider
=========
Touch-friendly horizontal slider, custom painted: a track that "heats up" from
cyan through green to amber as the value rises, tick marks, and a handle pill
that can show the value.  Same API as QSlider (setRange/setValue/valueChanged).
"""

from __future__ import annotations

from typing import Callable, Optional

from PyQt5.QtCore import QRectF, QSize, Qt
from PyQt5.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen
from PyQt5.QtWidgets import QSizePolicy, QSlider

from ui.theme import CLR_ACCENT, CLR_AMBER, CLR_GREEN

_TRACK_H = 12.0
_HANDLE_H = 30.0
_BG = QColor("#16232b")
_EDGE = QColor("#2f4756")
_TICK = QColor("#5f7a89")


class JogSlider(QSlider):
    def __init__(self, label_fmt: Optional[Callable[[int], str]] = None,
                 tick_every: int = 0, pill_width: Optional[float] = None, parent=None) -> None:
        super().__init__(Qt.Horizontal, parent)
        self._fmt = label_fmt
        self._tick_every = tick_every
        self._pill_w = pill_width or (60.0 if label_fmt else _HANDLE_H)
        self._drag = False
        self.setMinimumHeight(40)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def sizeHint(self) -> QSize:   # noqa: N802 (Qt naming)
        return QSize(180, 40)

    def minimumSizeHint(self) -> QSize:   # noqa: N802
        return QSize(int(self._pill_w * 2), 40)

    # -- geometry ------------------------------------------------------------

    def _span(self) -> tuple[float, float]:
        margin = self._pill_w / 2.0 + 2.0
        return margin, max(margin + 1.0, self.width() - margin)

    def _x_for(self, value: int) -> float:
        x0, x1 = self._span()
        lo, hi = self.minimum(), self.maximum()
        return x0 + (value - lo) / (hi - lo) * (x1 - x0) if hi > lo else x0

    def _value_at(self, x: float) -> int:
        x0, x1 = self._span()
        lo, hi = self.minimum(), self.maximum()
        frac = min(max((x - x0) / (x1 - x0), 0.0), 1.0)
        return round(lo + frac * (hi - lo))

    # -- input ---------------------------------------------------------------

    def mousePressEvent(self, e) -> None:   # noqa: N802
        if e.button() == Qt.LeftButton and self.isEnabled():
            self._drag = True
            self.setSliderDown(True)
            self.setValue(self._value_at(e.x()))
            e.accept()
        else:
            super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:   # noqa: N802
        if self._drag:
            self.setValue(self._value_at(e.x()))
            e.accept()
        else:
            super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e) -> None:   # noqa: N802
        if self._drag:
            self._drag = False
            self.setSliderDown(False)
            self.update()
            e.accept()
        else:
            super().mouseReleaseEvent(e)

    # -- painting ------------------------------------------------------------

    def paintEvent(self, _event) -> None:   # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        on = self.isEnabled()
        x0, x1 = self._span()
        cy = 17.0
        hx = self._x_for(self.value())
        track = QRectF(x0 - 6, cy - _TRACK_H / 2, (x1 - x0) + 12, _TRACK_H)

        p.setPen(QPen(_EDGE, 1))
        p.setBrush(_BG)
        p.drawRoundedRect(track, _TRACK_H / 2, _TRACK_H / 2)

        if on:
            grad = QLinearGradient(track.left(), 0, track.right(), 0)
            grad.setColorAt(0.0, QColor(CLR_ACCENT))
            grad.setColorAt(0.6, QColor(CLR_GREEN))
            grad.setColorAt(1.0, QColor(CLR_AMBER))
        else:
            grad = QColor("#3a4750")
        p.save()
        p.setClipRect(QRectF(track.left(), 0, hx - track.left(), self.height()))
        p.setPen(Qt.NoPen)
        p.setBrush(grad)
        p.drawRoundedRect(track, _TRACK_H / 2, _TRACK_H / 2)
        p.restore()

        if self._tick_every > 0:
            lo, hi = self.minimum(), self.maximum()
            first = -(-lo // self._tick_every) * self._tick_every      # first multiple >= lo
            for v in range(first, hi + 1, self._tick_every):
                x = self._x_for(v)
                p.setPen(QPen(QColor(CLR_ACCENT) if (on and v <= self.value()) else _TICK, 2))
                p.drawLine(int(x), int(cy + 9), int(x), int(cy + 14))

        pill = QRectF(hx - self._pill_w / 2, cy - _HANDLE_H / 2, self._pill_w, _HANDLE_H)
        if on:
            glow = QColor(CLR_ACCENT)
            glow.setAlpha(110 if self._drag else 55)
            p.setPen(Qt.NoPen)
            p.setBrush(glow)
            p.drawRoundedRect(pill.adjusted(-4, -4, 4, 4), _HANDLE_H / 2 + 4, _HANDLE_H / 2 + 4)
        body = QLinearGradient(0, pill.top(), 0, pill.bottom())
        body.setColorAt(0.0, QColor("#ffffff") if on else QColor("#6b7882"))
        body.setColorAt(1.0, QColor("#bfe6f5") if on else QColor("#4a5560"))
        p.setPen(QPen(QColor(CLR_ACCENT) if on else _EDGE, 2))
        p.setBrush(body)
        p.drawRoundedRect(pill, _HANDLE_H / 2, _HANDLE_H / 2)

        if self._fmt:
            font = QFont("Segoe UI, Helvetica, Arial")
            font.setPixelSize(15)
            font.setBold(True)
            p.setFont(font)
            p.setPen(QColor("#06222d") if on else QColor("#c0c8ce"))
            p.drawText(pill, Qt.AlignCenter, self._fmt(self.value()))
        p.end()
