"""
Threading Mode
==============
Automated external thread cutting mode.  Guides the operator through a
wizard: select thread size → material → tool → measure OD → set C391 →
set tip → set retract / Z end / Z start → run the pass schedule.

Ported from:  40_Thread.ino  (extThrdMove, zMoveThread_3, …)

Pass schedule (Arduino extThrdMove):
  passes  nap = int(72 * pitch / 25.4) + 4
  depth   pass 1: total * sqrt(0.3) / sqrt(nap - 1)
          pass N: total * sqrt(N - 1) / sqrt(nap - 1)      (constant chip area)
  flank   Z offset = (total - depth) * tan(27.5°)          (modified flank infeed)
  then a scratch pass first and THRD_AUTO_SPRING spring passes at full depth.

Each pass starts Z on a spindle index pulse and then tracks the spindle
phase from the index timestamps, so every pass lands in the same groove.
"""

from __future__ import annotations

import math
import statistics
import threading
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, List, Optional, Tuple

from .base_mode import BaseMode, KV, MotionFault, log
import config as cfg

if TYPE_CHECKING:
    from hal.hardware_interface import HardwareInterface


# ── Thread data (verbatim from Lathe_v0.5.25_alpha0.1.ino) ──────────────────
# 0-13 ISO metric coarse, 14-27 UNC.  All values in mm.

_NOM = ["M1.6", "M2", "M2.5", "M3", "M4", "M5", "M6", "M8", "M10", "M12", "M16", "M20",
        "M24", "M30", "#6", "#8", "#10", "1/4", "5/16", "3/8", "7/16", "1/2", "9/16",
        "5/8", "3/4", "7/8", "1", "1-1/8"]
_PITCH = [0.35, 0.40, 0.45, 0.50, 0.70, 0.80, 1.00, 1.25, 1.50, 1.75, 2.00, 2.50, 3.00,
          3.50, 0.793750, 0.793750, 1.058333, 1.270000, 1.411111, 1.587500, 1.814286,
          1.953846, 2.116667, 2.309091, 2.540000, 2.822222, 3.175000, 3.628571]
_OD_NOM = [1.5385, 1.9335, 2.4300, 2.9270, 3.9080, 4.9010, 5.8840, 7.8660, 9.8500,
           11.8335, 15.8220, 19.7905, 23.7645, 29.7345, 3.408680, 4.066540, 4.709160,
           6.219190, 7.796530, 9.372600, 10.946130, 12.523470, 14.102080, 15.680690,
           18.840450, 22.000210, 25.158700, 28.310840]
_OD_TOL = [0.0850, 0.0950, 0.1000, 0.1060, 0.1400, 0.1500, 0.1800, 0.2120, 0.2360,
           0.2650, 0.2800, 0.3350, 0.3750, 0.4250, 0.152400, 0.152400, 0.182880,
           0.205740, 0.220980, 0.238760, 0.261620, 0.276860, 0.289560, 0.307340,
           0.327660, 0.353060, 0.381000, 0.416560]
_OD_PITCH_NOM = [1.3225, 1.6875, 2.1525, 2.6175, 3.4780, 4.4085, 5.2680, 7.1010, 8.9280,
                 10.7540, 14.5830, 18.2490, 21.9030, 27.5680, 2.933700, 3.590290,
                 4.070350, 5.449570, 6.939280, 8.404860, 9.838690, 11.328400, 12.806680,
                 14.265910, 17.278350, 20.262850, 23.200360, 26.070560]


def _label(nom: str, pitch: float) -> str:
    if nom.startswith("M"):
        return f"{nom}x{pitch:g}"
    return f"{nom}-{round(25.4 / pitch)}"


# (name, pitch_mm, od_nom_mm, od_tol_mm, pitch_dia_nom_mm)
THREAD_TABLE: List[Tuple[str, float, float, float, float]] = [
    (_label(n, p), p, od, tol, pd)
    for n, p, od, tol, pd in zip(_NOM, _PITCH, _OD_NOM, _OD_TOL, _OD_PITCH_NOM)
]

