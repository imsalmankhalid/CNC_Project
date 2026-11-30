"""
Simulated jobs and the scripted operator
========================================
Each job is a scripted operator session on the real HMI: it switches units on
the main screen, opens the mode, picks every option with the wizard's own
buttons, moves the slides with the (simulated) handwheels - so the handwheel
follower and the motors really move - and presses RUN / START.

A script is a generator.  It yields either a number (seconds to wait) or a
``Wait`` (condition to wait for, with a timeout).  The runner steps it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional

import config as cfg
from modes.threading_mode import MATERIAL_TABLE, THREAD_TABLE, TOOL_TABLE


@dataclass
class Wait:
    pred: Callable[[], bool]
    timeout: float
    what: str


class ScriptError(RuntimeError):
    """The simulated operator could not do what the job asks (setup problem)."""


# ── Jobs ──────────────────────────────────────────────────────────────────────

@dataclass
class ThreadJob:
    name: str
    title: str
    size: str
    material: str
    tool: str
    od_meas_mm: float          # measured OD - nominal OD
    length_mm: float
    units_mm: bool
    retract_mm: float = 1.5
    kind: str = "thread"


@dataclass
class ProfileJob:
    name: str
    title: str
    stock_r: float                              # stock radius, mm
    points: list[tuple[float, float]]           # (z, radius) mm, in cutting order
    doc_mm: float
    feed_mm_min: float
    units_mm: bool
    retract_mm: float = 1.5
    kind: str = "profile"


@dataclass
class RadiusJob:
    name: str
    title: str
    external: bool
    insert: str                                 # "Round" | "Diamond"
    radius_mm: float
    stock_r: float
    centre: tuple[float, float]                 # (z, x) mm of the arc centre
    doc_mm: float
    feed_mm_min: float
    units_mm: bool
    retract_mm: float = 1.5
    kind: str = "radius"


JOBS = {
    "thread_m10": ThreadJob("thread_m10", "Metric thread M10x1.5, steel, carbide (mm)",
                            "M10x1.5", "Steel low C", "Carbide", -0.04, 10.0, units_mm=True),
    "thread_unc": ThreadJob("thread_unc", "UNC thread 1/4-20, brass, HSS (inch)",
                            "1/4-20", "Brass", "HSS", -0.0254, 10.16, units_mm=False),
    "profile": ProfileJob("profile", "Profile: shoulders, taper and grooves (inch)", 10.0,
                          [(0, 6), (-4, 6), (-9, 8.5), (-13, 8.5), (-14, 5), (-18, 5), (-19, 9)],
                          doc_mm=0.75, feed_mm_min=600, units_mm=False),
    "sphere": RadiusJob("sphere", "Sphere: external R 0.300 in ball, round insert (inch)", True,
                        "Round", 7.62, 10.0, (-7.62, 0.0), doc_mm=0.6, feed_mm_min=600, units_mm=False),
    "cove": RadiusJob("cove", "Cove: internal R 4.2 mm, diamond insert (mm)", False,
                      "Diamond", 4.2, 10.0, (-10.0, 11.0), doc_mm=0.4, feed_mm_min=600, units_mm=True),
}


# ── The operator ──────────────────────────────────────────────────────────────

@dataclass
class Operator:
    win: object
    hw: object
    state: object
    say: Callable[[str], None]
    pace: float = 0.0                 # pause after each button press (live: readable)
    tick: float = 0.01                # handwheel update period
    log: list[str] = field(default_factory=list)

    # -- basics ---------------------------------------------------------------

    def tap(self, button, pause: Optional[float] = None):
        def ready():
            return button.isVisibleTo(button.window()) and button.isEnabled()
        if not ready():                       # the screen refreshes on a timer; give it a moment
            yield Wait(ready, 3.0, f"button '{button.text()}'")
        if not ready():
            raise ScriptError(f"button '{button.text()}' is not available")
        button.click()
        yield self.pace if pause is None else pause

    @staticmethod
    def counts_per_mm(axis: str) -> float:
        return cfg.Z_STEPS_PER_MM if axis == "z" else cfg.X_STEPS_PER_MM

    def pos(self, axis: str) -> int:
        return self.state.mtr_pos_z if axis == "z" else self.state.mtr_pos_x

    # -- handwheels -----------------------------------------------------------

    def _settle(self, axis: str):
        """Wait until the slide has stopped following the handwheel."""
        quiet, last = 0, self.pos(axis)
        while quiet < 4:
            yield 0.03
            now = self.pos(axis)
            quiet = quiet + 1 if now == last else 0
            last = now

    def jog(self, axis: str, target_mm: float):
        """Turn the handwheel until the DRO shows target_mm (to the handwheel's resolution)."""
        steps_per_count = cfg.Z_COUNT_ADJUST if axis == "z" else cfg.X_COUNT_ADJUST
        if axis == "z":   # Z follower is paced; stay under its step rate so no counts are dropped
            per_tick = max(1, int(0.6 * cfg.JOG_Z_MAX_RATE_SPS * self.tick / steps_per_count))
        else:
            per_tick = max(1, int(0.4 * cfg.MAX_STEP_RATE_HZ * self.tick / steps_per_count))
        # ... and under the follower's backlog cap (a faster wheel is clipped like on the machine)
        cap = max(cfg.JOG_MAX_BACKLOG_STEPS / steps_per_count, cfg.JOG_MIN_BACKLOG_COUNTS) // 2
        per_tick = int(max(1, min(per_tick, cap)))
        sign = -1 if getattr(self.state, f"invert_{axis}") else 1
        turn = self.hw.simulate_z_encoder if axis == "z" else self.hw.simulate_x_encoder
        target = round(target_mm * self.counts_per_mm(axis))
        for _attempt in range(4):
            counts = round((target - self.pos(axis)) / steps_per_count)
            if counts == 0:
                break
            sent = 0
            while sent != counts:
                n = max(-per_tick, min(per_tick, counts - sent))
                turn(sign * n)
                sent += n
                yield self.tick
            yield from self._settle(axis)
        err = abs(target - self.pos(axis))
        if err > 3 * steps_per_count:
            raise ScriptError(f"{axis.upper()} handwheel did not reach {target_mm:.3f} mm "
                              f"(off by {err / self.counts_per_mm(axis):.3f} mm)")

    def jog_to(self, z_mm: Optional[float] = None, x_mm: Optional[float] = None, what: str = ""):
        if what:
            self.say(what)
        if x_mm is not None and z_mm is not None and x_mm > self.pos("x") / self.counts_per_mm("x"):
            yield from self.jog("x", x_mm)      # moving out: X first, then Z
            yield from self.jog("z", z_mm)
            return
        if z_mm is not None:
            yield from self.jog("z", z_mm)
        if x_mm is not None:
            yield from self.jog("x", x_mm)

    # -- wizard helpers -------------------------------------------------------

    def adjust(self, screen, read: Callable[[], float], target: float, what: str):
        """Press + / - until read() is as close to target as the step allows."""
        self.say(what)
        for _ in range(400):
            v = read()
            d = target - v
            if abs(d) < 1e-9:
                break
            btn, back = (screen._btn_inc, screen._btn_dec) if d > 0 else (screen._btn_dec, screen._btn_inc)
            yield from self.tap(btn, self.pace / 4)
            v2 = read()
            if v2 == v:
                break                                    # at the end of the range
            if (target - v2) * d <= 0:                   # stepped over the target
                if abs(target - v2) > abs(d):
                    yield from self.tap(back, self.pace / 4)
                break
        else:
            raise ScriptError(f"could not set {what}")
        yield self.pace

    def accept(self, screen, what: str = ""):
        if what:
            self.say(what)
        before = screen._mode.step
        yield from self.tap(screen._btn_ok)
        if screen._mode.fault:
            raise ScriptError(f"wizard refused step {before}: {screen._mode.fault}")

    def set_units(self, units_mm: bool):
        if self.state.unit_mm != units_mm:
            self.say(f"Switch the display to {'mm' if units_mm else 'inch'}")
            yield from self.tap(self.win._main_screen._btn_unit)

    def open_mode(self, mode_id: int, name: str):
        self.say(f"Open {name}")
        yield from self.tap(self.win._main_screen._btn_modes)
        self.win._mode_sel_screen.mode_selected.emit(mode_id)
        yield self.pace

    def spindle(self, rpm: float):
        self.say(f"Spindle on at {rpm:.0f} rpm")
        n0 = len(self.hw.rev_times)
        self.hw.start_spindle(rpm, jitter_us=100, rpm_noise=0.003)
        yield Wait(lambda: len(self.hw.rev_times) >= n0 + 3 and abs(self.state.spindle_rpm - rpm) < 0.05 * rpm,
                   10.0, "spindle speed")

    def feed(self, feed_mm_min: float):
        span = cfg.FEED_RATE_MAX_MM - cfg.FEED_RATE_MIN_MM
        pot = round(cfg.POT_ADC_MIN + (feed_mm_min - cfg.FEED_RATE_MIN_MM) / span
                    * (cfg.POT_ADC_MAX - cfg.POT_ADC_MIN))
        self.say(f"Feed knob to {feed_mm_min:.0f} mm/min")
        self.hw.set_pot_value(pot)
        yield Wait(lambda: abs(self.state.feed_rate_mm - feed_mm_min) < 0.02 * feed_mm_min, 5.0, "feed rate")

    def wait_motion(self, mode, timeout: float, what: str):
        yield 0.05
        yield Wait(lambda: not (mode._motion_thread and mode._motion_thread.is_alive())
                   and not self.state.auto_motion, timeout, what)


# ── Scripts ───────────────────────────────────────────────────────────────────

def thread_script(op: Operator, job: ThreadJob):
    win, st = op.win, op.state
    scr, mode = win._thread_screen, win._thread_mode
    names = [t[0] for t in THREAD_TABLE]
    yield from op.set_units(job.units_mm)
    yield from op.jog_to(z_mm=5.0, x_mm=12.0, what="Move the tool clear of the stock")
    yield from op.open_mode(1, "Thread Cutting")

    yield from op.adjust(scr, lambda: mode.setup.size_idx, names.index(job.size), f"Thread size {job.size}")
    yield from op.accept(scr)
    mats = [m[0] for m in MATERIAL_TABLE]
    yield from op.adjust(scr, lambda: mode.setup.material_idx, mats.index(job.material), f"Material {job.material}")
    yield from op.accept(scr)
    yield from op.adjust(scr, lambda: mode.setup.tool_idx, TOOL_TABLE.index(job.tool), f"Tool {job.tool}")
    yield from op.accept(scr)
    yield from op.adjust(scr, lambda: mode.setup.od_meas_offset, job.od_meas_mm, "Enter the measured OD")
    yield from op.accept(scr)

    od_r = (mode.thread_od_nom_mm + mode.setup.od_meas_offset) / 2
    yield from op.jog_to(x_mm=od_r + cfg.THRD_C391, what="Touch the C391 gauge to the OD")
    yield from op.accept(scr)
    yield from op.jog_to(x_mm=od_r, what="Touch the cutting tip to the OD")
    yield from op.accept(scr)
    yield from op.jog_to(x_mm=od_r + job.retract_mm, what="Retract X")
    yield from op.accept(scr)
    yield from op.jog_to(z_mm=-job.length_mm, what="Z to the END of the thread")
    yield from op.accept(scr)
    yield from op.jog_to(z_mm=0.0, what="Z to the START of the thread")
    yield from op.accept(scr)

    rpm = round(min(mode.setup.rpm_actual, 0.9 * mode.max_rpm_for_step_rate()))
    yield from op.spindle(rpm)
    while mode.step in (30, 31):
        op.say(f"RUN {mode.next_pass_label}")
        yield from op.tap(scr._btn_ok)
        yield from op.wait_motion(mode, 120.0, mode.next_pass_label)
        if mode.fault:
            raise ScriptError(f"pass stopped: {mode.fault}")
    op.say("Thread complete")
    yield 3 * op.pace


def profile_script(op: Operator, job: ProfileJob):
    win = op.win
    scr, mode = win._profile_screen, win._profile_mode
    yield from op.set_units(job.units_mm)
    yield from op.feed(job.feed_mm_min)
    yield from op.spindle(600)
    yield from op.jog_to(z_mm=job.points[0][0] + 2.0, x_mm=job.stock_r + 3.0, what="Move clear of the stock")
    yield from op.open_mode(3, "Profile / Taper")
    yield from op.jog_to(x_mm=job.stock_r, what="Touch the tool to the stock OD")
    yield from op.accept(scr)
    yield from op.jog_to(x_mm=job.stock_r + job.retract_mm, what="Retract X")
    yield from op.accept(scr)
    yield from op.adjust(scr, lambda: mode.setup.num_points, len(job.points), f"{len(job.points)} profile points")
    yield from op.accept(scr)
    for i, (z, r) in enumerate(job.points, 1):
        yield from op.jog_to(z_mm=z, x_mm=r, what=f"Point {i}: Z {z:g}  R {r:g} mm")
        yield from op.accept(scr)
    yield from op.adjust(scr, lambda: mode.doc_mm, job.doc_mm, f"Depth of cut {job.doc_mm:g} mm")
    op.say("START the profile")
    yield from op.tap(scr._btn_ok)
    yield from op.wait_motion(mode, 600.0, "profile")
    if mode.fault:
        raise ScriptError(f"profile stopped: {mode.fault}")
    op.say("Profile complete")
    yield 3 * op.pace


def radius_script(op: Operator, job: RadiusJob):
    win = op.win
    scr, mode = win._radius_screen, win._radius_mode
    xc = op.counts_per_mm("x")
    yield from op.set_units(job.units_mm)
    yield from op.feed(job.feed_mm_min)
    yield from op.spindle(600)
    yield from op.jog_to(z_mm=job.centre[0] + job.radius_mm + 8.0, x_mm=job.stock_r + 3.0,
                         what="Move clear of the stock")
    yield from op.open_mode(4, "Radius / Sphere")
    yield from op.adjust(scr, lambda: mode.setup.arc_type, 1 if job.external else 0,
                         "External arc" if job.external else "Internal arc")
    yield from op.accept(scr)
    yield from op.adjust(scr, lambda: mode.setup.insert_type, 0 if job.insert == "Round" else 1,
                         f"{job.insert} insert")
    yield from op.accept(scr)
    yield from op.accept(scr, "Confirm the insert size")
    yield from op.jog_to(x_mm=job.stock_r, what="Touch the tool to the stock OD")
    yield from op.accept(scr)
    yield from op.jog_to(x_mm=job.stock_r + job.retract_mm, what="Retract X")
    yield from op.accept(scr)
    yield from op.adjust(scr, lambda: mode.setup.arc_radius_mm, job.radius_mm, f"Arc radius {job.radius_mm:g} mm")
    yield from op.accept(scr)
    yield from op.jog_to(z_mm=job.centre[0], x_mm=job.centre[1], what="Tool to the arc centre")
    yield from op.accept(scr)
    yield from op.adjust(scr, lambda: mode.setup.cut_depth_cnt / xc, job.doc_mm, f"Depth of cut {job.doc_mm:g} mm")
    op.say("START the arc")
    yield from op.tap(scr._btn_ok)
    yield from op.wait_motion(mode, 600.0, "arc")
    if mode.fault:
        raise ScriptError(f"arc stopped: {mode.fault}")
    op.say("Arc complete")
    yield 3 * op.pace


def script_for(op: Operator, job):
    body = {"thread": thread_script, "profile": profile_script, "radius": radius_script}[job.kind]
    yield from body(op, job)
    screen = {"thread": op.win._thread_screen, "profile": op.win._profile_screen,
              "radius": op.win._radius_screen}[job.kind]
    op.say("EXIT to the DRO screen")
    yield from op.tap(screen._btn_exit)
    op.hw.stop_spindle()
    yield Wait(lambda: op.state.spindle_rpm == 0 or True, 1.0, "spindle stop")
