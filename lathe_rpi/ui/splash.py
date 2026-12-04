"""
Start-up splash
===============
A drawn (no image file) splash shown while the hardware and screens start:
RLC Consulting over the product name and a stylised CNC scene — chuck,
workpiece, tool, motion traces and a circuit motif.
"""

from __future__ import annotations

import math
import time

from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import (
    QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
    QPolygonF, QRadialGradient,
)
from PyQt5.QtWidgets import QApplication, QSplashScreen

import config as cfg
from ui.theme import CLR_ACCENT, CLR_BG, CLR_TEXT

PRODUCT_NAME = "RLC LATHE-O-MATIC"
PRODUCT_TAGLINE = "Smart Automatic Lathe Control"
PRODUCT_MAKER = "RLC Consulting"


def _draw_grid(p: QPainter, w: int, h: int) -> None:
    """Faint engineering grid, fading out towards the centre."""
    pen = QPen(QColor(0, 200, 255, 14), 1)
    p.setPen(pen)
    step = max(24, w // 32)
    for x in range(0, w + 1, step):
        p.drawLine(QPointF(x, 0), QPointF(x, h))
    for y in range(0, h + 1, step):
        p.drawLine(QPointF(0, y), QPointF(w, y))


def _draw_circuits(p: QPainter, w: int, h: int) -> None:
    """Circuit traces with solder pads in the top corners (automation motif)."""
    trace = QColor(0, 200, 255, 60)
    pad = QColor(0, 200, 255, 110)
    p.setPen(QPen(trace, 1.6))
    p.setBrush(Qt.NoBrush)
    for mirror in (False, True):
        p.save()
        if mirror:
            p.translate(w, 0)
            p.scale(-1, 1)
        paths = [
            [(0.03, 0.05), (0.10, 0.05), (0.13, 0.10), (0.13, 0.17)],
            [(0.03, 0.11), (0.07, 0.11), (0.09, 0.14), (0.09, 0.22)],
            [(0.03, 0.20), (0.05, 0.20), (0.05, 0.26)],
        ]
        for pts in paths:
            path = QPainterPath(QPointF(pts[0][0] * w, pts[0][1] * h))
            for px, py in pts[1:]:
                path.lineTo(px * w, py * h)
            p.drawPath(path)
            ex, ey = pts[-1]
            p.setBrush(pad)
            p.drawEllipse(QPointF(ex * w, ey * h), 3.2, 3.2)
            p.setBrush(Qt.NoBrush)
        p.restore()


def _draw_machine(p: QPainter, w: int, h: int, accent: QColor) -> None:
    """Chuck, workpiece with a thread, tool, and motion traces."""
    dim = QColor(accent)
    dim.setAlpha(90)
    cy = h * 0.40

    # Soft glow behind the machine.
    glow = QRadialGradient(QPointF(w * 0.5, cy), w * 0.36)
    glow.setColorAt(0, QColor(0, 200, 255, 34))
    glow.setColorAt(1, QColor(0, 200, 255, 0))
    p.setPen(Qt.NoPen)
    p.setBrush(glow)
    p.drawRect(QRectF(0, 0, w, h))

    # Chuck body with three jaws.
    p.setPen(QPen(accent, 3))
    p.setBrush(QColor("#0b2a36"))
    p.drawRoundedRect(QRectF(w * 0.18, cy - 70, 70, 140), 8, 8)
    for dy in (-52, -8, 36):
        p.drawRect(QRectF(w * 0.18 + 70, cy + dy, 22, 16))

    # Workpiece with a cut thread.
    x0, x1 = w * 0.18 + 92, w * 0.70
    p.setBrush(QColor("#123947"))
    p.drawRect(QRectF(x0, cy - 34, x1 - x0, 68))
    p.setPen(QPen(dim, 2))
    for i in range(14):
        x = x0 + 120 + i * 11
        p.drawLine(QPointF(x, cy - 34), QPointF(x + 8, cy + 34))

    # Tool under the workpiece.
    p.setPen(QPen(accent, 3))
    p.setBrush(QColor("#0b2a36"))
    tip = x1 - 60
    p.drawPolygon(QPolygonF([QPointF(tip, cy + 36), QPointF(tip - 18, cy + 64),
                             QPointF(tip + 18, cy + 64)]))
    p.drawRect(QRectF(tip - 18, cy + 64, 36, 36))

    # Centre line.
    p.setPen(QPen(dim, 1, Qt.DashLine))
    p.drawLine(QPointF(w * 0.12, cy), QPointF(w * 0.86, cy))

    # Motion traces: axis arrows and a tool-path arc (CNC motif).
    p.setPen(QPen(QColor(0, 200, 255, 150), 2))
    p.setBrush(Qt.NoBrush)
    # Z axis arrow along the bed.
    p.drawLine(QPointF(w * 0.30, cy + 108), QPointF(w * 0.62, cy + 108))
    p.drawLine(QPointF(w * 0.62, cy + 108), QPointF(w * 0.60, cy + 104))
    p.drawLine(QPointF(w * 0.62, cy + 108), QPointF(w * 0.60, cy + 112))
    # X axis arrow towards the workpiece.
    p.drawLine(QPointF(w * 0.74, cy + 108), QPointF(w * 0.74, cy + 62))
    p.drawLine(QPointF(w * 0.74, cy + 62), QPointF(w * 0.74 - 4, cy + 66))
    p.drawLine(QPointF(w * 0.74, cy + 62), QPointF(w * 0.74 + 4, cy + 66))
    # Tool-path arc above the workpiece.
    arc = QPainterPath(QPointF(x0 + 30, cy - 52))
    arc.cubicTo(QPointF(x0 + 130, cy - 96), QPointF(x1 - 130, cy - 96), QPointF(x1 - 30, cy - 52))
    p.setPen(QPen(QColor(0, 200, 255, 120), 2, Qt.DashLine))
    p.drawPath(arc)
    # Waypoints on the arc.
    p.setBrush(QColor(0, 200, 255, 200))
    p.setPen(Qt.NoPen)
    for t in (0.0, 0.5, 1.0):
        pt = arc.pointAtPercent(t)
        p.drawEllipse(pt, 3.0, 3.0)


def make_pixmap(w: int = 800, h: int = 480) -> QPixmap:
    pix = QPixmap(w, h)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    bg = QLinearGradient(0, 0, 0, h)
    bg.setColorAt(0, QColor("#06141b"))
    bg.setColorAt(1, QColor(CLR_BG))
    p.fillRect(0, 0, w, h, bg)

    accent = QColor(CLR_ACCENT)
    _draw_grid(p, w, h)
    _draw_circuits(p, w, h)
    _draw_machine(p, w, h, accent)

    # Maker at the top, in white.
    maker = QFont("Segoe UI, Helvetica, Arial")
    maker.setPixelSize(int(h * 0.042))
    maker.setBold(True)
    p.setFont(maker)
    p.setPen(QColor("#ffffff"))
    p.drawText(QRectF(0, h * 0.045, w, h * 0.07), Qt.AlignCenter, PRODUCT_MAKER)

    # Product name.
    title = QFont("Segoe UI, Helvetica, Arial")
    title.setPixelSize(int(h * 0.105))
    title.setBold(True)
    p.setFont(title)
    p.setPen(accent)
    p.drawText(QRectF(0, h * 0.62, w, h * 0.15), Qt.AlignCenter, PRODUCT_NAME)

    # Tagline.
    sub = QFont("Segoe UI, Helvetica, Arial")
    sub.setPixelSize(int(h * 0.042))
    p.setFont(sub)
    p.setPen(QColor(CLR_TEXT))
    p.drawText(QRectF(0, h * 0.77, w, h * 0.07), Qt.AlignCenter, PRODUCT_TAGLINE)

    # Thin accent rule under the tagline.
    p.setPen(QPen(QColor(0, 200, 255, 120), 2))
    p.drawLine(QPointF(w * 0.38, h * 0.86), QPointF(w * 0.62, h * 0.86))
    p.end()
    return pix


class Splash:
    """Show the splash at once; finish() keeps it up for at least SPLASH_MIN_S."""

    def __init__(self, app: QApplication) -> None:
        self._t0 = time.monotonic()
        screen = app.primaryScreen()
        size = screen.size() if (screen and cfg.FULLSCREEN) else None
        w, h = (size.width(), size.height()) if size else (cfg.DISPLAY_WIDTH, cfg.DISPLAY_HEIGHT)
        self.widget = QSplashScreen(make_pixmap(w, h), Qt.WindowStaysOnTopHint)
        self.widget.show()
        app.processEvents()

    def finish(self, window) -> None:
        left = cfg.SPLASH_MIN_S - (time.monotonic() - self._t0)
        while left > 0:
            QApplication.processEvents()
            time.sleep(min(0.05, left))
            left = cfg.SPLASH_MIN_S - (time.monotonic() - self._t0)
        self.widget.finish(window)
