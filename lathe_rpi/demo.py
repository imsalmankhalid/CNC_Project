
"""
MbW Lathe HMI  –  Live Demo  (no hardware required)
====================================================
Launches the full-screen HMI with a MockInterface and drives it with
QTimers to produce continuously changing display values:

    • Z handwheel simulation  → Z DRO digits animate
    • X handwheel simulation  → X DRO digits animate
    • Spindle at ~1 200 RPM   → RPM display animates
    • Potentiometer sweep     → Feed-rate (IPM) display animates
    • Scenario steps every 8 s → demonstrates Z-stop, unit toggle,
                                  memory slots, limit triggers

Run from the lathe_rpi/ directory:

    python demo.py

By default opens in windowed (800×480) mode so you can watch
the display on the desktop.  To force fullscreen on an RPi,
remove the FULLSCREEN override below.
"""

from __future__ import annotations

import os
import sys

# ── Path bootstrap ────────────────────────────────────────────────────────────
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# ── Force windowed mode for desktop demo ─────────────────────────────────────
import config as cfg
cfg.FULLSCREEN = False

# ── Qt imports (must come after path bootstrap) ───────────────────────────────
from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import QApplication

from hal.mock_interface import MockInterface
from core.state_manager import reset_state
from ui.app import MainWindow


# ─────────────────────────────────────────────────────────────────────────────
#  Demo configuration
# ─────────────────────────────────────────────────────────────────────────────

# Z encoder: counts injected per tick and tick interval
_Z_TICK_COUNTS  = 20       # counts per timer tick
_Z_TICK_MS      = 25       # ms between ticks  (20 cnt / 25 ms = 800 cnt/s)
_Z_REVERSE_MS   = 4_000    # reverse Z direction every N ms

# X encoder: counts injected per tick and tick interval
_X_TICK_COUNTS  = 8        # counts per timer tick
_X_TICK_MS      = 35       # ms between ticks
_X_REVERSE_MS   = 6_500    # reverse X direction every N ms

# Spindle: pulse interval in ms
# 1 pulse / revolution  →  50 ms = 1 200 RPM
_SPINDLE_TICK_MS = 50

# Pot sweep: delta applied per tick and tick interval
_POT_TICK_DELTA  = 30
_POT_TICK_MS     = 150

# Scenario step interval
_SCENARIO_MS     = 8_000


# ─────────────────────────────────────────────────────────────────────────────
#  Demo class
# ─────────────────────────────────────────────────────────────────────────────

