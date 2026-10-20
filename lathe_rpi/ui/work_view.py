"""
Live work view: draws the part being turned (shaded like a real cylinder),
the finished outline, the tool, and - for threading - a rotating helix at the
real pitch and the depth actually reached.

Performance contract (motion runs in Python threads sharing the GIL):
* polls MachineState from the UI thread at cfg.ANIMATION_FPS; no callbacks
  from motion code, no locks taken
* no timer runs while hidden or disabled; tap the view to toggle it
* the carved part is cached as a pixmap and redrawn only when it changes
* every frame is timed; if frames exceed cfg.ANIMATION_MAX_FRAME_MS while the
  machine is moving, the view switches itself off (logged as ui.anim)
"""

from __future__ import annotations

import logging
import math
import sys
import time

from PyQt5.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt5.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PyQt5.QtWidgets import QSizePolicy, QWidget

import config as cfg
from core.state_manager import get_state
from log_setup import KV
from ui.theme import CLR_ACCENT, CLR_AMBER, CLR_TEXT_DIM
from ui.work_model import WorkModel

log = logging.getLogger("ui.anim")

_SLOW_FRAMES_TO_DISABLE = 3     # consecutive
_STATS_EVERY = 100
_COLLAPSED_H = 30
# Cost that matters is CPU (GIL) held while painting, not time spent waiting for the GIL.
# thread_time is exact on Linux/Pi but ticks in 15.6 ms steps on Windows.
_frame_clock = time.thread_time if sys.platform.startswith("linux") else time.perf_counter


class WorkView(QWidget):

    disabled_reason = ""        # shared: a frame-budget problem is a property of the device

    def __init__(self, mode, parent=None) -> None:
        super().__init__(parent)
        self.model = WorkModel(mode)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._cache: QPixmap | None = None
        self._cache_key = None
        self._frames = self._slow = 0
        self._ms_sum = self._ms_max = 0.0
        self._apply_enabled()

    # ── Enable / disable ──────────────────────────────────────────────────────

    @property
    def animating(self) -> bool:
        return bool(cfg.ANIMATION_ENABLED)

    def mousePressEvent(self, event) -> None:            # noqa: N802 (Qt naming)
        cfg.ANIMATION_ENABLED = not self.animating
        WorkView.disabled_reason = ""
        self._apply_enabled()

    def _apply_enabled(self) -> None:
        if self.animating:
            self.setMinimumHeight(120)
            self.setMaximumHeight(16_777_215)
            if self.isVisible():
                self._timer.start(int(1000 / max(1, cfg.ANIMATION_FPS)))
        else:
            self._timer.stop()
            self.setFixedHeight(_COLLAPSED_H)
        self.update()

    def showEvent(self, event) -> None:                  # noqa: N802
        self._apply_enabled()
        super().showEvent(event)

    def hideEvent(self, event) -> None:                  # noqa: N802
        self._timer.stop()
        super().hideEvent(event)

    def _tick(self) -> None:
        if not cfg.ANIMATION_ENABLED:                    # switched off on another screen
            self._apply_enabled()
            return
        self.model.update(get_state())
        self.update()

    # ── Painting ──────────────────────────────────────────────────────────────

    def paintEvent(self, event) -> None:                 # noqa: N802
        t0 = _frame_clock()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if not self.animating:
            p.setPen(QColor(CLR_TEXT_DIM))
            text = (f"Work view off ({self.disabled_reason}) - tap to retry" if self.disabled_reason
                    else "Work view off - tap to show")
            p.drawText(self.rect(), Qt.AlignCenter, text)
            return
        job = self.model.job
        if job is None:
            p.setPen(QColor(CLR_TEXT_DIM))
            p.drawText(self.rect(), Qt.AlignCenter, "Work view appears once the job is set up  (tap to hide)")
            return

        w, h = self.width(), self.height()
        m = 8.0
        s = min((w - 2 * m) / (job.z_hi - job.z_lo), (h - 2 * m) / (2.2 * job.stock_r))
        cy = h / 2.0
        X = lambda z: m + (z - job.z_lo) * s           # noqa: E731
        Y = lambda r: cy - r * s                         # noqa: E731

        key = (self.model.version, w, h)
        if key != self._cache_key:
            self._cache = self._draw_static(w, h, s, cy, X, Y)
            self._cache_key = key
        p.drawPixmap(0, 0, self._cache)

        if job.kind == "thread":
            self._draw_thread(p, s, cy, X, Y)
        self._draw_tool(p, s, cy, X, Y)
        self._draw_hud(p)
        p.end()
        self._account((_frame_clock() - t0) * 1000.0)

    def _part_gradient(self, cy, r_px) -> QLinearGradient:
        g = QLinearGradient(0, cy - r_px, 0, cy + r_px)
        for pos, c in ((0.0, "#3a4048"), (0.22, "#c9d1d9"), (0.45, "#8b949e"), (1.0, "#22272e")):
            g.setColorAt(pos, QColor(c))
        return g

    def _draw_static(self, w, h, s, cy, X, Y) -> QPixmap:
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
        p.setPen(QPen(QColor("#484f58"), 1, Qt.DashDotLine))
        p.drawLine(QPointF(0, cy), QPointF(w, cy))
        p.end()
        return pix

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

    def _draw_hud(self, p) -> None:
        mode, job = self.model.mode, self.model.job
        s = mode.setup
        if job.kind == "thread":
            txt = (f"{mode.current_thread_name}   depth {self.model.thread_depth_at(self.model.tool[0]):.3f}"
                   f" / {s.depth_nominal_mm:.3f} mm   pass {min(s.pass_num + 1, len(s.schedule))}/{len(s.schedule)}")
        else:
            txt = f"pass {s.pass_current}/{s.pass_total}"
        p.setPen(QColor(CLR_TEXT_DIM))
        p.drawText(QRectF(6, 2, self.width() - 12, 18), Qt.AlignLeft, txt)
        p.drawText(QRectF(6, 2, self.width() - 12, 18), Qt.AlignRight, "tap to hide")

    # ── Frame-time budget ─────────────────────────────────────────────────────

    def _account(self, ms: float) -> None:
        self._frames += 1
        self._ms_sum += ms
        self._ms_max = max(self._ms_max, ms)
        if get_state().auto_motion and ms > cfg.ANIMATION_MAX_FRAME_MS:
            self._slow += 1
            if self._slow >= _SLOW_FRAMES_TO_DISABLE:
                WorkView.disabled_reason = f"frames {ms:.0f} ms during motion"
                cfg.ANIMATION_ENABLED = False
                log.warning(KV("ui.anim", disabled=WorkView.disabled_reason, frames=self._frames,
                               avg_ms=self._ms_sum / self._frames, max_ms=self._ms_max))
                self._slow = 0
                self._apply_enabled()
                return
        else:
            self._slow = 0
        if self._frames % _STATS_EVERY == 0:
            log.debug(KV("ui.anim", kind=self.model.kind, frames=self._frames,
                         avg_ms=self._ms_sum / self._frames, max_ms=self._ms_max))