# (name, surface feet per minute) – thrdMtlText / thrdMtlSfm
MATERIAL_TABLE = [
    ("Aluminum",     62.0),
    ("Brass",        27.0),
    ("Steel low C",  27.0),
    ("Steel med C",  21.0),
    ("Steel high C", 15.0),
    ("Stainless",    15.0),
    ("Cast iron",    19.0),
    ("Copper",       19.0),
    ("Titanium",     12.0),
    ("Delrin",      125.0),
]

TOOL_TABLE = ["HSS", "Carbide", "Exit"]
TOOL_RPM_FACTOR = {"HSS": 1.0, "Carbide": 2.5}   # thrdToolVal

SCRATCH_DEPTH_MM = 0.025      # Arduino scratch pass: 10 counts at 400 counts/mm
Z_APPROACH_MM = 0.5           # take up backlash in the cutting direction
MIN_THREAD_LENGTH_MM = 5.0    # Arduino requires Z start >= 5 mm from Z end
DEPTH_RATIO = (0.5, 1.5)      # accepted (tip-to-full-depth) / nominal thread depth
STEP_RATE_MARGIN = 0.8        # leave headroom for catching up to the spindle
INDEX_TIMEOUT_S = 3.0
INDEX_LOST_PERIODS = 2.5      # one missed pulse plus jitter is fine; more = spindle stalled
PERIOD_BAND = 0.05            # index pulse within +/-5% of the predicted time = on time
RESYNC_AFTER = 3              # off-time pulses in a row = real speed change: re-sync to the pulses


@dataclass
class ThreadSetup:
    size_idx:      int   = 0
    material_idx:  int   = 0
    tool_idx:      int   = 0
    od_meas_offset: float = 0.0   # measured OD - nominal OD (mm)
    c391_offset:   int   = 0      # X counts when C391 touches OD
    tip_pos:       int   = 0      # X counts when the tip touches OD
    x_retract:     int   = 0
    z_start:       int   = 0
    z_end:         int   = 0
    rpm_actual:    float = 0.0    # recommended spindle RPM
    nap:           int   = 0      # number of cutting passes
    depth_nominal_mm: float = 0.0  # OD surface to sharp-V root
    infeed_total:  int   = 0      # X counts from tip to full depth (negative = inward)
    pass_num:      int   = 0      # index of the next pass in `schedule`
    auto_spring:   int   = field(default_factory=lambda: cfg.THRD_AUTO_SPRING)   # Settings screen
    spring_count:  int   = 0
    # (label, X infeed from tip in counts, Z offset in counts)
    schedule: List[Tuple[str, int, int]] = field(default_factory=list)


