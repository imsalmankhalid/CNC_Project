"""End-to-end wizard tests: drive confirm()/select_*() like the touch screen, run the
background motion thread to completion or abort it, and check the trace."""

import pytest

import config as cfg
from modes import threading_mode
from modes.profile_mode import ProfileMode
from modes.radius_mode import RadiusMode
from modes.threading_mode import ThreadingMode
from tests.test_threading_passes import Spindle

XC = cfg.X_MTR_CNT_PER_REV / cfg.X_PITCH
ZC = cfg.Z_MTR_CNT_PER_REV / cfg.Z_PITCH
BASE = 20_000


def _at(state, z_mm=None, x_cnt=None):
    if z_mm is not None:
        state.mtr_pos_z = int(round(z_mm * ZC))
    if x_cnt is not None:
        state.mtr_pos_x = x_cnt


def _finish(mode, timeout=30.0):
    mode._motion_thread.join(timeout)
    assert not mode._motion_thread.is_alive(), "motion thread did not finish"


# ── Profile ───────────────────────────────────────────────────────────────────

def _profile_to_step_20(hw, state):
    pm = ProfileMode(hw)
    pm.enter()
    _at(state, 0, BASE)
    pm.confirm()                                        # 0: stock touched
    _at(state, x_cnt=BASE + 10)
    pm.confirm()
    assert pm.step == 4, "retract < 1 mm above stock must be refused"
    _at(state, x_cnt=BASE + int(2 * XC))
    pm.confirm()                                        # 4: retract
    for _ in range(3):
        pm.select_prev()
    assert pm.setup.num_points == 2, "minimum 2 points"
    pm.select_next()
    pm.confirm()                                        # 7: 3 points
    for z_mm, depth_mm in [(0, 1.0), (-1, 1.0), (-2, 0.5)]:
        _at(state, z_mm, BASE - int(depth_mm * XC))
        pm.confirm()                                    # 10: each point
    assert pm.step == 20
    return pm


def test_profile_wizard_runs_to_completion(hw_state, monkeypatch, trace):
    hw, state = hw_state
    monkeypatch.setattr("modes.profile_mode.time.sleep", lambda _s: None)
    pm = _profile_to_step_20(hw, state)
    doc, passes = pm.setup.cut_depth_cnt, pm.setup.pass_total
    pm.select_next()
    assert pm.setup.cut_depth_cnt > doc and pm.setup.pass_total <= passes, "DOC change re-plans"
    pm.select_prev()
    state.feed_rate_mm = 1e9
    pm.confirm()                                        # 20: launch
    _finish(pm)
    assert pm.step == 40 and not pm.fault
    assert state.mtr_pos_x == pm.setup.x_retract_cnt and not state.auto_motion
    assert len(trace("profile.pass")) == pm.setup.pass_total


def test_profile_exit_mid_run_aborts(hw_state, trace):
    hw, state = hw_state
    pm = _profile_to_step_20(hw, state)
    state.feed_rate_mm = cfg.FEED_RATE_MIN_MM            # slow enough to interrupt
    pm.confirm()
    pm._motion_thread.join(0.1)
    pm.exit()
    _finish(pm)
    assert pm.step == 50 and pm.fault == "aborted" and not state.auto_motion
    assert trace("motion.fault")[0]["reason"] == "aborted"


# ── Radius ────────────────────────────────────────────────────────────────────

def _radius_to_step_20(hw, state):
    rm = RadiusMode(hw)
    state.unit_mm = True                                # +/- steps below are metric
    rm.enter()
    rm.select_next(); rm.select_prev(); rm.select_next()
    assert rm.arc_type_label == "External Radius"
    rm.confirm()                                        # 0: external
    rm.select_next()
    assert rm.insert_type_label == "Diamond"
    rm.confirm()                                        # 2: insert type
    assert rm.setup.insert_rad_mm == pytest.approx(0.79375)
    rm.confirm()                                        # 4: insert size
    _at(state, 0, BASE + int(4 * XC))
    rm.confirm()                                        # 7: stock 4 mm above centre
    _at(state, x_cnt=BASE + int(10 * XC))
    rm.confirm()                                        # 10: retract
    for _ in range(30):
        rm.select_prev()
    assert rm.setup.arc_radius_mm == 1.0, "radius floor is 1 mm"
    rm.select_next(); rm.select_next()
    assert rm.setup.arc_radius_mm == pytest.approx(2.0)
    rm.confirm()                                        # 13: R = 2 mm
    _at(state, 0, BASE)
    rm.confirm()                                        # 16: centre
    assert rm.step == 20
    return rm


