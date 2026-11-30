"""Realism tests: real step time, backlash, physical limit switches and an imperfect
spindle (SimInterface), with the real SpindleMonitor - judged through the debug trace."""

import time

import pytest

import config as cfg
from core.motion_controller import MotionController
from core.spindle import SpindleMonitor
from hal.sim_interface import SimInterface
from modes.base_mode import BaseMode
from modes.profile_mode import ProfileMode
from modes.radius_mode import RadiusMode
from modes.threading_mode import THREAD_TABLE, ThreadingMode

XC = cfg.X_MTR_CNT_PER_REV / cfg.X_PITCH
ZC = cfg.Z_MTR_CNT_PER_REV / cfg.Z_PITCH
TIP = 10_000
M10 = [t[0] for t in THREAD_TABLE].index("M10x1.5")


@pytest.fixture
def sim(state):
    hw = SimInterface()
    hw.initialise()
    SpindleMonitor(hw).start()
    yield hw
    hw.shutdown()


def _thread_job(hw, state, length_mm=4.0, start_pass=-1):
    tm = ThreadingMode(hw)
    tm.enter()
    s = tm.setup
    s.size_idx, s.tip_pos = M10, TIP
    s.c391_offset = TIP + int(round(cfg.THRD_C391 * XC))
    tm._calc_thread_params()
    s.x_retract, s.z_start, s.z_end = TIP + int(2 * XC), 0, -int(length_mm * ZC)
    state.mtr_pos_x, state.mtr_pos_z = s.x_retract, 0
    s.pass_num = start_pass % len(s.schedule)
    return tm


def _wait_rpm(state, rpm, tol=0.05):
    end = time.monotonic() + 3.0
    while time.monotonic() < end and abs(state.spindle_rpm - rpm) > tol * rpm:
        time.sleep(0.01)
    assert abs(state.spindle_rpm - rpm) <= tol * rpm, "SpindleMonitor did not lock on"


def test_thread_sync_with_noisy_spindle_and_real_step_time(sim, state, trace):
    sim.start_spindle(400, jitter_us=150, rpm_noise=0.01)
    _wait_rpm(state, 400)
    tm = _thread_job(sim, state)
    tm._run_thread_pass()
    assert not tm.fault, tm.fault
    (sync,) = trace("thread.sync")
    assert int(sync["missed"]) == 0
    assert float(sync["lag_ms"]) < 25.0
    # Index timestamps come from a Python thread (like gpiozero callbacks): a few ms latency.
    assert 360 < float(sync["rpm_lo"]) <= float(sync["rpm_hi"]) < 440


def test_trace_exposes_hal_slower_than_config_claims(sim, state, trace):
    """config says 10 kHz; the HAL really manages ~2.5 kHz.  The pass is allowed
    (RPM below the configured limit) but the trace must show Z falling behind."""
    sim.step_us = 400.0
    sim.start_spindle(450)
    _wait_rpm(state, 450)
    tm = _thread_job(sim, state)
    assert 450 < tm.max_rpm_for_step_rate(), "configured limit lets this pass run"
    tm._run_thread_pass()
    (sync,) = trace("thread.sync")
    assert float(sync["lag_ms"]) > 50.0, "trace must reveal the HAL cannot keep up"


def test_missed_index_pulses_from_sensor(sim, state, trace):
    sim.start_spindle(400, drop_every=3)
    _wait_rpm(state, 400, tol=0.6)
    tm = _thread_job(sim, state, length_mm=8.0)
    tm._run_thread_pass()
    assert not tm.fault, tm.fault
    (sync,) = trace("thread.sync")
    # A pulse that also arrives late (busy desktop) is bridged as "glitches" instead.
    assert int(sync["missed"]) + int(sync.get("glitches", 0)) >= 1
    assert float(sync["lag_ms"]) < 25.0


def test_backlash_taken_up_identically_every_pass(state, trace):
    """Each pass must start the cut from the same physical Z although the carriage
    reversed (return stroke) in between - otherwise passes land in different grooves."""
    sim = SimInterface(backlash={"Z": 40, "X": 15})
    sim.initialise()
    SpindleMonitor(sim).start()
    try:
        sim.start_spindle(400)
        _wait_rpm(state, 400)
        tm = _thread_job(sim, state, start_pass=-2)          # both spring passes: same offset
        starts = []
        real_cut = tm._cut_synced
        tm._cut_synced = lambda *a: (starts.append(sim.physical["Z"]), real_cut(*a))
        for _ in range(2):
            tm._run_thread_pass()
            assert not tm.fault, tm.fault
        assert starts[0] == starts[1]
    finally:
        sim.shutdown()


def test_profile_feed_is_achieved_with_real_step_time(sim, state, trace):
    pm = ProfileMode(sim)
    pm.enter()
    s = pm.setup
    s.stock_rad_cnt, s.x_retract_cnt, s.num_points = 20_000, 20_000 + int(2 * XC), 2
    s.z_pos[0], s.x_rad[0] = 0, 20_000 - int(0.3 * XC)
    s.z_pos[1], s.x_rad[1] = -int(3 * ZC), 20_000 - int(0.3 * XC)
    pm._calc_offsets()
    state.mtr_pos_x, state.feed_rate_mm = s.x_retract_cnt, 120.0
    pm._run_profile()
    assert pm.step == 40, pm.fault
    for p in trace("profile.pass"):
        assert float(p["feed"]) == pytest.approx(float(p["feed_set"]), rel=0.10)


def test_infeasible_feed_is_reported_not_hidden(sim, state, trace):
    sim.step_us = 500.0                                       # 2 kHz -> ~213 mm/min on Z
    pm = ProfileMode(sim)
    pm.enter()
    s = pm.setup
    s.stock_rad_cnt, s.x_retract_cnt, s.num_points = 20_000, 20_000 + int(2 * XC), 2
    s.z_pos[0], s.x_rad[0] = 0, 20_000 - int(0.2 * XC)
    s.z_pos[1], s.x_rad[1] = -int(1.5 * ZC), 20_000 - int(0.2 * XC)
    pm._calc_offsets()
    state.mtr_pos_x, state.feed_rate_mm = s.x_retract_cnt, 600.0
    pm._run_profile()
    p = trace("profile.pass")[-1]
    assert float(p["feed"]) < 0.5 * float(p["feed_set"]), "trace shows the HAL caps the feed"


def test_physical_limit_switch_stops_arc(state, trace):
    sim = SimInterface(step_us=0.0, limits={("X", "+"): int(9 * XC)})
    sim.initialise()
    rm = RadiusMode(sim)
    rm.enter()
    s = rm.setup
    s.arc_type, s.insert_rad_mm, s.arc_radius_mm = 1, 0.5, 12.0
    s.stock_rad_cnt, s.x_retract_cnt = int(8 * XC), int(8.5 * XC)
    assert rm._calc_arc_passes()
    state.mtr_pos_x = s.x_retract_cnt
    sim.physical["X"] = state.mtr_pos_x
    state.feed_rate_mm = 1e9

    mc = MotionController(sim)
    real_step = rm._step

    def step_and_poll(axis, n):
        real_step(axis, n)
        mc._check_limits()          # the motion thread polls limits on the real machine

    rm._step = step_and_poll
    rm._run_arc()
    assert rm.step == 50 and "X limit" in rm.fault
    (fault,) = trace("motion.fault")
    assert abs(int(fault["x"]) - 9 * XC) <= BaseMode.MOVE_CHUNK
