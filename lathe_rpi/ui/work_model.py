"""
Qt-free model of the part being cut, for the live work view.

Fed with MachineState snapshots (~10 Hz) from the UI thread; never touches
motion code.  Positions are counts; everything here is mm, with r = radius
from the spindle axis.  Material is only removed while state.auto_motion is
set, so touch-off moves during the wizard do not carve the display.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import config as cfg

BINS = 400                     # columns along Z for the cut envelope
TAN30 = math.tan(math.radians(30.0))


@dataclass
class Job:
    kind: str                  # "thread" | "profile" | "radius"
    axis: float                # X counts of the spindle axis
    stock_r: float             # mm
    z_lo: float                # mm, view range (z_lo = chuck side)
    z_hi: float
    target: List[Tuple[float, float]] = field(default_factory=list)   # finished outline (z, r)
    tool_r: float = 0.0        # radius mode: insert radius (insert centre = DRO + r in Z and X)
    pitch: float = 0.0
    thread_z: Tuple[float, float] = (0.0, 0.0)


class WorkModel:
    def __init__(self, mode) -> None:
        self.mode = mode
        self.kind = {"ThreadingMode": "thread", "ProfileMode": "profile",
                     "RadiusMode": "radius"}[type(mode).__name__]
        self.job: Optional[Job] = None
        self._key = None
        self.tool: Optional[Tuple[float, float]] = None
        self.version = 0       # bumps whenever the carved part changes
        self.env: List[float] = []
        self.depth_done = 0.0  # thread: deepest completed pass (mm)
        self.depth_cur = 0.0
        self.cut_span: Optional[Tuple[float, float]] = None   # thread: current pass (from, to)
        self._prev: Optional[Tuple[float, float]] = None
        self._circle: List[Tuple[int, float]] = []

    # ── Plan → view geometry ──────────────────────────────────────────────────

    def _plan(self) -> Optional[Job]:
        s = self.mode.setup
        xc = cfg.X_MTR_CNT_PER_REV / cfg.X_PITCH
        zc = cfg.Z_MTR_CNT_PER_REV / cfg.Z_PITCH
        if self.kind == "thread":
            if not s.schedule:
                return None
            _n, pitch, od, _t, _pd = self.mode_table_row()
            od_r = (od + s.od_meas_offset) / 2.0
            za, zb = sorted((s.z_start / zc, s.z_end / zc))
            return Job("thread", s.tip_pos - od_r * xc, od_r, za - 4.0, zb + 3.0,
                       pitch=pitch, thread_z=(za, zb))
        if self.kind == "profile":
            n = s.num_points
            if s.pass_total == 0 or self.mode.step < 20:
                return None
            pts = list(zip(s.z_pos_offset[:n], s.x_rad_offset[:n]))
            deepest = (s.stock_rad_cnt - min(x for _, x in pts)) / xc
            stock_r = max(s.stock_od_mm / 2.0, deepest + 2.0)
            axis = s.stock_rad_cnt - stock_r * xc
            zs = [z / zc for z, _ in pts]
            return Job("profile", axis, stock_r, min(zs) - 4.0, max(zs) + 3.0,
                       target=[(z / zc, (x - axis) / xc) for z, x in pts])
        # radius
        if not s.pass_radii_mm or self.mode.step < 20:
            return None
        cz = s.arc_centre_z / zc
        R = s.arc_radius_mm
        if s.arc_type == 1:                                    # ball centred on the axis
            axis = s.arc_centre_x
            stock_r = max((s.stock_rad_cnt - axis) / xc, R + 0.5)
            ts = [math.pi / 2 * i / 45 for i in range(46)]
            target = [(cz + R * math.cos(t), R * math.sin(t)) for t in ts]
        else:                                                  # cove below the centre
            stock_r = max(s.stock_od_mm / 2.0, (s.stock_rad_cnt - s.arc_centre_x) / xc + R + 2.0)
            axis = s.stock_rad_cnt - stock_r * xc
            cr = (s.arc_centre_x - axis) / xc
            ts = [math.pi * i / 90 for i in range(91)]
            target = [(cz + R * math.cos(t), cr - R * math.sin(t)) for t in ts]
        return Job("radius", axis, stock_r, cz - R - 4.0, cz + R + 3.0,
                   target=target, tool_r=s.insert_rad_mm)

    def mode_table_row(self):
        from modes.threading_mode import THREAD_TABLE
        return THREAD_TABLE[self.mode.setup.size_idx]

    def _reset(self, job: Optional[Job]) -> None:
        self.job = job
        self.version += 1
        self.depth_done = self.depth_cur = 0.0
        self.cut_span = None
        self._prev = None
        if job is None:
            self.env = []
            return
        self.env = [job.stock_r] * BINS
        self._bin_w = (job.z_hi - job.z_lo) / BINS
        n = int(job.tool_r / self._bin_w) if job.tool_r else 0
        self._circle = [(d, math.sqrt(max(job.tool_r ** 2 - (d * self._bin_w) ** 2, 0.0)))
                        for d in range(-n, n + 1)]

    # ── Per-frame update ──────────────────────────────────────────────────────

    def update(self, st) -> None:
        job = self._plan()
        key = None if job is None else (id(self.mode.setup), round(job.axis), round(job.stock_r, 3),
                                        round(job.z_lo, 3), round(job.z_hi, 3), len(job.target))
        if key != self._key:
            self._key = key
            self._reset(job)
        if job is None:
            self.tool = None
            return
        z = st.mtr_pos_z * cfg.Z_PITCH / cfg.Z_MTR_CNT_PER_REV
        r = (st.mtr_pos_x - job.axis) * cfg.X_PITCH / cfg.X_MTR_CNT_PER_REV
        if job.tool_r:              # DRO is on the insert's touch point; carve with its centre
            z, r = z + job.tool_r, r + job.tool_r
        self.tool = (z, r)
        if job.kind == "thread":
            self._track_thread(z, r, st.auto_motion)
        elif st.auto_motion:
            self._carve(z, r)
        else:
            self._prev = None

    def _carve(self, z: float, r: float) -> None:
        job = self.job
        pts = [(z, r)]
        # Interpolate between snapshots only inside the stock: a retract between two
        # snapshots is not a straight cut through the material.
        if self._prev and self._prev[1] < job.stock_r and r < job.stock_r:
            pz, pr = self._prev
            n = int(abs(z - pz) / self._bin_w) + 1
            pts = [(pz + (z - pz) * i / n, pr + (r - pr) * i / n) for i in range(1, n + 1)]
        self._prev = (z, r)
        changed = False
        for pz, pr in pts:
            b0 = int((pz - job.z_lo) / self._bin_w)
            for d, h in (self._circle or [(0, 0.0)]):
                b = b0 + d
                if 0 <= b < BINS and pr - h < self.env[b]:
                    self.env[b] = max(pr - h, 0.0)
                    changed = True
        if changed:
            self.version += 1

    def _track_thread(self, z: float, r: float, moving: bool) -> None:
        job = self.job
        za, zb = job.thread_z
        if moving and r < job.stock_r - 1e-6 and za - 1.0 <= z <= zb + 1.0:
            start = self.cut_span[0] if self.cut_span else z
            self.cut_span = (start, z)
            self.depth_cur = job.stock_r - r
        elif self.cut_span is not None and r >= job.stock_r:
            self.depth_done = max(self.depth_done, self.depth_cur)
            self.cut_span, self.depth_cur = None, 0.0

    # ── Queries for drawing ───────────────────────────────────────────────────

    def thread_depth_at(self, z: float) -> float:
        d = self.depth_done
        if self.cut_span:
            lo, hi = sorted(self.cut_span)
            if lo <= z <= hi:
                d = max(d, self.depth_cur)
        return d

    def thread_radius(self, z: float, phase: float) -> float:
        """Silhouette radius of a 60 deg thread at z; phase in turns (0..1) rotates the helix."""
        job = self.job
        za, zb = job.thread_z
        if not za <= z <= zb:
            return job.stock_r
        d = self.thread_depth_at(z)
        u = ((z / job.pitch + phase) % 1.0 - 0.5) * job.pitch     # distance from groove centre
        return job.stock_r - max(0.0, d - abs(u) / TAN30)

    def env_z(self, i: int) -> float:
        return self.job.z_lo + (i + 0.5) * self._bin_w

    def hud(self) -> List[Tuple[str, str, str]]:
        """Data panel rows (label, value, kind) with kind in job|progress|tool.  mm, Ø = diameter."""
        job, s = self.job, self.mode.setup
        if job is None:
            return []
        z, r = self.tool or (0.0, job.stock_r)
        tool = [("Tool Z", f"{z:+.3f} mm", "tool"), ("Tool Ø", f"{2 * r:.3f} mm", "tool")]
        if job.kind == "thread":
            n = min(s.pass_num + 1, len(s.schedule))
            return [("Thread", self.mode.current_thread_name, "job"),
                    ("Pitch", f"{job.pitch:.3f} mm", "job"),
                    ("Length", f"{job.thread_z[1] - job.thread_z[0]:.2f} mm", "job"),
                    ("OD", f"Ø {2 * job.stock_r:.3f}", "job"),
                    ("Pass", f"{s.schedule[n - 1][0]}  (run {n} of {len(s.schedule)})", "progress"),
                    ("Depth", f"{self.thread_depth_at(z):.3f} / {s.depth_nominal_mm:.3f} mm", "progress"),
                    ] + tool
        doc = s.cut_depth_cnt * cfg.X_PITCH / cfg.X_MTR_CNT_PER_REV
        if job.kind == "radius":
            rp = s.pass_radii_mm[s.pass_current - 1] if s.pass_current else s.pass_radii_mm[-1]
            name = "Ball" if s.arc_type == 1 else "Cove"
            return [(name, f"R {s.arc_radius_mm:.3f}  (Ø {2 * s.arc_radius_mm:.3f})", "job"),
                    ("Insert", f"r {s.insert_rad_mm:.3f} mm", "job"),
                    ("Stock", f"Ø {2 * job.stock_r:.3f}", "job"),
                    ("Pass", f"{s.pass_current} / {s.pass_total}", "progress"),
                    ("Tool path", f"R {rp:.3f} mm", "progress"),
                    ("DOC", f"{doc:.3f} mm", "progress"),
                    ] + tool
        rs = [r for _, r in job.target]
        zs = [z for z, _ in job.target]
        return [("Stock", f"Ø {2 * job.stock_r:.3f}", "job"),
                ("Finish", f"Ø {2 * min(rs):.3f} .. {2 * max(rs):.3f}", "job"),
                ("Length", f"{max(zs) - min(zs):.2f} mm", "job"),
                ("Pass", f"{s.pass_current} / {s.pass_total}", "progress"),
                ("Cut to", f"Ø {2 * min(self.env):.3f}", "progress"),
                ("DOC", f"{doc:.3f} mm", "progress"),
                ] + tool