class LatheDemo:
    """
    Owns all QTimers that inject mock inputs.
    Must be created *after* QApplication exists.
    """

    def __init__(self, hw: MockInterface, window: MainWindow) -> None:
        self._hw     = hw
        self._window = window
        self._state  = window._state

        # Direction trackers (±1)
        self._z_dir = 1
        self._x_dir = 1
        self._pot   = 512
        self._pot_dir = 1

        # Scenario index
        self._scenario = 0
        self._scenarios = [
            self._scene_normal,
            self._scene_z_stop,
            self._scene_unit_toggle,
            self._scene_memory_cycle,
            self._scene_limit_trigger,
            self._scene_clear_limit,
            self._scene_return_normal,
        ]

        # ── Create timers ─────────────────────────────────────────────────────
        self._tmr_z        = self._make_timer(_Z_TICK_MS,       self._tick_z)
        self._tmr_x        = self._make_timer(_X_TICK_MS,       self._tick_x)
        self._tmr_z_rev    = self._make_timer(_Z_REVERSE_MS,    self._reverse_z)
        self._tmr_x_rev    = self._make_timer(_X_REVERSE_MS,    self._reverse_x)
        self._tmr_spindle  = self._make_timer(_SPINDLE_TICK_MS, self._tick_spindle)
        self._tmr_pot      = self._make_timer(_POT_TICK_MS,     self._tick_pot)
        self._tmr_scenario = self._make_timer(_SCENARIO_MS,     self._next_scenario)

        # Print a header
        print()
        print("═" * 60)
        print("  MbW Lathe HMI  –  Live Demo")
        print("  Mock hardware only – no physical controller needed")
        print("═" * 60)
        print()
        print("  Z-axis:  sweeping back & forth every 4 s")
        print("  X-axis:  sweeping back & forth every 6.5 s")
        print("  Spindle: simulated at ~1 200 RPM")
        print("  Feed:    potentiometer sweep (IPM display animates)")
        print(f"  Scenario steps every {_SCENARIO_MS // 1000} s  (see console)")
        print()
        print("  Close the window (or Ctrl-C) to exit.")
        print("─" * 60)

    # ── Timer factory ─────────────────────────────────────────────────────────

    @staticmethod
    def _make_timer(interval_ms: int, slot) -> QTimer:
        t = QTimer()
        t.setInterval(interval_ms)
        t.timeout.connect(slot)
        t.start()
        return t

    # ── Encoder ticks ─────────────────────────────────────────────────────────

    def _tick_z(self) -> None:
        self._hw.simulate_z_encoder(self._z_dir * _Z_TICK_COUNTS)

    def _tick_x(self) -> None:
        self._hw.simulate_x_encoder(self._x_dir * _X_TICK_COUNTS)

    def _reverse_z(self) -> None:
        self._z_dir *= -1
        direction = "→ +Z" if self._z_dir > 0 else "← −Z"
        z_mm = self._state.z_display_mm()
        print(f"[DEMO] Z reverses {direction}  (was {z_mm:+.3f} mm)")

    def _reverse_x(self) -> None:
        self._x_dir *= -1
        direction = "→ +X" if self._x_dir > 0 else "← −X"
        x_mm = self._state.x_display_mm()
        print(f"[DEMO] X reverses {direction}  (was {x_mm:+.3f} mm)")

    # ── Spindle tick ──────────────────────────────────────────────────────────

    def _tick_spindle(self) -> None:
        self._hw.fire_spindle_pulse()

    # ── Pot sweep ─────────────────────────────────────────────────────────────

    def _tick_pot(self) -> None:
        self._pot += self._pot_dir * _POT_TICK_DELTA
        if self._pot >= 1023:
            self._pot = 1023
            self._pot_dir = -1
        elif self._pot <= 0:
            self._pot = 0
            self._pot_dir = 1
        self._hw.set_pot_value(self._pot)

    # ── Scenario steps ────────────────────────────────────────────────────────

    def _next_scenario(self) -> None:
        fn = self._scenarios[self._scenario % len(self._scenarios)]
        fn()
        self._scenario += 1

    def _scene_normal(self) -> None:
        print("\n[DEMO] ─── Scene: Normal DRO operation ───")
        print("         Z and X handwheels simulated, spindle ~1200 RPM")

    def _scene_z_stop(self) -> None:
        """Set a Z auto-stop at the current Z position."""
        st = self._state
        st.mem_stop_z[st.active_mem_z] = st.mtr_pos_z
        z_mm = st.z_display_mm()
        print(f"\n[DEMO] ─── Scene: Z auto-stop SET at {z_mm:+.3f} mm ───")
        print("         Z-STOP panel should now show position value")

    def _scene_unit_toggle(self) -> None:
        """Switch from mm to inch."""
        self._state.unit_mm = not self._state.unit_mm
        unit = "mm" if self._state.unit_mm else "in"
        print(f"\n[DEMO] ─── Scene: Unit toggle → {unit} ───")
        print(f"         DRO labels should now read in {'millimetres' if self._state.unit_mm else 'inches'}")

    def _scene_memory_cycle(self) -> None:
        """Cycle to the next memory slot."""
        st = self._state
        old = st.active_mem_z
        st.active_mem_z = (st.active_mem_z + 1) % 3
        print(f"\n[DEMO] ─── Scene: Z memory M{old + 1} → M{st.active_mem_z + 1} ───")
        print("         Badge label on DRO should change to new slot")

    def _scene_limit_trigger(self) -> None:
        """Simulate a Z+ limit switch hit."""
        self._hw.trigger_limit("Z", "+", True)
        print("\n[DEMO] ─── Scene: Z+ limit triggered ───")
        print("         Z+ indicator in LIMITS panel should go red ⬛")

    def _scene_clear_limit(self) -> None:
        """Clear the limit and zero out the position."""
        self._hw.trigger_limit("Z", "+", False)
        st = self._state
        # Reset zero reference for the current memory slot
        st.mem_offset_z[st.active_mem_z] = st.mtr_pos_z
        print("\n[DEMO] ─── Scene: Z+ limit cleared + Z zeroed ───")
        print("         Z+ indicator back to ◉,  Z DRO resets to +0.000")

    def _scene_return_normal(self) -> None:
        """Restore mm units if we're in inch."""
        if not self._state.unit_mm:
            self._state.unit_mm = True
            print("\n[DEMO] ─── Scene: Units restored to mm ───")
        else:
            print("\n[DEMO] ─── Scene: Looping back to top ───")
        # Reset scenario counter
        self._scenario = 0


# ─────────────────────────────────────────────────────────────────────────────
#  Simulated machining jobs  (python demo.py --job thread|sphere|profile)
# ─────────────────────────────────────────────────────────────────────────────

