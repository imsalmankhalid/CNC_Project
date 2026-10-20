"""Threading pass schedule and spindle-synchronised cutting (mock HAL + simulated spindle)."""

import math
import threading
import time

import pytest

import config as cfg
from modes.threading_mode import THREAD_TABLE, ThreadingMode

XC = cfg.X_MTR_CNT_PER_REV / cfg.X_PITCH
ZC = cfg.Z_MTR_CNT_PER_REV / cfg.Z_PITCH
TIP = 10_000
M10 = [t[0] for t in THREAD_TABLE].index("M10x1.5")


class Spindle:
    """Publishes index pulses into MachineState like SpindleMonitor does."""

    def __init__(self, hw, state, rpm):
        self.hw, self.state, self.period_s = hw, state, 60.0 / rpm
        state.spindle_rpm = rpm
        self.pulses = []
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        while not self._stop.wait(self.period_s):
            now = self.hw.micros()
            self.pulses.append(now)
            self.state.spindle_index_time_us = now

    def __enter__(self):
        self._t.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._t.join()


def _ready(hw, state, length_mm=2.0):
    tm = ThreadingMode(hw)
    tm.enter()
    s = tm.setup
    s.size_idx = M10
    s.tip_pos = TIP
    s.c391_offset = TIP + int(round(cfg.THRD_C391 * XC))
    tm._calc_thread_params()
    s.x_retract = TIP + int(2 * XC)
    s.z_start = 0
    s.z_end = -int(length_mm * ZC)           # cut towards the chuck
    state.mtr_pos_x, state.mtr_pos_z = s.x_retract, 0
    tm.step = 30
    return tm


def test_full_depth_matches_arduino_formula(hw_state):
    hw, state = hw_state
    tm = _ready(hw, state)
    _n, p, od, _t, pd = THREAD_TABLE[M10]
    expected_mm = od / 2 - pd / 2 + math.sqrt(3) / 4 * p
    assert tm.setup.infeed_total == pytest.approx(-expected_mm * XC, abs=1)


def test_schedule_is_degressive_with_flank_offset(hw_state):
    hw, state = hw_state
    tm = _ready(hw, state)
    s = tm.setup
    assert s.nap == int(72 * 1.5 / 25.4) + 4
    labels = [l for l, _, _ in s.schedule]
    assert labels[0] == "Scratch" and labels[-1].startswith("Spring")
    assert len(s.schedule) == 1 + s.nap + s.auto_spring

    cuts = s.schedule[1:1 + s.nap]
    depths = [abs(d) for _, d, _ in cuts]
    assert depths[0] == pytest.approx(abs(s.infeed_total) * math.sqrt(0.3) / math.sqrt(s.nap - 1), abs=1)
    assert depths[-1] == abs(s.infeed_total)
    assert depths == sorted(depths)
    # Constant chip area: depth^2 grows linearly with the pass number from pass 2.
    unit = depths[-1] ** 2 / (s.nap - 1)
    for n, d in enumerate(depths[1:], start=2):
        assert d * d / (n - 1) == pytest.approx(unit, rel=0.02)

    tan = math.tan(math.radians(cfg.THRD_ANG))
    for _, d, off in cuts:
        assert off == pytest.approx((s.infeed_total - d) * ZC / XC * tan, abs=2)
    assert cuts[-1][2] == 0
    assert all(off == 0 for _, _, off in s.schedule[-s.auto_spring:])


