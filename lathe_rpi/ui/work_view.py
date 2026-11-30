"""
Live work view: draws the part being turned (shaded like a real cylinder),
the finished outline, the tool, and - for threading - a rotating helix at the
real pitch and the depth actually reached.  Readable HUD (job, pass, depth,
tool position) and markings (Z ruler in mm, diameters, radius, thread length).

Only created when cfg.ANIMATION_ENABLED is True (screens don't even import
this module otherwise).  Performance contract (motion runs in Python threads
sharing the GIL):
* polls MachineState from the UI thread at cfg.ANIMATION_FPS; no callbacks
  from motion code, no locks taken
* tap to pause (all views): timer stops and the cached image is released
* the carved part is cached as a pixmap and redrawn only when it changes
* every frame is timed; 3 consecutive frames over cfg.ANIMATION_MAX_FRAME_MS
  while the machine moves pause all views (logged as ui.anim)
"""

from __future__ import annotations

import logging
import math
import sys
import time

from PyQt5.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt5.QtGui import (QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
                         QPolygonF)
from PyQt5.QtWidgets import QSizePolicy, QWidget

import config as cfg
from core.state_manager import get_state
from log_setup import KV
from ui.theme import CLR_ACCENT, CLR_AMBER, CLR_TEXT
from ui.work_model import WorkModel

log = logging.getLogger("ui.anim")

_SLOW_FRAMES_TO_DISABLE = 3     # consecutive
_STATS_EVERY = 100
_COLLAPSED_H = 30
_RULER_H = 22
_BG = "#0d1117"
# Cost that matters is CPU (GIL) held while painting, not time spent waiting for the GIL.
# thread_time is exact on Linux/Pi; on Windows it ticks in 15.6 ms steps, so there frames
# are wall time (incl. GIL waits) and only reported, never used to auto-pause.
_CPU_CLOCK = sys.platform.startswith("linux")
_frame_clock = time.thread_time if _CPU_CLOCK else time.perf_counter


def _font(px: int, bold: bool = False) -> QFont:
    f = QFont("Segoe UI, Helvetica, Arial")
    f.setPixelSize(px)
    f.setBold(bold)
    return f


