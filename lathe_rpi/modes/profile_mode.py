"""
Profile (Taper) Mode
====================
Automated multi-point profile turning.  Operator defines up to 10 X/Z
co-ordinates; the mode interpolates linear segments between them with
automatic rough + finish passes.

Ported from:  50_Profile.ino  (taperSetup / tprMove / zTprProfile …)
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

MAX_PROFILE_POINTS = 10


@dataclass
class ProfileSetup:
    stock_od_mm:   float = 12.7
    stock_rad_cnt: int   = 0          # X motor counts at stock surface
    x_retract_cnt: int   = 0          # X motor counts for retract
    num_points:    int   = 3
    z_pos:  List[int] = field(default_factory=lambda: [0]*MAX_PROFILE_POINTS)
    x_rad:  List[int] = field(default_factory=lambda: [0]*MAX_PROFILE_POINTS)
    # Offsets applied after zeroing
    z_pos_offset: List[int] = field(default_factory=lambda: [0]*MAX_PROFILE_POINTS)
    x_rad_offset: List[int] = field(default_factory=lambda: [0]*MAX_PROFILE_POINTS)

    cut_depth_cnt:  int = 0    # rough pass DOC in X motor counts
    fin_depth_cnt:  int = 0    # finish pass DOC

    cut_direction:  int = 0    # 0=left(-Z), 1=right(+Z)
    pass_current:   int = 0
    pass_total:     int = 0


class ProfileMode(BaseMode):
    """Multi-point profile/taper turning mode."""

    def __init__(self, hw: "HardwareInterface") -> None:
        super().__init__(hw)
        self.step:  int = 0
        self.setup = ProfileSetup()
        self._current_point: int = 0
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
        self._state.mode = 3
        self.step = 0
        self.setup = ProfileSetup()
        self._current_point = 0
        self._abort = False
        # Default DOC: 0.5 mm rough, 0.07 mm finish
        self.setup.cut_depth_cnt = int(0.5 * cfg.X_MTR_CNT_PER_REV / cfg.X_PITCH)
        self.setup.fin_depth_cnt = int(0.07 * cfg.X_MTR_CNT_PER_REV / cfg.X_PITCH)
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
        hw = self._hw
        self.fault = ""

        if self.step == 0:    # Stock OD set → record X position
            s.stock_rad_cnt = st.mtr_pos_x
            self.step = 4
        elif self.step == 4:  # X retract position confirmed
            if st.mtr_pos_x < s.stock_rad_cnt + int(
                1.0 * cfg.X_MTR_CNT_PER_REV / cfg.X_PITCH
            ):
                self.fault = "Retract must be at least 1 mm outside the stock"
            else:
                s.x_retract_cnt = st.mtr_pos_x
                self.step = 7
        elif self.step == 7:  # Number of points selected
            self.step = 10
            self._current_point = 0
        elif self.step == 10:  # Profile point recorded
            i = self._current_point
            zs = s.z_pos[:i]
            run = next((z1 - z0 for z0, z1 in zip(zs, zs[1:]) if z1 != z0), 0)
            dz = st.mtr_pos_z - zs[-1] if i else 0
            if i and dz == 0 and st.mtr_pos_x == s.x_rad[i - 1]:
                self.fault = "Same point as the last one - move the tool"
            elif run and dz and (dz > 0) != (run > 0):
                # As Arduino 50_Profile: Z must keep one direction; a step back is an undercut.
                self.fault = "Points must keep going the same way along Z (no undercuts)"
            else:
                s.z_pos[i] = st.mtr_pos_z
                s.x_rad[i] = st.mtr_pos_x
                self._current_point += 1
                if self._current_point >= s.num_points:
                    self._calc_offsets()
                    self.step = 20
            # else stay on 10 for next point
        elif self.step == 20:  # DOC confirmed → ready to run
            self.step = 30
            self._launch_profile()
        self._notify()

    def select_next(self) -> None:
        s = self.setup
        if self.step == 7 and s.num_points < MAX_PROFILE_POINTS:
            s.num_points += 1
        elif self.step == 20:
            s.cut_depth_cnt = max(1, s.cut_depth_cnt + self._doc_step_cnt())
            self._calc_offsets()
        self._notify()

    def select_prev(self) -> None:
        s = self.setup
        if self.step == 7 and s.num_points > 2:
            s.num_points -= 1
        elif self.step == 20:
            s.cut_depth_cnt = max(s.fin_depth_cnt + 1, s.cut_depth_cnt - self._doc_step_cnt())
            self._calc_offsets()
        self._notify()

    def _doc_step_cnt(self) -> int:
        """One +/- step of the depth of cut in X counts (0.05 mm or 0.002 in)."""
        return max(1, round(self._unit_step_mm(0.05, 0.002) * cfg.X_MTR_CNT_PER_REV / cfg.X_PITCH))

    # ── Geometry calculation ──────────────────────────────────────────────────

    def _calc_offsets(self) -> None:
        """Copy the recorded points and size the roughing passes.

        Roughing removes stock down to the profile plus the finish allowance;
        the final pass then follows the profile itself.
        """
        s = self.setup
        for i in range(s.num_points):
            s.z_pos_offset[i] = s.z_pos[i]
            s.x_rad_offset[i] = s.x_rad[i]

        rough_floor = min(s.x_rad[:s.num_points]) + s.fin_depth_cnt
        to_remove = s.stock_rad_cnt - rough_floor
        rough = max(0, math.ceil(to_remove / s.cut_depth_cnt))
        s.pass_total = rough + 1  # +1 finish pass
        log.debug(KV("profile.plan", stock=s.stock_rad_cnt, retract=s.x_retract_cnt, floor=rough_floor,
                     doc=s.cut_depth_cnt, fin=s.fin_depth_cnt, passes=s.pass_total,
                     pts=list(zip(s.z_pos[:s.num_points], s.x_rad[:s.num_points]))))

    def _pass_x(self, pass_idx: int, profile_x: float) -> int:
        """X target for a point on the profile during the given pass."""
        return int(round(self._pass_x_ideal(pass_idx, profile_x)))

    def _pass_x_ideal(self, pass_idx: int, profile_x: float) -> float:
        s = self.setup
        if pass_idx == s.pass_total - 1:
            return profile_x
        level = s.stock_rad_cnt - (pass_idx + 1) * s.cut_depth_cnt
        # Never go below the profile + finish allowance while roughing.
        return max(level, profile_x + s.fin_depth_cnt)

    # ── Profile execution ─────────────────────────────────────────────────────

    def _launch_profile(self) -> None:
        if self._motion_thread and self._motion_thread.is_alive():
            return
        self._abort = False
        self._motion_thread = threading.Thread(
            target=self._run_profile, daemon=True, name="ProfilePass"
        )
        self._motion_thread.start()

    def _run_profile(self) -> None:
        """
        Rough passes at stock - k*DOC (never below profile + finish allowance),
        then one finish pass along the profile.  Interpolates at 1-count
        resolution on the longer axis of each segment.
        """
        s = self.setup
        st = self._state
        feed_mm = max(st.feed_rate_mm, cfg.FEED_RATE_MIN_MM)
        z_mm = cfg.Z_PITCH / cfg.Z_MTR_CNT_PER_REV
        x_mm = cfg.X_PITCH / cfg.X_MTR_CNT_PER_REV
        n = s.num_points
        zs = s.z_pos_offset[:n]
        xs = s.x_rad_offset[:n]

        with self._auto_motion():
            self._pass_actual = {}
            for pass_idx in range(s.pass_total):
                s.pass_current = pass_idx + 1
                self._pass_begin()
                self._move_to("X", s.x_retract_cnt)
                self._move_to("Z", zs[0])
                self._move_to("X", self._pass_x(pass_idx, xs[0]))
                t0, dist, x_lo = time.monotonic(), 0.0, st.mtr_pos_x

                for seg in range(1, n):
                    z0, z1 = zs[seg - 1], zs[seg]
                    x0, x1 = xs[seg - 1], xs[seg]
                    steps = max(abs(z1 - z0), abs(x1 - x0), 1)
                    pz, px = z0, self._pass_x_ideal(pass_idx, x0)
                    for i in range(1, steps + 1):
                        frac = i / steps
                        mz = int(round(z0 + (z1 - z0) * frac)) - st.mtr_pos_z
                        mx = self._pass_x(pass_idx, x0 + (x1 - x0) * frac) - st.mtr_pos_x
                        self._move("Z", mz)
                        self._move("X", mx)
                        # Pace on the ideal path length, not the 1-count stair steps (up to ~40% longer).
                        iz, ix = z0 + (z1 - z0) * frac, self._pass_x_ideal(pass_idx, x0 + (x1 - x0) * frac)
                        dist += math.hypot((iz - pz) * z_mm, (ix - px) * x_mm)
                        pz, px = iz, ix
                        x_lo = min(x_lo, st.mtr_pos_x)
                        self._pace(t0, dist, feed_mm)

                dt = time.monotonic() - t0
                finish = pass_idx == s.pass_total - 1
                log.debug(KV("profile.pass", n=pass_idx + 1, of=s.pass_total,
                             level="profile" if finish else s.stock_rad_cnt - (pass_idx + 1) * s.cut_depth_cnt,
                             x_lo=x_lo, depth_mm=(s.stock_rad_cnt - x_lo) * x_mm, mm=dist, s=dt,
                             feed=dist / dt * 60.0 if dt else 0.0, feed_set=feed_mm))
                self._pass_end(pass_idx)

            self._move_to("X", s.x_retract_cnt)

        self.step = 50 if self.fault else 40
        self._notify()

    def pass_seconds(self, k: int) -> float:
        s = self.setup
        n = s.num_points
        if n < 2:
            return 0.0
        feed = max(self._state.feed_rate_mm, cfg.FEED_RATE_MIN_MM)
        z_mm = cfg.Z_PITCH / cfg.Z_MTR_CNT_PER_REV
        x_mm = cfg.X_PITCH / cfg.X_MTR_CNT_PER_REV
        zs, xs = s.z_pos_offset[:n], s.x_rad_offset[:n]
        path = sum(math.hypot((zs[i] - zs[i - 1]) * z_mm, (xs[i] - xs[i - 1]) * x_mm) for i in range(1, n))
        rapid = abs(zs[-1] - zs[0]) + 2 * abs(s.x_retract_cnt - s.stock_rad_cnt)
        return path / feed * 60.0 + rapid / cfg.MAX_STEP_RATE_HZ

    def time_left(self) -> float:
        s = self.setup
        return self.time_left_s(max(s.pass_current - 1, 0), s.pass_total)

    # ── UI properties ─────────────────────────────────────────────────────────

    @property
    def point_label(self) -> str:
        return f"Point {self._current_point + 1} of {self.setup.num_points}"

    @property
    def doc_mm(self) -> float:
        return self.setup.cut_depth_cnt * cfg.X_PITCH / cfg.X_MTR_CNT_PER_REV