def test_radius_wizard_runs_to_completion(hw_state, monkeypatch, trace):
    hw, state = hw_state
    monkeypatch.setattr("modes.radius_mode.time.sleep", lambda _s: None)
    rm = _radius_to_step_20(hw, state)
    n = rm.setup.pass_total
    rm.select_prev()
    assert rm.setup.pass_total >= n, "smaller DOC re-plans to more passes"
    rm.select_next()
    state.feed_rate_mm = 1e9
    rm.confirm()                                        # 20: launch
    _finish(rm)
    assert rm.step == 40 and not rm.fault
    assert state.mtr_pos_x == rm.setup.x_retract_cnt
    plan = trace("radius.plan")[-1]
    assert plan["type"] == "ext" and float(plan["rp"]) == pytest.approx(2.0 + 0.79375)
    assert len(trace("radius.pass")) == rm.setup.pass_total


def test_radius_exit_mid_run_aborts(hw_state):
    hw, state = hw_state
    rm = _radius_to_step_20(hw, state)
    state.feed_rate_mm = cfg.FEED_RATE_MIN_MM
    rm.confirm()
    rm._motion_thread.join(0.1)
    rm.exit()
    _finish(rm)
    assert rm.step == 50 and rm.fault == "aborted" and not state.auto_motion


# ── Threading ─────────────────────────────────────────────────────────────────

def test_threading_wizard_first_pass(hw_state, monkeypatch, trace):
    hw, state = hw_state
    state.unit_mm = True                                # +/- OD step below is 0.01 mm
    monkeypatch.setattr(cfg, "MAX_STEP_RATE_HZ", 1e9)
    tm = ThreadingMode(hw)
    tm.enter()
    for _ in range(6):
        tm.select_next()
    tm.select_prev()
    assert tm.current_thread_name == "M5x0.8"
    tm.confirm()                                        # 0: size
    tm.select_next(); tm.select_prev(); tm.select_next()
    assert tm.current_material == "Brass"
    tm.confirm()                                        # 2: material
    tm.select_next()
    assert tm.current_tool == "Carbide"
    tm.confirm()                                        # 4: tool
    tm.select_next(); tm.select_next(); tm.select_prev()
    assert tm.setup.od_meas_offset == pytest.approx(0.01)
    tm.confirm()                                        # 6: measured OD
    _at(state, 0, BASE + int(round(cfg.THRD_C391 * XC)))
    tm.confirm()                                        # 8: C391
    _at(state, x_cnt=BASE)
    tm.confirm()                                        # 11: tip
    assert tm.step == 20, tm.fault
    _at(state, x_cnt=BASE + int(2 * XC))
    tm.confirm()                                        # 20: retract
    _at(state, z_mm=-6)
    tm.confirm()                                        # 22: Z end
    _at(state, z_mm=0)
    tm.confirm()                                        # 24: Z start
    assert tm.step == 30 and tm.next_pass_label == "Scratch"
    with Spindle(hw, state, rpm=600):
        tm.confirm()                                    # 30: run scratch pass
        _finish(tm)
        assert tm.step == 31 and not tm.fault
        tm.confirm()                                    # 31: run pass 1
        _finish(tm)
    assert tm.setup.pass_num == 2 and tm.next_pass_label.startswith("Pass 2/")
    assert [p["label"] for p in trace("thread.pass")] == ["Scratch", f"Pass_1/{tm.setup.nap}"]
    assert trace("thread.plan")[-1]["size"] == "M5x0.8"


def test_threading_exit_tool_leaves_mode(hw_state):
    hw, state = hw_state
    tm = ThreadingMode(hw)
    tm.enter()
    tm.confirm(); tm.confirm()
    tm.select_next(); tm.select_next()
    assert tm.current_tool == "Exit"
    tm.confirm()
    assert not tm.active


def test_threading_without_index_pulse_faults(hw_state, monkeypatch, trace):
    hw, state = hw_state
    monkeypatch.setattr(threading_mode, "INDEX_TIMEOUT_S", 0.2)
    tm = ThreadingMode(hw)
    tm.enter()
    s = tm.setup
    s.tip_pos, s.c391_offset = BASE, BASE + int(round(cfg.THRD_C391 * XC))
    tm._calc_thread_params()
    s.x_retract, s.z_start, s.z_end = BASE + int(2 * XC), 0, -int(6 * ZC)
    state.mtr_pos_x, state.spindle_rpm = s.x_retract, 300.0
    tm._run_thread_pass()
    assert tm.fault == "no spindle index pulse" and s.pass_num == 0
    assert state.mtr_pos_x == s.tip_pos + s.schedule[0][1], "stopped at depth, before the cut"
    assert trace("motion.fault")[0]["reason"] == "no_spindle_index_pulse"