class WorkView(QWidget):

    paused = False              # shared by all views: tap one to pause/resume all
    disabled_reason = ""        # set when paused automatically (frame budget)

    def __init__(self, mode, parent=None) -> None:
        super().__init__(parent)
        self.model = WorkModel(mode)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._cache: QPixmap | None = None
        self._cache_key = None
        self._map = None
        self._frames = self._slow = 0
        self._ms_sum = self._ms_max = 0.0
        self._apply()

    # ── Enable / disable ──────────────────────────────────────────────────────

    @property
    def animating(self) -> bool:
        return not WorkView.paused

    def mousePressEvent(self, event) -> None:            # noqa: N802 (Qt naming)
        WorkView.paused = not WorkView.paused
        WorkView.disabled_reason = ""
        self._apply()

    def _apply(self) -> None:
        if WorkView.paused:
            self._timer.stop()
            self._cache = self._cache_key = None
            self.setFixedHeight(_COLLAPSED_H)
        else:
            self.setMinimumHeight(170)
            self.setMaximumHeight(16_777_215)
            if self.isVisible():
                self._timer.start(int(1000 / max(1, cfg.ANIMATION_FPS)))
        self.update()

    def showEvent(self, event) -> None:                  # noqa: N802
        self._apply()
        super().showEvent(event)

    def hideEvent(self, event) -> None:                  # noqa: N802
        self._timer.stop()
        self._cache = self._cache_key = None
        super().hideEvent(event)

    def _tick(self) -> None:
        if WorkView.paused:                              # paused on another screen
            self._apply()
            return
        self.model.update(get_state())
        self.update()

    def to_px(self, z: float, r: float) -> QPointF:
        """Widget pixel of (z mm, radius mm) as last painted."""
        m, s, cy, z_lo = self._map
        return QPointF(m + (z - z_lo) * s, cy - r * s)

    # ── Painting ──────────────────────────────────────────────────────────────

    def paintEvent(self, event) -> None:                 # noqa: N802
        t0 = _frame_clock()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(_BG))
        p.setFont(_font(14, True))
        p.setPen(QColor(CLR_TEXT))
        if WorkView.paused:
            text = (f"Work view paused ({self.disabled_reason}) - tap to show" if self.disabled_reason
                    else "Work view paused - tap to show")
            p.drawText(self.rect(), Qt.AlignCenter, text)
            return
        job = self.model.job
        if job is None:
            p.drawText(self.rect(), Qt.AlignCenter, "Work view appears once the job is set up")
            return

        w, h = self.width(), self.height()
        panel = min(262.0, w * 0.36)
        m, top, bot = 8.0, 8.0, float(h - _RULER_H)
        right = w - panel - 2 * m                       # drawing area: [m, right] x [top, bot]
        s = min((right - m) / (job.z_hi - job.z_lo), (bot - top) / (2.5 * job.stock_r))
        cy = (top + bot) / 2.0
        self._map = (m, s, cy, job.z_lo)
        X = lambda z: m + (z - job.z_lo) * s           # noqa: E731
        Y = lambda r: cy - r * s                         # noqa: E731

        key = (self.model.version, w, h)
        if key != self._cache_key:
            self._cache = self._draw_static(w, h, s, cy, X, Y, bot)
            self._cache_key = key
        p.drawPixmap(0, 0, self._cache)

        if job.kind == "thread":
            self._draw_thread(p, s, cy, X, Y)
        self._draw_tool(p, s, cy, X, Y)
        self._draw_panel(p, QRectF(w - panel - m, 4, panel, h - 8))
        p.end()
        self._account((_frame_clock() - t0) * 1000.0)

    def _part_gradient(self, cy, r_px) -> QLinearGradient:
        g = QLinearGradient(0, cy - r_px, 0, cy + r_px)
        for pos, c in ((0.0, "#3a4048"), (0.22, "#c9d1d9"), (0.45, "#8b949e"), (1.0, "#22272e")):
            g.setColorAt(pos, QColor(c))
        return g

    def _draw_static(self, w, h, s, cy, X, Y, bot) -> QPixmap:
        job, model = self.model.job, self.model
        pix = QPixmap(w, h)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)

        # Chuck jaws on the spindle side
        jaw = QColor("#30363d")
        zc = X(job.z_lo + 2.5)
        p.fillRect(QRectF(0, Y(job.stock_r * 1.25), zc, job.stock_r * 0.5 * s), jaw)
        p.fillRect(QRectF(0, cy + job.stock_r * 0.75 * s, zc, job.stock_r * 0.5 * s), jaw)

        # Removed material (faint stock outline)
        p.setPen(QPen(QColor("#30363d"), 1, Qt.DashLine))
        p.drawRect(QRectF(zc, Y(job.stock_r), X(job.z_hi) - zc, 2 * job.stock_r * s))

        # Carved part, mirrored about the axis
        if job.kind != "thread":
            top = [QPointF(X(model.env_z(i)), Y(r)) for i, r in enumerate(model.env)
                   if X(model.env_z(i)) >= zc]
            path = QPainterPath()
            path.addPolygon(QPolygonF(top + [QPointF(pt.x(), 2 * cy - pt.y()) for pt in reversed(top)]))
            p.fillPath(path, self._part_gradient(cy, job.stock_r * s))
            p.setPen(QPen(QColor("#8b949e"), 1))
            p.drawPath(path)
        else:
            p.fillRect(QRectF(zc, Y(job.stock_r), X(job.z_hi) - zc, 2 * job.stock_r * s),
                       self._part_gradient(cy, job.stock_r * s))

        # Finished outline (target), both halves
        if job.target:
            p.setPen(QPen(QColor(CLR_ACCENT), 1, Qt.DashLine))
            pts = [QPointF(X(z), Y(r)) for z, r in job.target]
            p.drawPolyline(QPolygonF(pts))
            p.drawPolyline(QPolygonF([QPointF(pt.x(), 2 * cy - pt.y()) for pt in pts]))

        # Spindle axis
        p.setPen(QPen(QColor("#6e7681"), 1, Qt.DashDotLine))
        p.drawLine(QPointF(0, cy), QPointF(X(job.z_hi), cy))
        self._draw_markings(p, s, cy, X, Y, bot)
        p.end()
        return pix

    def _draw_markings(self, p, s, cy, X, Y, bot) -> None:
        """Z ruler (mm) along the bottom and dimension labels clear of the part."""
        job = self.model.job
        text, value = QColor(CLR_TEXT), QColor(CLR_ACCENT)
        p.setFont(_font(12))
        step = next((d for d in (0.5, 1, 2, 5, 10, 20, 50, 100) if d * s >= 40), 100)
        p.setPen(QPen(text, 1))
        p.drawLine(QPointF(X(job.z_lo), bot + 1), QPointF(X(job.z_hi), bot + 1))
        z = math.ceil(job.z_lo / step) * step
        while z <= job.z_hi:
            p.drawLine(QPointF(X(z), bot + 1), QPointF(X(z), bot + 6))
            p.drawText(QRectF(X(z) - 30, bot + 5, 60, 15), Qt.AlignHCenter, f"{z:g}")
            z += step
        p.drawText(QRectF(X(job.z_hi) + 4, bot - 4, 50, 15), Qt.AlignLeft, "Z mm")

        p.setFont(_font(13, True))
        p.setPen(QPen(value, 1.5))
        if job.kind == "thread":
            za, zb = job.thread_z
            yb = Y(job.stock_r) - 7
            p.drawLine(QPointF(X(za), yb), QPointF(X(zb), yb))
            for zz in (za, zb):
                p.drawLine(QPointF(X(zz), yb - 4), QPointF(X(zz), yb + 4))
            p.drawText(QRectF(X(za), yb - 18, X(zb) - X(za), 15), Qt.AlignHCenter, f"{zb - za:.2f}")
        elif job.kind == "radius":
            # Leader from the outline at 30 deg to a label beside the part.
            s_ = self.model.mode.setup
            z0, r0 = job.target[len(job.target) // 3]
            tip, label = QPointF(X(z0), Y(r0)), QPointF(X(job.z_hi) + 4, Y(job.stock_r * 1.05))
            p.drawLine(tip, QPointF(label.x() - 2, label.y() + 8))
            p.drawText(QRectF(label.x(), label.y(), 90, 16), Qt.AlignLeft, f"R{s_.arc_radius_mm:.2f}")
        else:
            for (z0, r0), (z1, r1) in zip(job.target, job.target[1:]):
                if abs(r1 - r0) < 1e-6 and abs(X(z1) - X(z0)) >= 46:      # label flat diameters
                    x0 = min(X(z0), X(z1))
                    p.drawText(QRectF(x0, 2 * cy - Y(r0) + 2, abs(X(z1) - X(z0)), 16),
                               Qt.AlignHCenter, f"Ø{2 * r0:.2f}")

    def _draw_thread(self, p, s, cy, X, Y) -> None:
        model, job = self.model, self.model.job
        st = get_state()
        phase = (time.monotonic() * st.spindle_rpm / 60.0) % 1.0 if st.spindle_rpm > 1 else 0.0
        za, zb = job.thread_z
        step = max(1.0 / s, job.pitch / 24.0)                    # ~1 px or 24 points per pitch
        n = int((zb - za) / step) + 1
        zs = [za + i * step for i in range(n)]
        top = [QPointF(X(z), Y(model.thread_radius(z, phase))) for z in zs]
        # Bottom silhouette is the far side of the helix: half a turn out of phase.
        bot = [QPointF(X(z), 2 * cy - Y(model.thread_radius(z, phase + 0.5))) for z in zs]
        path = QPainterPath()
        path.addPolygon(QPolygonF([QPointF(X(za), Y(job.stock_r))] + top + [QPointF(X(zb), Y(job.stock_r))]
                                  + [QPointF(X(zb), 2 * cy - Y(job.stock_r))] + bot[::-1]
                                  + [QPointF(X(za), 2 * cy - Y(job.stock_r))]))
        p.fillRect(QRectF(X(za), Y(job.stock_r) - 1, X(zb) - X(za), 2 * job.stock_r * s + 2), QColor("#0d1117"))
        p.fillPath(path, self._part_gradient(cy, job.stock_r * s))
        # Helix crest lines across the visible face, only where a groove exists
        p.setPen(QPen(QColor(0, 0, 0, 110), 1.2))
        z = za + ((-phase) % 1.0) * job.pitch
        while z <= zb:
            depth = model.thread_depth_at(z)
            if depth > 0:
                r = job.stock_r - depth * 0.5
                p.drawLine(QPointF(X(z), Y(r)), QPointF(X(z + job.pitch / 2), 2 * cy - Y(r)))
            z += job.pitch

    def _draw_tool(self, p, s, cy, X, Y) -> None:
        if not self.model.tool:
            return
        z, r = self.model.tool
        tip = QPointF(X(z), Y(r))
        p.setPen(QPen(QColor("#1f2328"), 1))
        p.setBrush(QColor(CLR_AMBER))
        job = self.model.job
        if job.tool_r:
            rr = job.tool_r * s
            p.drawEllipse(tip, rr, rr)
        else:
            half = 5.0 if job.kind == "thread" else 7.0          # thread tool: sharp 60 deg V
            p.drawPolygon(QPolygonF([tip, QPointF(tip.x() - half, tip.y() - 16),
                                     QPointF(tip.x() + half, tip.y() - 16)]))
        p.fillRect(QRectF(tip.x() - 4, tip.y() - 40, 8, 24), QColor("#6e7681"))   # holder

    def _draw_panel(self, p, box: QRectF) -> None:
        """Label/value table: job data white, progress cyan, tool position amber."""
        colour = {"job": QColor(CLR_TEXT), "progress": QColor(CLR_ACCENT), "tool": QColor(CLR_AMBER)}
        p.fillRect(box, QColor("#161b22"))
        rows = self.model.hud()
        row_h = min(20.0, (box.height() - 22) / max(1, len(rows)))
        label_w = 72.0
        y = box.top() + 4
        for label, value, kind in rows:
            p.setFont(_font(13))
            p.setPen(QColor(CLR_TEXT))
            p.drawText(QRectF(box.left() + 8, y, label_w, row_h), Qt.AlignLeft | Qt.AlignVCenter, label)
            p.setFont(_font(14, True))
            p.setPen(colour[kind])
            p.drawText(QRectF(box.left() + 8 + label_w, y, box.width() - label_w - 12, row_h),
                       Qt.AlignLeft | Qt.AlignVCenter, value)
            y += row_h
        p.setFont(_font(12))
        p.setPen(QColor(CLR_TEXT))
        p.drawText(QRectF(box.left() + 8, box.bottom() - 18, box.width() - 16, 16),
                   Qt.AlignRight | Qt.AlignVCenter, "tap to pause")

    # ── Frame-time budget ─────────────────────────────────────────────────────

    def _account(self, ms: float) -> None:
        self._frames += 1
        self._ms_sum += ms
        self._ms_max = max(self._ms_max, ms)
        if _CPU_CLOCK and get_state().auto_motion and ms > cfg.ANIMATION_MAX_FRAME_MS:
            self._slow += 1
            if self._slow >= _SLOW_FRAMES_TO_DISABLE:
                WorkView.disabled_reason = f"frames {ms:.0f} ms during motion"
                WorkView.paused = True
                log.warning(KV("ui.anim", disabled=WorkView.disabled_reason, frames=self._frames,
                               avg_ms=self._ms_sum / self._frames, max_ms=self._ms_max))
                self._slow = 0
                self._apply()
                return
        else:
            self._slow = 0
        if self._frames % _STATS_EVERY == 0:
            log.debug(KV("ui.anim", kind=self.model.kind, frames=self._frames,
                         avg_ms=self._ms_sum / self._frames, max_ms=self._ms_max))