XC = cfg.X_MTR_CNT_PER_REV / cfg.X_PITCH
ZC = cfg.Z_MTR_CNT_PER_REV / cfg.Z_PITCH


def setup_thread_job(tm, state, size="M10x1.5", length_mm=12.0) -> None:
    """Threading job as if the wizard had been completed (axis at X=0)."""
    from modes.threading_mode import THREAD_TABLE
    s = tm.setup
    s.size_idx = [t[0] for t in THREAD_TABLE].index(size)
    s.tip_pos = int(round(THREAD_TABLE[s.size_idx][2] / 2 * XC))
    s.c391_offset = s.tip_pos + int(round(cfg.THRD_C391 * XC))
    tm._calc_thread_params()
    s.x_retract, s.z_start, s.z_end = s.tip_pos + int(1.5 * XC), 0, -int(length_mm * ZC)
    state.mtr_pos_x, state.mtr_pos_z = s.x_retract, 0
    tm.step = 30


def setup_sphere_job(rm, state) -> None:
    s = rm.setup
    s.arc_type, s.insert_type, s.insert_rad_mm, s.arc_radius_mm = 1, 1, 0.79375, 8.0
    s.arc_centre_z, s.arc_centre_x = 0, 0                     # ball centred on the axis
    s.stock_rad_cnt, s.x_retract_cnt = int(10 * XC), int(11.5 * XC)
    s.cut_depth_cnt = int(0.6 * XC)
    rm._calc_arc_passes()
    state.mtr_pos_x, state.mtr_pos_z = s.x_retract_cnt, int(12 * ZC)
    rm.step = 20


def setup_profile_job(pm, state) -> None:
    s = pm.setup
    s.stock_od_mm = 20.0
    s.stock_rad_cnt, s.x_retract_cnt = int(10 * XC), int(11.5 * XC)
    pts = [(0, 6), (-4, 6), (-9, 8.5), (-13, 8.5), (-14, 5), (-18, 5), (-19, 9)]  # (z, radius) mm
    s.num_points = len(pts)
    for i, (z, r) in enumerate(pts):
        s.z_pos[i], s.x_rad[i] = int(z * ZC), int(r * XC)
    s.cut_depth_cnt = int(0.8 * XC)
    pm._calc_offsets()
    state.mtr_pos_x, state.mtr_pos_z = s.x_retract_cnt, 0
    pm.step = 20


def run_job(window, hw, job: str, shot_dir: str | None) -> None:
    """Start a simulated job in the real HMI and keep pressing RUN until it is done."""
    st = window._state
    hw.set_pot_value(380)                                        # ~480 mm/min feed
    if job == "thread":
        hw.start_spindle(300, jitter_us=100, rpm_noise=0.005)
        window._on_mode_selected(1)
        mode, screen = window._thread_mode, window._thread_screen
        setup_thread_job(mode, st)
    elif job == "sphere":
        window._on_mode_selected(4)
        mode, screen = window._radius_mode, window._radius_screen
        setup_sphere_job(mode, st)
    else:
        window._on_mode_selected(3)
        mode, screen = window._profile_mode, window._profile_screen
        setup_profile_job(mode, st)
    mode._notify()

    def press_run() -> None:
        if mode._motion_thread is not None and mode._motion_thread.is_alive():
            return
        ready = mode.step in (30, 31) and st.spindle_rpm > 0 if job == "thread" else mode.step == 20
        if ready:
            mode.confirm()

    run = QTimer(window)
    run.timeout.connect(press_run)
    run.start(500)
    window._job_timers = [run]
    if shot_dir:
        os.makedirs(shot_dir, exist_ok=True)
        n = [0]

        def shot() -> None:
            n[0] += 1
            window.grab().save(os.path.join(shot_dir, f"{job}_{n[0]:03d}.png"))

        t = QTimer(window)
        t.timeout.connect(shot)
        t.start(1500)
        window._job_timers.append(t)
    print(f"[DEMO] {job} job running on SimInterface - watch the work view (tap it to toggle)")


# ─────────────────────────────────────────────────────────────────────────────
#  Animation benchmark  (python demo.py --bench)
# ─────────────────────────────────────────────────────────────────────────────

