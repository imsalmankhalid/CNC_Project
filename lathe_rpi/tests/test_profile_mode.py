"""Profile mode path tests: tool positions recorded through the mock HAL."""

import math

import pytest

import config as cfg
from modes.profile_mode import ProfileMode

XC = cfg.X_MTR_CNT_PER_REV / cfg.X_PITCH   # X counts per mm
ZC = cfg.Z_MTR_CNT_PER_REV / cfg.Z_PITCH
STOCK = 20_000


def _setup(hw, state, points):
    pm = ProfileMode(hw)
    pm.enter()
    s = pm.setup
    s.stock_rad_cnt = STOCK
    s.x_retract_cnt = STOCK + int(2 * XC)
    s.num_points = len(points)
    for i, (z_mm, depth_mm) in enumerate(points):
        s.z_pos[i] = int(round(z_mm * ZC))
        s.x_rad[i] = STOCK - int(round(depth_mm * XC))
    pm._calc_offsets()
    state.mtr_pos_x = s.x_retract_cnt
    state.feed_rate_mm = 1e9   # no feed delay in tests
    return pm


def _run_recording(pm, state, monkeypatch):
    """Run the profile; return {pass: [(z, x), ...]} sampled at every step."""
    paths = {}
    real_step = pm._step

    def spy(axis, counts):
        real_step(axis, counts)
        paths.setdefault(pm.setup.pass_current, []).append((state.mtr_pos_z, state.mtr_pos_x))

    monkeypatch.setattr(pm, "_step", spy)
    monkeypatch.setattr("modes.profile_mode.time.sleep", lambda _s: None)
    pm._run_profile()
    return paths


def test_pass_count_covers_stock_to_deepest_point(hw_state):
    hw, state = hw_state
    pm = _setup(hw, state, [(0, 3.0), (-1, 3.0)])
    s = pm.setup
    expected_rough = math.ceil((3.0 * XC - s.fin_depth_cnt) / s.cut_depth_cnt)
    assert s.pass_total == expected_rough + 1


def test_rough_passes_never_exceed_doc_or_cut_into_allowance(hw_state, monkeypatch):
    hw, state = hw_state
    pm = _setup(hw, state, [(0, 3.0), (-2, 3.0), (-4, 1.0)])   # flat then taper
    s = pm.setup
    paths = _run_recording(pm, state, monkeypatch)
    prev_floor = STOCK
    for p in range(1, s.pass_total):          # rough passes only
        floor = min(x for _, x in paths[p] if x < s.x_retract_cnt)
        assert prev_floor - floor <= s.cut_depth_cnt + 1, f"pass {p} cut deeper than DOC"
        assert floor >= min(s.x_rad[:3]) + s.fin_depth_cnt - 1, "rough pass entered finish allowance"
        prev_floor = floor
    assert pm.step == 40 and not pm.fault


def test_finish_pass_follows_profile(hw_state, monkeypatch):
    hw, state = hw_state
    pts = [(0, 3.0), (-2, 3.0), (-4, 1.0)]
    pm = _setup(hw, state, pts)
    s = pm.setup
    finish = _run_recording(pm, state, monkeypatch)[s.pass_total]
    # Keep only the cut: after the approach at point 0, up to arrival at the last point.
    start = max(i for i, (z, _) in enumerate(finish) if z == s.z_pos[0])
    end = next(i for i in range(start, len(finish)) if finish[i][0] == s.z_pos[2])
    finish = finish[start:end + 1]
    on_taper = [(z, x) for z, x in finish if s.z_pos[2] <= z <= s.z_pos[1]]
    for z, x in on_taper:
        frac = (z - s.z_pos[1]) / (s.z_pos[2] - s.z_pos[1])
        expected = s.x_rad[1] + (s.x_rad[2] - s.x_rad[1]) * frac
        assert abs(x - expected) <= 2
    assert min(x for _, x in finish) == min(s.x_rad[:3])


def test_limit_switch_stops_profile(hw_state, trace):
    hw, state = hw_state
    pm = _setup(hw, state, [(0, 1.0), (-1, 1.0)])
    state.limit_x = True
    pm._run_profile()
    assert pm.step == 50 and "limit" in pm.fault
    assert not state.auto_motion
    (fault,) = trace("motion.fault")
    assert fault["mode"] == "ProfileMode" and fault["lim_x"] == "True"
    assert int(fault["x"]) == state.mtr_pos_x


def test_trace_describes_every_pass(hw_state, monkeypatch, trace):
    hw, state = hw_state
    pm = _setup(hw, state, [(0, 3.0), (-2, 3.0), (-4, 1.0)])
    s = pm.setup
    pm._calc_offsets()
    _run_recording(pm, state, monkeypatch)
    plan = trace("profile.plan")[-1]
    assert int(plan["passes"]) == s.pass_total and int(plan["floor"]) == min(s.x_rad[:3]) + s.fin_depth_cnt
    passes = trace("profile.pass")
    assert [int(p["n"]) for p in passes] == list(range(1, s.pass_total + 1))
    depths = [float(p["depth_mm"]) for p in passes]
    doc_mm = s.cut_depth_cnt / XC
    assert all(b - a <= doc_mm + 1e-3 for a, b in zip([0.0] + depths, depths[:-1])), "rough DOC exceeded"
    assert depths[-1] == pytest.approx(3.0, abs=1 / XC), "finish pass must reach the profile"
    assert passes[-1]["level"] == "profile"
    assert all(float(p["mm"]) > 0 and float(p["feed_set"]) > 0 for p in passes)


def test_finish_doc_cannot_exceed_rough_doc(hw_state):
    hw, state = hw_state
    pm = _setup(hw, state, [(0, 1.0), (-1, 1.0)])
    pm.step = 20
    for _ in range(50):
        pm.select_prev()
    assert pm.setup.cut_depth_cnt > pm.setup.fin_depth_cnt


def _record(pm, state, z_mm, x_mm):
    state.mtr_pos_z, state.mtr_pos_x = int(round(z_mm * ZC)), int(round(x_mm * XC))
    pm.confirm()


def test_undercut_and_repeated_points_are_rejected(hw_state):
    hw, state = hw_state
    pm = ProfileMode(hw)
    pm.enter()
    pm.setup.num_points = 4
    pm.step = 10
    _record(pm, state, 0, 6)
    _record(pm, state, 0, 6)
    assert "Same point" in pm.fault and pm._current_point == 1
    _record(pm, state, 0, 8)              # vertical shoulder: direction not known yet
    _record(pm, state, -4, 8)             # now cutting towards -Z
    _record(pm, state, -2, 5)             # back towards +Z: undercut
    assert "undercut" in pm.fault and pm._current_point == 3
    _record(pm, state, -6, 5)
    assert not pm.fault and pm.step == 20
