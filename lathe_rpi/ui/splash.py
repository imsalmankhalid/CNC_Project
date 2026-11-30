"""
Start-up splash
===============
A drawn (no image file) splash shown while the hardware and screens start:
the product name over a stylised chuck, workpiece and tool.
"""

from __future__ import annotations

import time

from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen, QPixmap, QPolygonF
from PyQt5.QtWidgets import QApplication, QSplashScreen

import config as cfg
from ui.theme import CLR_ACCENT, CLR_BG, CLR_TEXT

PRODUCT_NAME = "RLC LATHE-O-MATIC"
PRODUCT_TAGLINE = "Smart Automatic Lathe Control"
PRODUCT_MAKER = "a product of RLC Consulting"


def make_pixmap(w: int = 800, h: int = 480) -> QPixmap:
    pix = QPixmap(w, h)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    bg = QLinearGradient(0, 0, 0, h)
    bg.setColorAt(0, QColor("#06141b"))
    bg.setColorAt(1, QColor(CLR_BG))
    p.fillRect(0, 0, w, h, bg)

    accent = QColor(CLR_ACCENT)
    dim = QColor(CLR_ACCENT)
    dim.setAlpha(90)
    cy = h * 0.40

    # Chuck with three jaws, the workpiece with a cut thread, and the tool.
    p.setPen(QPen(accent, 3))
    p.setBrush(QColor("#0b2a36"))
    p.drawRoundedRect(QRectF(w * 0.18, cy - 70, 70, 140), 8, 8)
    for dy in (-52, -8, 36):
        p.drawRect(QRectF(w * 0.18 + 70, cy + dy, 22, 16))
    x0, x1 = w * 0.18 + 92, w * 0.70
    p.setBrush(QColor("#123947"))
    p.drawRect(QRectF(x0, cy - 34, x1 - x0, 68))
    p.setPen(QPen(dim, 2))
    for i in range(14):
        x = x0 + 120 + i * 11
        p.drawLine(QPointF(x, cy - 34), QPointF(x + 8, cy + 34))
    p.setPen(QPen(accent, 3))
    p.setBrush(QColor("#0b2a36"))
    tip = x1 - 60
    p.drawPolygon(QPolygonF([QPointF(tip, cy + 36), QPointF(tip - 18, cy + 64),
                             QPointF(tip + 18, cy + 64)]))
    p.drawRect(QRectF(tip - 18, cy + 64, 36, 36))
    p.setPen(QPen(dim, 1, Qt.DashLine))
    p.drawLine(QPointF(w * 0.12, cy), QPointF(w * 0.86, cy))

    title = QFont("Segoe UI, Helvetica, Arial")
    title.setPixelSize(int(h * 0.11))
    title.setBold(True)
    p.setFont(title)
    p.setPen(accent)
    p.drawText(QRectF(0, h * 0.62, w, h * 0.15), Qt.AlignCenter, PRODUCT_NAME)
    sub = QFont("Segoe UI, Helvetica, Arial")
    sub.setPixelSize(int(h * 0.045))
    p.setFont(sub)
    p.setPen(QColor(CLR_TEXT))
    p.drawText(QRectF(0, h * 0.77, w, h * 0.07), Qt.AlignCenter, PRODUCT_TAGLINE)
    maker = QFont("Segoe UI, Helvetica, Arial")
    maker.setPixelSize(int(h * 0.034))
    maker.setItalic(True)
    p.setFont(maker)
    grey = QColor(CLR_TEXT)
    grey.setAlpha(150)
    p.setPen(grey)
    p.drawText(QRectF(0, h * 0.88, w, h * 0.07), Qt.AlignCenter, PRODUCT_MAKER)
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