def bench(rounds: int = 4, passes: int = 3, rpm: float = 450.0) -> int:
    """Run identical threading passes with the work view off and on (alternating, several
    rounds) and compare spindle-sync lag from the trace.  Run on the Pi to decide."""
    import logging
    import statistics
    import time
    from core.spindle import SpindleMonitor
    from hal.sim_interface import SimInterface
    from log_setup import parse_kv
    from modes.threading_mode import ThreadingMode
    from ui.work_view import WorkView

    app = QApplication.instance() or QApplication(sys.argv[:1])
    records = []

    class Grab(logging.Handler):
        def emit(self, record):
            records.append(parse_kv(record.getMessage()))

    root = logging.getLogger()
    root.addHandler(Grab())
    root.setLevel(logging.DEBUG)
    lags = {False: [], True: []}
    frames = {False: [], True: []}
    faults = []
    for _ in range(rounds):
        for anim in (False, True):
            records.clear()
            state = reset_state()
            hw = SimInterface()
            hw.initialise()
            SpindleMonitor(hw).start()
            hw.start_spindle(rpm, jitter_us=100)
            time.sleep(0.6)
            tm = ThreadingMode(hw)
            tm.enter()
            setup_thread_job(tm, state, length_mm=10.0)
            view = None
            if anim:                                     # "off" = no view object at all, as in the HMI
                WorkView.paused = False
                view = WorkView(tm)
                view.resize(760, 220)
                view.show()
            for _ in range(passes):
                tm._launch_pass()
                while tm._motion_thread.is_alive():
                    app.processEvents()
                    time.sleep(0.002)
            if view:
                view.close()
            hw.shutdown()
            faults += [tm.fault] if tm.fault else []
            lags[anim] += [float(kv["lag_ms"]) for ev, kv in records if ev == "thread.sync"]
            if view and view._frames:
                frames[True].append((view._ms_sum / view._frames, view._ms_max))

    def p90(xs):
        return sorted(xs)[int(0.9 * (len(xs) - 1))]

    print(f"\nThreading sync: {rounds} rounds x {passes} passes per setting, {rpm:.0f} rpm, M10x1.5, SimInterface")
    print(f"{'work view':<10} {'passes':>7} {'median lag ms':>14} {'p90 lag ms':>11}")
    for anim in (False, True):
        xs = lags[anim]
        print(f"{'on' if anim else 'off':<10} {len(xs):>7} {statistics.median(xs):>14.2f} {p90(xs):>11.2f}")
    frame_avg = statistics.mean(a for a, _ in frames[True])
    frame_max = max(m for _, m in frames[True])
    print(f"frames: avg {frame_avg:.2f} ms, worst {frame_max:.2f} ms (budget {cfg.ANIMATION_MAX_FRAME_MS} ms;"
          f" {'CPU time' if sys.platform.startswith('linux') else 'wall time incl. GIL waits'})")
    added = statistics.median(lags[True]) - statistics.median(lags[False])
    # Worst frame is exact CPU time on Linux; elsewhere it includes GIL waits, so use the mean.
    frame_cost = frame_max if sys.platform.startswith("linux") else frame_avg
    keep = added <= 2.0 and frame_cost <= cfg.ANIMATION_MAX_FRAME_MS and not faults
    print(f"\nWork view changes median sync lag by {added:+.2f} ms"
          + (f"; faults: {faults}" if faults else "") + " -> "
          + ("KEEP animations" if keep else "DISABLE: set ANIMATION_ENABLED = False in config.py"))
    return 0 if keep else 1


# ─────────────────────────────────────────────────────────────────────────────
#  Entry point
# ─────────────────────────────────────────────────────────────────────────────

def main() -> None:
    import argparse
    ap = argparse.ArgumentParser(description="MbW Lathe HMI demo (no hardware)")
    ap.add_argument("--job", choices=("thread", "sphere", "profile"),
                    help="run a simulated machining job with the live work view")
    ap.add_argument("--shot", metavar="DIR", help="with --job: save a screenshot every 1.5 s")
    ap.add_argument("--bench", action="store_true",
                    help="measure whether the work view disturbs thread sync timing")
    args = ap.parse_args()

    if args.bench:
        sys.exit(bench())

    # Fresh machine state so everything starts at zero
    reset_state()

    if args.job:
        from hal.sim_interface import SimInterface
        hw = SimInterface()
    else:
        hw = MockInterface()
    hw.initialise()

    # Start Qt
    app = QApplication(sys.argv[:1])
    app.setApplicationName("MbW Lathe Demo")

    # Build the window with injected hardware
    window = MainWindow(hw=hw)
    window.setWindowTitle("MbW Lathe HMI  –  Live Demo  (Mock Hardware)")
    window.resize(cfg.DISPLAY_WIDTH, cfg.DISPLAY_HEIGHT)    # the real panel size
    window.show()

    if args.job:
        run_job(window, hw, args.job, args.shot)
    else:
        _demo = LatheDemo(hw, window)  # noqa: F841  (kept alive by reference)

    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
