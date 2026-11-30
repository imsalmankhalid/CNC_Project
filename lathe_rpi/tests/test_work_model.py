"""WorkModel (live work view data) fed with coarse position snapshots during real runs:
the carved part must match the target geometry, like the screen shows it."""

import math

import pytest

import config as cfg
from demo import setup_profile_job, setup_sphere_job, setup_thread_job
from modes.profile_mode import ProfileMode
from modes.radius_mode import RadiusMode
from modes.threading_mode import ThreadingMode
from tests.test_threading_passes import Spindle
from ui.work_model import WorkModel

SAMPLE_EVERY = 40        # snapshots per N steps: coarse, like a 10 Hz UI timer
XC = cfg.X_MTR_CNT_PER_REV / cfg.X_PITCH


def _run_sampled(mode, state, monkeypatch, run):
    model = WorkModel(mode)
    model.update(state)
    real_step, n = mode._step, [0]

    def spy(axis, counts):
        real_step(axis, counts)
        n[0] += 1
        if n[0] % SAMPLE_EVERY == 0:
            model.update(state)

    monkeypatch.setattr(mode, "_step", spy)
    monkeypatch.setattr("modes.base_mode.time.sleep", lambda _s: None)
    run()
    model.update(state)
    return model


def test_sphere_is_carved_to_the_ball(hw_state, monkeypatch):
    hw, state = hw_state
    rm = RadiusMode(hw)
    rm.enter()
    setup_sphere_job(rm, state)
    state.feed_rate_mm = 1e9
    model = _run_sampled(rm, state, monkeypatch, rm._run_arc)
    assert rm.step == 40
    R, r_ins = rm.setup.arc_radius_mm, rm.setup.insert_rad_mm
    checked = 0
    for i, r in enumerate(model.env):
        z = model.env_z(i)
        if 0.5 <= z <= R - 0.5:                       # front hemisphere, away from the poles
            assert r == pytest.approx(math.sqrt(R * R - z * z), abs=0.08), f"z={z:.2f}"
            checked += 1
    assert checked > 50


def test_profile_is_carved_to_the_target(hw_state, monkeypatch):
    hw, state = hw_state
    pm = ProfileMode(hw)
    pm.enter()
    setup_profile_job(pm, state)
    state.feed_rate_mm = 1e9
    model = _run_sampled(pm, state, monkeypatch, pm._run_profile)
    assert pm.step == 40
    tz = [z for z, _ in model.job.target]
    for i, r in enumerate(model.env):
        z = model.env_z(i)
        if min(tz) + 0.2 < z < max(tz) - 0.2:
            for (z0, r0), (z1, r1) in zip(model.job.target, model.job.target[1:]):
                if min(z0, z1) <= z <= max(z0, z1) and z0 != z1:
                    expect = r0 + (r1 - r0) * (z - z0) / (z1 - z0)
                    steep = abs(r1 - r0) / abs(z1 - z0) > 1.0
                    assert r == pytest.approx(expect, abs=0.4 if steep else 0.05), f"z={z:.2f}"


def test_touch_off_and_rapids_do_not_carve(hw_state):
    hw, state = hw_state
    pm = ProfileMode(hw)
    pm.enter()
    setup_profile_job(pm, state)
    model = WorkModel(pm)
    model.update(state)
    v = model.version
    state.mtr_pos_x = pm.setup.stock_rad_cnt - 2000         # jog into the stock: no auto motion
    model.update(state)
    assert model.version == v and min(model.env) == model.job.stock_r
    state.auto_motion = True                                # retract chord between snapshots
    state.mtr_pos_x, state.mtr_pos_z = pm.setup.x_retract_cnt, -5000
    model.update(state)
    assert min(model.env) == model.job.stock_r


def test_thread_depth_and_silhouette_follow_the_passes(hw_state, monkeypatch):
    hw, state = hw_state
    monkeypatch.setattr(cfg, "MAX_STEP_RATE_HZ", 1e9)
    tm = ThreadingMode(hw)
    tm.enter()
    setup_thread_job(tm, state, length_mm=4.0)
    s = tm.setup
    with Spindle(hw, state, rpm=1200):
        model = _run_sampled(tm, state, monkeypatch, lambda: [tm._run_thread_pass() for _ in s.schedule])
    assert tm.step == 40
    assert model.depth_done == pytest.approx(s.depth_nominal_mm, abs=0.01)
    job = model.job
    radii = [model.thread_radius(job.thread_z[0] + i * 0.01, 0.0) for i in range(300)]
    assert min(radii) == pytest.approx(job.stock_r - s.depth_nominal_mm, abs=0.01)
    assert max(radii) == pytest.approx(job.stock_r)
    crests = sum(1 for a, b in zip(radii, radii[1:]) if a < job.stock_r <= b)
    assert crests == pytest.approx(3.0 / job.pitch, abs=1), "one groove per pitch"


def test_data_panel_rows_are_complete_and_correct(hw_state):
    hw, state = hw_state
    tm = ThreadingMode(hw)
    tm.enter()
    setup_thread_job(tm, state, length_mm=12.0)
    model = WorkModel(tm)
    model.update(state)
    rows = {k: (v, kind) for k, v, kind in model.hud()}
    assert rows["Thread"][0] == "M10x1.5" and rows["Pitch"][0] == "1.500 mm"
    assert rows["Length"][0] == "12.00 mm" and rows["OD"][0] == "Ø 9.850"
    assert rows["Pass"] == (f"Scratch  (run 1 of {len(tm.setup.schedule)})", "progress")
    assert rows["Tool Ø"][1] == "tool"

    pm = ProfileMode(hw)
    pm.enter()
    setup_profile_job(pm, state)
    model = WorkModel(pm)
    model.update(state)
    rows = {k: v for k, v, _ in model.hud()}
    assert rows["Stock"] == "Ø 20.000"
    lo, hi = (float(t) for t in rows["Finish"].removeprefix("Ø ").split(" .. "))
    assert lo == pytest.approx(10.0, abs=0.02) and hi == pytest.approx(18.0, abs=0.02)   # whole counts
    assert rows["Length"] == "19.00 mm" and rows["DOC"] == f"{pm.setup.cut_depth_cnt / XC:.3f} mm"