class ThreadingMode(BaseMode):
    """State-machine for automated thread cutting."""

    def __init__(self, hw: "HardwareInterface") -> None:
        super().__init__(hw)
        self.step: int = 0        # wizard step (tQustCt equivalent)
        self.setup = ThreadSetup()
        self._motion_thread: Optional[threading.Thread] = None
        self._abort = False

        # UI notification: when step changes, UI should re-render
        self._step_changed_cb = None

    def register_step_changed(self, cb) -> None:
        self._step_changed_cb = cb

    def _notify(self) -> None:
        if self._step_changed_cb:
            self._step_changed_cb(self.step)

    # ── Life-cycle ────────────────────────────────────────────────────────────

    def enter(self) -> None:
        self._active = True
        self._state.mode = 1
        self.step = 0
        self.setup = ThreadSetup()
        self._abort = False
        self.fault = ""
        self._notify()

    def exit(self) -> None:
        self._abort = True
        self._active = False

    def tick(self) -> None:
        pass  # UI drives this via confirm() / select_next() / select_prev()

    # ── Wizard navigation (called by UI touch events) ─────────────────────────

    def confirm(self) -> None:
        """User pressed Accept / Run on the current step."""
        s = self.setup
        st = self._state
        x_mm = cfg.X_PITCH / cfg.X_MTR_CNT_PER_REV
        z_mm = cfg.Z_PITCH / cfg.Z_MTR_CNT_PER_REV
        self.fault = ""

        if self.step == 0:
            self.step = 2
        elif self.step == 2:
            self.step = 4
        elif self.step == 4:
            if TOOL_TABLE[s.tool_idx] == "Exit":
                self.exit()
                return
            self.step = 6
        elif self.step == 6:  # measured OD entered via PREV/NEXT
            self.step = 8
        elif self.step == 8:
            s.c391_offset = st.mtr_pos_x
            self.step = 11
        elif self.step == 11:
            s.tip_pos = st.mtr_pos_x
            self._calc_thread_params()
            depth_mm = -s.infeed_total * x_mm
            # Final X is anchored to the C391 touch; a bad touch-off would cut air or crash.
            if not DEPTH_RATIO[0] <= depth_mm / s.depth_nominal_mm <= DEPTH_RATIO[1]:
                self.fault = (f"Depth from tip {depth_mm:.3f} mm, expected ~{s.depth_nominal_mm:.3f}: "
                              f"re-touch C391 and tip")
            else:
                self.step = 20
        elif self.step == 20:
            if st.mtr_pos_x <= s.tip_pos:
                self.fault = "Retract must be outside the OD"
            else:
                s.x_retract = st.mtr_pos_x
                self.step = 22
        elif self.step == 22:
            s.z_end = st.mtr_pos_z
            self.step = 24
        elif self.step == 24:
            if abs(s.z_end - st.mtr_pos_z) * z_mm < MIN_THREAD_LENGTH_MM:
                self.fault = f"Z start must be at least {MIN_THREAD_LENGTH_MM:g} mm from Z end"
            else:
                s.z_start = st.mtr_pos_z
                self.step = 30
        elif self.step in (30, 31):
            self._launch_pass()
        self._notify()

    def select_next(self) -> None:
        s = self.setup
        if self.step == 0:
            s.size_idx = min(s.size_idx + 1, len(THREAD_TABLE) - 1)
        elif self.step == 2:
            s.material_idx = min(s.material_idx + 1, len(MATERIAL_TABLE) - 1)
        elif self.step == 4:
            s.tool_idx = min(s.tool_idx + 1, len(TOOL_TABLE) - 1)
        elif self.step == 6:
            s.od_meas_offset = round(s.od_meas_offset + self._unit_step_mm(0.01, 0.0005), 4)
        self._notify()

    def select_prev(self) -> None:
        s = self.setup
        if self.step == 0:
            s.size_idx = max(s.size_idx - 1, 0)
        elif self.step == 2:
            s.material_idx = max(s.material_idx - 1, 0)
        elif self.step == 4:
            s.tool_idx = max(s.tool_idx - 1, 0)
        elif self.step == 6:
            s.od_meas_offset = round(s.od_meas_offset - self._unit_step_mm(0.01, 0.0005), 4)
        self._notify()

    # ── Parameter calculation ─────────────────────────────────────────────────

    def counts_per_spindle_rev(self) -> float:
        return self.thread_pitch_mm * cfg.Z_MTR_CNT_PER_REV / cfg.Z_PITCH

    def max_rpm_for_step_rate(self) -> float:
        return cfg.MAX_STEP_RATE_HZ * STEP_RATE_MARGIN * 60.0 / self.counts_per_spindle_rev()

    def _calc_thread_params(self) -> None:
        s = self.setup
        _name, pitch, od_nom, _tol, pitch_dia = THREAD_TABLE[s.size_idx]
        xc = cfg.X_MTR_CNT_PER_REV / cfg.X_PITCH
        zc = cfg.Z_MTR_CNT_PER_REV / cfg.Z_PITCH

        # Recommended RPM: SFM * tool factor * 4 / diameter (in), clamped as in Arduino.
        sfm = MATERIAL_TABLE[s.material_idx][1]
        factor = TOOL_RPM_FACTOR.get(TOOL_TABLE[s.tool_idx], 1.0)
        rec_rpm = sfm * factor * 4.0 / (od_nom / 25.4)
        rpm_max = min(cfg.SPNDL_RPM_MAX * 0.8, self.max_rpm_for_step_rate())
        s.rpm_actual = max(cfg.SPNDL_RPM_MIN * 1.05, min(rec_rpm, rpm_max))

        # Full depth: from the measured OD surface to the sharp-V root,
        # referenced to the C391 touch position.
        s.depth_nominal_mm = (s.od_meas_offset / 2.0 + od_nom / 2.0 - pitch_dia / 2.0
                              + (math.sqrt(3.0) / 2.0 * pitch) / 2.0)
        x_depth_pos = s.c391_offset - (cfg.THRD_C391 + s.depth_nominal_mm) * xc
        s.infeed_total = int(round(x_depth_pos - s.tip_pos))
        s.nap = int(72 * pitch / 25.4) + 4

        x_to_z = zc / xc * math.tan(math.radians(cfg.THRD_ANG))

        def pass_entry(label: str, infeed: float) -> Tuple[str, int, int]:
            offset = (s.infeed_total - infeed) * x_to_z
            return label, int(round(infeed)), int(round(offset))

        root = math.sqrt(s.nap - 1)
        schedule = [pass_entry("Scratch", -SCRATCH_DEPTH_MM * xc)]
        for n in range(1, s.nap + 1):
            frac = math.sqrt(0.3) if n == 1 else math.sqrt(n - 1)
            schedule.append(pass_entry(f"Pass {n}/{s.nap}", s.infeed_total * frac / root))
        for k in range(1, s.auto_spring + 1):
            schedule.append(pass_entry(f"Spring {k}/{s.auto_spring}", s.infeed_total))
        s.schedule = schedule
        s.pass_num = 0
        s.spring_count = 0
        self._pass_actual = {}
        log.debug(KV("thread.plan", size=_name, pitch=pitch, od=od_nom, od_meas=s.od_meas_offset,
                     pitch_dia=pitch_dia, depth_nom_mm=s.depth_nominal_mm, c391=s.c391_offset,
                     tip=s.tip_pos, total=s.infeed_total, nap=s.nap, rpm_rec=s.rpm_actual,
                     rpm_max=rpm_max, cpr=self.counts_per_spindle_rev(),
                     sched=[[d, o] for _, d, o in schedule]))

    # ── Thread pass execution ─────────────────────────────────────────────────

    def _launch_pass(self) -> None:
        if self._motion_thread and self._motion_thread.is_alive():
            return
        if self.setup.pass_num >= len(self.setup.schedule):
            return
        self._abort = False
        self._motion_thread = threading.Thread(
            target=self._run_thread_pass, daemon=True, name="ThreadPass"
        )
        self._motion_thread.start()

    def _run_thread_pass(self) -> None:
        """Run schedule[pass_num]: approach, infeed, synced cut, retract, return."""
        s = self.setup
        st = self._state
        label, infeed, offset = s.schedule[s.pass_num]
        zc = cfg.Z_MTR_CNT_PER_REV / cfg.Z_PITCH
        z_sign = 1 if s.z_end > s.z_start else -1
        # Negative offset starts the cut behind z_start (shallow passes ride the flank).
        z_from = s.z_start + z_sign * offset
        length = abs(s.z_end - z_from)

        with self._auto_motion():
            self._pass_begin()
            rpm = st.spindle_rpm
            if rpm < 1:
                raise MotionFault("spindle not turning")
            # Rough check on one reading; _cut_synced checks the measured period exactly.
            if rpm > 1.15 * self.max_rpm_for_step_rate():
                raise MotionFault(f"RPM too high for this pitch (max {self.max_rpm_for_step_rate():.0f})")

            self._move_to("X", s.x_retract)
            self._move_to("Z", z_from - z_sign * Z_APPROACH_MM * zc)
            self._move_to("Z", z_from)
            self._move_to("X", s.tip_pos + infeed)
            log.debug(KV("thread.pass", n=s.pass_num + 1, of=len(s.schedule), label=label, rpm=rpm,
                         x=st.mtr_pos_x, infeed=infeed, z_from=z_from, offset=offset, len=length))
            self._cut_synced(self.counts_per_spindle_rev(), z_sign, length)
            self._move_to("X", s.x_retract)
            self._move_to("Z", s.z_start)
            self._pass_end(s.pass_num)

        if not self.fault:
            if label.startswith("Spring"):
                s.spring_count += 1
            s.pass_num += 1
        self.step = 40 if s.pass_num >= len(s.schedule) else 31
        self._notify()

    def _wait_for_index(self) -> int:
        st = self._state
        seen = st.spindle_index_time_us
        deadline = time.monotonic() + INDEX_TIMEOUT_S
        while st.spindle_index_time_us == seen:
            self._check_safe("Z")
            if time.monotonic() > deadline:
                raise MotionFault("no spindle index pulse")
            time.sleep(0.0001)
        return st.spindle_index_time_us

    def _measure_period(self) -> tuple[int, float]:
        """(index time, period) from consecutive pulses whose intervals agree.

        The RPM reading can be stale just after the spindle (re)starts, and one late
        timestamp (busy CPU) would scale the whole pass, so the period is measured here.
        Two intervals agree when both are whole multiples of the shorter one (a pulse
        missed by the sensor doubles an interval).
        """
        t = [self._wait_for_index(), self._wait_for_index()]
        shortest = 0.5 * 60e6 / cfg.SPNDL_RPM_MAX     # closer pulses are a late one catching up
        for _ in range(5):
            t.append(self._wait_for_index())
            a, b = t[-2] - t[-3], t[-1] - t[-2]
            p = min(a, b)
            if p < shortest:
                continue
            ka, kb = round(a / p), round(b / p)
            if ka <= 3 and kb <= 3 and abs(a / ka - p) <= PERIOD_BAND * p and abs(b / kb - p) <= PERIOD_BAND * p:
                return t[-1], (a + b) / (ka + kb)
        # No agreeing pair (busy CPU): the median interval ignores one late/early pulse.
        return t[-1], float(statistics.median(b - a for a, b in zip(t, t[1:])))

    def _cut_synced(self, counts_per_rev: float, z_sign: int, length: int) -> None:
        """Electronic gearbox: Z position follows spindle revolutions since the start index.

        A pulse within +/-PERIOD_BAND of its predicted time re-anchors the phase and the
        period.  A pulse further off (callback delayed by a busy CPU) is replaced by its
        predicted time, so one late timestamp cannot shift or stretch the thread;
        RESYNC_AFTER off-time pulses in a row mean the speed really changed: re-sync.
        """
        st = self._state
        t0 = time.monotonic()
        seen, period_us = self._measure_period()
        if 60e6 / period_us > self.max_rpm_for_step_rate():
            raise MotionFault(f"RPM too high for this pitch (max {self.max_rpm_for_step_rate():.0f})")
        anchor = float(seen)
        start_lat_us = self._hw.micros() - seen
        p_lo = p_hi = period_us
        revs = moved = max_lag = missed = glitches = streak = 0
        while moved < length:
            self._check_safe("Z", z_sign)
            idx = st.spindle_index_time_us
            if idx != seen:
                prev, seen = seen, idx
                n = round((idx - anchor) / period_us)
                if n < 1:
                    glitches += 1                      # spurious pulse right after the last one
                else:
                    err = idx - (anchor + n * period_us)
                    if abs(err) <= PERIOD_BAND * n * period_us:
                        period_us = (idx - anchor) / n
                        anchor = float(idx)
                        missed += n - 1                # tolerate a missed pulse
                        streak = 0
                    else:
                        glitches += 1
                        streak += 1
                        anchor += n * period_us        # late/early timestamp: trust the prediction
                        if streak >= RESYNC_AFTER:
                            k = max(1, round((idx - prev) / period_us))
                            period_us, anchor, streak = (idx - prev) / k, float(idx), 0
                    revs += n
                    p_lo, p_hi = min(p_lo, period_us), max(p_hi, period_us)
            since = self._hw.micros() - anchor
            if since > INDEX_LOST_PERIODS * period_us:
                raise MotionFault("spindle index lost")
            # Dead-reckon through one missed pulse; the next pulse re-anchors the phase.
            frac = min(since / period_us, 2.0)
            due = min(int((revs + frac) * counts_per_rev), length) - moved
            max_lag = max(max_lag, due)
            if due > 0:
                n = min(due, self.MOVE_CHUNK)
                self._step("Z", z_sign * n)
                moved += n
            else:
                time.sleep(0.00005)
        # max_lag = worst counts behind the spindle; grows when the HAL cannot keep up.
        log.debug(KV("thread.sync", revs=revs, moved=moved, cpr=counts_per_rev, max_lag=max_lag,
                     lag_ms=max_lag * period_us / counts_per_rev / 1000.0,
                     missed=missed, glitches=glitches, start_lat_us=start_lat_us,
                     rpm_lo=60e6 / p_hi, rpm_hi=60e6 / p_lo,
                     s=time.monotonic() - t0))

    # ── Properties for UI rendering ───────────────────────────────────────────

    @property
    def current_thread_name(self) -> str:
        return THREAD_TABLE[self.setup.size_idx][0]

    @property
    def current_material(self) -> str:
        return MATERIAL_TABLE[self.setup.material_idx][0]

    @property
    def current_tool(self) -> str:
        return TOOL_TABLE[self.setup.tool_idx]

    @property
    def thread_pitch_mm(self) -> float:
        return THREAD_TABLE[self.setup.size_idx][1]

    @property
    def thread_od_nom_mm(self) -> float:
        return THREAD_TABLE[self.setup.size_idx][2]

    @property
    def next_pass_label(self) -> str:
        s = self.setup
        return s.schedule[s.pass_num][0] if s.pass_num < len(s.schedule) else "Done"

    def wire_check(self) -> tuple[float, float]:
        """Best-size wire and the micrometer reading over three wires (mm), 60 deg thread.

        Arduino 40_Thread.ino 'Measure over wire': M = PD + 3w - 0.86603 P.
        """
        _n, pitch, _od, _tol, pitch_dia = THREAD_TABLE[self.setup.size_idx]
        wire = pitch / math.sqrt(3.0)
        return wire, pitch_dia + 3.0 * wire - 0.86603 * pitch

    def pass_seconds(self, k: int) -> float:
        """Cut (synced to the spindle) + 2.5 revolutions measuring the period / waiting for the index + rapids."""
        s = self.setup
        if k >= len(s.schedule):
            return 0.0
        _label, infeed, offset = s.schedule[k]
        rpm = self._state.spindle_rpm if self._state.spindle_rpm > 1 else max(s.rpm_actual, 1.0)
        z_sign = 1 if s.z_end > s.z_start else -1
        length = abs(s.z_end - (s.z_start + z_sign * offset))
        approach = Z_APPROACH_MM * cfg.Z_MTR_CNT_PER_REV / cfg.Z_PITCH
        rapid = length + 2 * approach + 2 * abs(s.x_retract - (s.tip_pos + infeed))
        return (length / self.counts_per_spindle_rev() + 2.5) * 60.0 / rpm + rapid / cfg.MAX_STEP_RATE_HZ

    def time_left(self) -> float:
        s = self.setup
        return self.time_left_s(s.pass_num, len(s.schedule))