def test_passes_cut_absolute_depth_and_finish(hw_state, monkeypatch):
    hw, state = hw_state
    monkeypatch.setattr(cfg, "MAX_STEP_RATE_HZ", 1e9)
    tm = _ready(hw, state)
    s = tm.setup
    deepest = []
    real_step = tm._step

    def spy(axis, counts):
        real_step(axis, counts)
        if axis == "X":
            deepest[-1] = min(deepest[-1], state.mtr_pos_x)

    monkeypatch.setattr(tm, "_step", spy)
    with Spindle(hw, state, rpm=1200):
        while tm.step != 40:
            deepest.append(state.mtr_pos_x)
            tm._run_thread_pass()
            assert not tm.fault, tm.fault
            assert tm.step in (31, 40)
    assert [d - TIP for d in deepest] == [d for _, d, _ in s.schedule]
    assert s.pass_num == len(s.schedule) and s.spring_count == s.auto_spring
    assert (state.mtr_pos_x, state.mtr_pos_z) == (s.x_retract, s.z_start)


def test_z_starts_on_index_and_tracks_spindle(hw_state, monkeypatch):
    hw, state = hw_state
    monkeypatch.setattr(cfg, "MAX_STEP_RATE_HZ", 1e9)
    tm = _ready(hw, state, length_mm=4.0)
    s = tm.setup
    s.pass_num = len(s.schedule) - 1          # last spring pass: zero Z offset
    samples = []
    real_step = tm._step
    cutting = {"on": False}

    def spy(axis, counts):
        real_step(axis, counts)
        if axis == "Z" and cutting["on"]:
            samples.append((hw.micros(), state.mtr_pos_z))

    real_cut = tm._cut_synced

    def cut(*a):
        cutting["on"] = True
        real_cut(*a)
        cutting["on"] = False

    monkeypatch.setattr(tm, "_step", spy)
    monkeypatch.setattr(tm, "_cut_synced", cut)
    with Spindle(hw, state, rpm=600) as sp:
        tm._run_thread_pass()
    assert not tm.fault
    t0 = samples[0][0]
    start = max(i for i, p in enumerate(sp.pulses) if p <= t0)
    assert t0 - sp.pulses[start] < 5_000, "Z must start right after an index pulse"
    cpr = tm.counts_per_spindle_rev()
    pulses = sp.pulses[start:]
    for t, z in samples:
        # Spindle revolutions since the start pulse, from the real pulse times.
        k = max(i for i, p in enumerate(pulses) if p <= t)
        span = pulses[k + 1] - pulses[k] if k + 1 < len(pulses) else pulses[k] - pulses[k - 1]
        revs = k + (t - pulses[k]) / span
        assert abs(abs(z - s.z_start) - revs * cpr) < 0.15 * cpr, "Z lost sync with spindle"


def test_no_spindle_or_too_fast_faults(hw_state):
    hw, state = hw_state
    tm = _ready(hw, state)
    state.spindle_rpm = 0
    tm._run_thread_pass()
    assert tm.fault == "spindle not turning" and tm.setup.pass_num == 0
    state.spindle_rpm = tm.max_rpm_for_step_rate() + 10
    tm._run_thread_pass()
    assert "RPM too high" in tm.fault and tm.setup.pass_num == 0


def test_confirm_runs_next_pass_from_step_31(hw_state, monkeypatch):
    hw, state = hw_state
    tm = _ready(hw, state)
    launched = []
    monkeypatch.setattr(tm, "_launch_pass", lambda: launched.append(tm.step))
    tm.step = 31
    tm.confirm()
    assert launched == [31]


def test_short_thread_rejected(hw_state):
    hw, state = hw_state
    tm = _ready(hw, state)
    tm.step = 24
    state.mtr_pos_z = tm.setup.z_end + int(1 * ZC)
    tm.confirm()
    assert tm.step == 24 and tm.fault


def test_rpm_recommendation_uses_tool_factor_and_limits(hw_state):
    hw, state = hw_state
    tm = _ready(hw, state)
    hss = tm.setup.rpm_actual
    tm.setup.tool_idx = 1     # carbide
    tm._calc_thread_params()
    assert tm.setup.rpm_actual >= hss
    assert tm.setup.rpm_actual <= min(cfg.SPNDL_RPM_MAX * 0.8, tm.max_rpm_for_step_rate())
