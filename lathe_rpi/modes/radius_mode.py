"""
Radius / Sphere Mode
====================
Automated internal and external arc turning (radius and full-sphere).
The cutting path traces a circular arc in the X-Z plane.

Ported from:  60_Radius.ino  (arcSetup / arcMove / …)
"""

from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, List, Optional

from .base_mode import BaseMode, KV, log
import config as cfg

if TYPE_CHECKING:
    from hal.hardware_interface import HardwareInterface


@dataclass
class RadiusSetup:
    arc_type:       int   = 0    # 0=internal, 1=external
    insert_type:    int   = 0    # 0=round, 1=diamond
    insert_rad_mm:  float = 5.0  # insert radius (mm)
    stock_od_mm:    float = 25.4
    stock_rad_cnt:  int   = 0
    x_retract_cnt:  int   = 0
    arc_radius_mm:  float = 12.7
    arc_centre_z:   int   = 0    # Z motor counts at arc centre
    arc_centre_x:   int   = 0    # X motor counts at arc centre
    cut_depth_cnt:  int   = 0
    pass_current:   int   = 0
    pass_total:     int   = 0
    pass_radii_mm:  List[float] = field(default_factory=list)   # tool-path radius per pass


class RadiusMode(BaseMode):
    """Internal / external arc turning mode."""

    def __init__(self, hw: "HardwareInterface") -> None:
        super().__init__(hw)
        self.step  = 0
        self.setup = RadiusSetup()
        self._motion_thread: Optional[threading.Thread] = None
        self._abort = False
        self._step_changed_cb = None

    def register_step_changed(self, cb) -> None:
        self._step_changed_cb = cb

    def _notify(self) -> None:
        if self._step_changed_cb:
            self._step_changed_cb(self.step)

    # ── Life-cycle ────────────────────────────────────────────────────────────

    def enter(self) -> None:
        self._active = True
        self._state.mode = 4
        self.step = 0
        self.setup = RadiusSetup()
        self._abort = False
        self.setup.cut_depth_cnt = int(0.5 * cfg.X_MTR_CNT_PER_REV / cfg.X_PITCH)
        self._notify()

    def exit(self) -> None:
        self._abort = True
        self._active = False

    def tick(self) -> None:
        pass

    # ── Wizard navigation ─────────────────────────────────────────────────────

    def confirm(self) -> None:
        s = self.setup
        st = self._state
        self.fault = ""

        if self.step == 0:    # Arc type chosen
            self.step = 2
        elif self.step == 2:  # Insert type chosen
            if s.insert_type == 0:
                s.insert_rad_mm = 5.0
            else:
                s.insert_rad_mm = 0.79375
            self.step = 4
        elif self.step == 4:  # Insert size confirmed
            self.step = 7
        elif self.step == 7:  # Touch known OD → record X
            s.stock_rad_cnt = st.mtr_pos_x
            self.step = 10
        elif self.step == 10: # Set X retract
            if st.mtr_pos_x <= s.stock_rad_cnt:
                self.fault = "Retract must be outside the stock OD"
            else:
                s.x_retract_cnt = st.mtr_pos_x
                self.step = 13
        elif self.step == 13: # Arc radius entered
            self.step = 16
        elif self.step == 16: # Touch arc centre on Z axis
            s.arc_centre_z = st.mtr_pos_z
            s.arc_centre_x = st.mtr_pos_x
            if self._calc_arc_passes():
                self.step = 20
            else:
                self.step = 13   # back to radius entry; fault explains why
        elif self.step == 20: # DOC confirmed → launch
            self.step = 30
            self._launch_arc()
        self._notify()

    def select_next(self) -> None:
        s = self.setup
        if self.step == 0:
            s.arc_type = min(s.arc_type + 1, 1)
        elif self.step == 2:
            s.insert_type = min(s.insert_type + 1, 1)
        elif self.step == 13:
            s.arc_radius_mm = round(s.arc_radius_mm + self._unit_step_mm(0.5, 0.025), 4)
        elif self.step == 20:
            s.cut_depth_cnt += self._doc_step_cnt()
            self._calc_arc_passes()
        self._notify()

    def select_prev(self) -> None:
        s = self.setup
        if self.step == 0:
            s.arc_type = max(s.arc_type - 1, 0)
        elif self.step == 2:
            s.insert_type = max(s.insert_type - 1, 0)
        elif self.step == 13:
            s.arc_radius_mm = max(1.0, round(s.arc_radius_mm - self._unit_step_mm(0.5, 0.025), 4))
        elif self.step == 20:
            s.cut_depth_cnt = max(1, s.cut_depth_cnt - self._doc_step_cnt())
            self._calc_arc_passes()
        self._notify()

    def _doc_step_cnt(self) -> int:
        """One +/- step of the depth of cut in X counts (0.05 mm or 0.002 in)."""
        return max(1, round(self._unit_step_mm(0.05, 0.002) * cfg.X_MTR_CNT_PER_REV / cfg.X_PITCH))

    # ── Geometry calculation ──────────────────────────────────────────────────
    #
    # Arc centre (cz, cx) is the recorded DRO position (touch-point frame, see
    # _path_centre).  The insert centre follows a path of radius R + r (external ball)
    # or R - r (internal cove), as in Arduino 60_Radius.ino (arcRadDisp).  X grows
    # outward from the axis.  With (pz, px) = (cz - r, cx - r) the commanded path is
    #   external: z = pz + rp*cos(t), x = px + rp*sin(t), t = 0..90 deg
    #   internal: z = pz + rp*cos(t), x = px - rp*sin(t), t = 0..180 deg

    @property
    def _external(self) -> bool:
        return self.setup.arc_type == 1

    def path_radius_mm(self) -> float:
        s = self.setup
        return s.arc_radius_mm + s.insert_rad_mm if self._external else s.arc_radius_mm - s.insert_rad_mm

    def _path_centre(self, zc: float, xc: float) -> tuple[float, float]:
        """Arc centre for the commanded (touch-point) position, in counts.

        Touch-offs (OD from +X, face from +Z) put the DRO on the insert's touch point;
        the insert centre is r further out on both axes, so the insert centre follows
        R +/- r about the real centre when the touch point follows it about (cz-r, cx-r).
        """
        s = self.setup
        return s.arc_centre_z - s.insert_rad_mm * zc, s.arc_centre_x - s.insert_rad_mm * xc

    def _calc_arc_passes(self) -> bool:
        """Fill pass_radii_mm (roughing first, finish last).  False if impossible."""
        s = self.setup
        x_mm = cfg.X_PITCH / cfg.X_MTR_CNT_PER_REV
        rp = self.path_radius_mm()
        doc = s.cut_depth_cnt * x_mm
        stock_above_centre = (s.stock_rad_cnt - s.arc_centre_x) * x_mm
        self.fault = ""
        if rp <= 0:
            self.fault = "Arc radius must be larger than the insert radius"
            s.pass_radii_mm, s.pass_total = [], 0
            return False

        if self._external:
            # Farthest stock corner from the centre, assuming the stock face is at the ball tip.
            excess = math.hypot(rp, max(stock_above_centre, 0.0)) - rp
            n = max(1, math.ceil(excess / doc))
            radii = [rp + k * doc for k in range(n - 1, 0, -1)] + [rp]
        else:
            # Centre sits above the surface by `gap`; material depth at the bottom is rp - gap.
            gap = max(0.0, -stock_above_centre)
            n = max(1, math.ceil((rp - gap) / doc))
            radii = [rp - k * doc for k in range(n - 1, 0, -1)] + [rp]

        s.pass_radii_mm = radii
        s.pass_total = len(radii)
        log.debug(KV("radius.plan", type="ext" if self._external else "int", R=s.arc_radius_mm,
                     ins=s.insert_rad_mm, rp=rp, doc=doc, stock_above=stock_above_centre,
                     centre=[s.arc_centre_z, s.arc_centre_x], radii=radii))
        return True

    # ── Arc execution ─────────────────────────────────────────────────────────

    def _launch_arc(self) -> None:
        if self._motion_thread and self._motion_thread.is_alive():
            return
        self._abort = False
        self._motion_thread = threading.Thread(
            target=self._run_arc, daemon=True, name="ArcPass"
        )
        self._motion_thread.start()

    def _run_arc(self) -> None:
        s = self.setup
        st = self._state
        zc = cfg.Z_MTR_CNT_PER_REV / cfg.Z_PITCH
        xc = cfg.X_MTR_CNT_PER_REV / cfg.X_PITCH
        feed_mm = max(st.feed_rate_mm, cfg.FEED_RATE_MIN_MM)
        span = math.pi / 2 if self._external else math.pi
        x_dir = 1 if self._external else -1
        pcz, pcx = self._path_centre(zc, xc)

        with self._auto_motion():
            self._pass_actual = {}
            for pass_idx, rp in enumerate(s.pass_radii_mm):
                s.pass_current = pass_idx + 1
                self._pass_begin()
                self._move_to("X", s.x_retract_cnt)
                self._move_to("Z", int(round(pcz + rp * zc)))
                self._move_to("X", int(round(pcx)))

                # Angle step small enough that neither axis moves more than ~1 count.
                n = max(1, math.ceil(span * rp * max(zc, xc)))
                t0, dist, r_mid = time.monotonic(), 0.0, 0.0
                for i in range(1, n + 1):
                    t = span * i / n
                    mz = int(round(pcz + rp * math.cos(t) * zc)) - st.mtr_pos_z
                    mx = int(round(pcx + x_dir * rp * math.sin(t) * xc)) - st.mtr_pos_x
                    self._move("Z", mz)
                    self._move("X", mx)
                    # Pace on the true arc length: the 1-count stair steps are up to ~40% longer.
                    dist = rp * t
                    if i == n // 2:
                        r_mid = self._radius_now(zc, xc)
                    self._pace(t0, dist, feed_mm)

                dt = time.monotonic() - t0
                log.debug(KV("radius.pass", n=pass_idx + 1, of=s.pass_total, rp=rp, steps=n,
                             r_mid=r_mid, r_end=self._radius_now(zc, xc),
                             end_mm=[(st.mtr_pos_z - pcz) / zc, (st.mtr_pos_x - pcx) / xc],
                             mm=dist, s=dt, feed=dist / dt * 60.0 if dt else 0.0, feed_set=feed_mm))
                self._pass_end(pass_idx)

            self._move_to("X", s.x_retract_cnt)

        self.step = 50 if self.fault else 40
        self._notify()

    def pass_seconds(self, k: int) -> float:
        s = self.setup
        if k >= len(s.pass_radii_mm):
            return 0.0
        rp = s.pass_radii_mm[k]
        feed = max(self._state.feed_rate_mm, cfg.FEED_RATE_MIN_MM)
        span = math.pi / 2 if self._external else math.pi
        zc = cfg.Z_MTR_CNT_PER_REV / cfg.Z_PITCH
        rapid = rp * zc + 2 * abs(s.x_retract_cnt - s.arc_centre_x)
        return span * rp / feed * 60.0 + rapid / cfg.MAX_STEP_RATE_HZ

    def time_left(self) -> float:
        s = self.setup
        return self.time_left_s(max(s.pass_current - 1, 0), s.pass_total)

    def _radius_now(self, zc: float, xc: float) -> float:
        """Distance of the insert centre from the arc centre (mm) - should equal the pass radius."""
        st = self._state
        pcz, pcx = self._path_centre(zc, xc)
        return math.hypot((st.mtr_pos_z - pcz) / zc, (st.mtr_pos_x - pcx) / xc)

    # ── UI properties ─────────────────────────────────────────────────────────

    @property
    def arc_type_label(self) -> str:
        return "Internal Radius" if self.setup.arc_type == 0 else "External Radius"

    @property
    def insert_type_label(self) -> str:
        return "Round" if self.setup.insert_type == 0 else "Diamond"
