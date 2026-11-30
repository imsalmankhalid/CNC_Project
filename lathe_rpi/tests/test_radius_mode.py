"""Radius mode path tests: insert-centre positions (DRO touch point + insert radius)
recorded through the mock HAL."""

import math

import pytest

import config as cfg
from modes.radius_mode import RadiusMode

XC = cfg.X_MTR_CNT_PER_REV / cfg.X_PITCH
ZC = cfg.Z_MTR_CNT_PER_REV / cfg.Z_PITCH
CZ, CX = 0, 10_000           # arc centre (counts)
R, INS = 12.7, 5.0           # part radius, round insert radius (mm)


def _setup(hw, state, arc_type, stock_above_centre_mm):
    rm = RadiusMode(hw)
    rm.enter()
    s = rm.setup
    s.arc_type, s.insert_type, s.insert_rad_mm, s.arc_radius_mm = arc_type, 0, INS, R
    s.arc_centre_z, s.arc_centre_x = CZ, CX
    s.stock_rad_cnt = CX + int(stock_above_centre_mm * XC)
    s.x_retract_cnt = CX + int(40 * XC)
    assert rm._calc_arc_passes()
    state.mtr_pos_x = s.x_retract_cnt
    state.feed_rate_mm = 1e9
    return rm


def _run_recording(rm, state, monkeypatch):
    """{pass: [(z_mm, x_mm) relative to the centre]} for samples on the arc."""
    paths = {}
    real_step = rm._step

    def spy(axis, counts):
        real_step(axis, counts)
        paths.setdefault(rm.setup.pass_current, []).append(
            ((state.mtr_pos_z - CZ) / ZC + INS, (state.mtr_pos_x - CX) / XC + INS))

    monkeypatch.setattr(rm, "_step", spy)
    monkeypatch.setattr("modes.radius_mode.time.sleep", lambda _s: None)
    rm._run_arc()
    return paths


def _arc_samples(path, rp, x_sign):
    """Drop the retract / approach moves: keep points on the traced arc."""
    start = max(i for i, (z, x) in enumerate(path) if abs(z - rp) < 0.01 and abs(x) < 0.01)
    return [(z, x) for z, x in path[start:] if x * x_sign >= -0.01 and abs(math.hypot(z, x) - rp) < 0.05]


@pytest.mark.parametrize("arc_type,expected_rp,x_sign", [(1, R + INS, 1), (0, R - INS, -1)])
def test_finish_pass_radius_and_direction(hw_state, monkeypatch, trace, arc_type, expected_rp, x_sign):
    hw, state = hw_state
    rm = _setup(hw, state, arc_type, stock_above_centre_mm=20.0 if arc_type else -2.0)
    paths = _run_recording(rm, state, monkeypatch)
    finish = _arc_samples(paths[rm.setup.pass_total], expected_rp, x_sign)
    assert len(finish) > 100
    for z, x in finish:
        assert abs(math.hypot(z, x) - expected_rp) < 0.01, "tool off the compensated radius"
        assert x * x_sign >= -0.005, "arc bulges the wrong way"
    end_z, end_x = finish[-1]
    if arc_type == 1:
        assert abs(end_z) < 0.01 and abs(end_x - expected_rp) < 0.01   # ends at the equator
    else:
        assert abs(end_z + expected_rp) < 0.01 and abs(end_x) < 0.01   # ends across the cove
    assert rm.step == 40 and not rm.fault

    plan = trace("radius.plan")[-1]
    assert plan["type"] == ("ext" if arc_type else "int")
    assert float(plan["rp"]) == pytest.approx(expected_rp)
    passes = trace("radius.pass")
    assert len(passes) == rm.setup.pass_total
    for p in passes:   # mid-arc and end point must sit on the pass radius
        assert float(p["r_mid"]) == pytest.approx(float(p["rp"]), abs=0.01)
        assert float(p["r_end"]) == pytest.approx(float(p["rp"]), abs=0.01)


def test_dro_touch_point_lands_on_the_finished_ball(hw_state, monkeypatch):
    """The DRO follows the insert's touch point (OD from +X, face from +Z), so on the finish
    pass it must read the ball itself: tip at Z = centre + R, equator at X = centre + R."""
    hw, state = hw_state
    rm = _setup(hw, state, 1, stock_above_centre_mm=20.0)
    paths = _run_recording(rm, state, monkeypatch)
    dro = [(z - INS, x - INS) for z, x in _arc_samples(paths[rm.setup.pass_total], R + INS, 1)]
    assert min(abs(z - R) + abs(x + INS) for z, x in dro) < 0.01     # tip: touch point at Z = R
    end_z, end_x = dro[-1]
    assert abs(end_z + INS) < 0.01 and abs(end_x - R) < 0.01         # equator: DRO X = R


def test_external_roughing_goes_outside_in(hw_state):
    hw, state = hw_state
    rm = _setup(hw, state, 1, stock_above_centre_mm=20.0)
    radii = rm.setup.pass_radii_mm
    assert radii[-1] == pytest.approx(R + INS)
    assert all(a > b for a, b in zip(radii, radii[1:]))
    doc = rm.setup.cut_depth_cnt / XC
    assert all(a - b <= doc + 1e-9 for a, b in zip(radii, radii[1:]))
    assert radii[0] >= math.hypot(R + INS, 20.0) - doc


def test_internal_roughing_grows_to_final_and_stays_positive(hw_state):
    hw, state = hw_state
    rm = _setup(hw, state, 0, stock_above_centre_mm=-2.0)
    radii = rm.setup.pass_radii_mm
    assert radii[-1] == pytest.approx(R - INS)
    assert all(a < b for a, b in zip(radii, radii[1:]))
    assert radii[0] > 2.0, "first pass must reach the stock (centre is 2 mm above it)"


def test_insert_larger_than_internal_radius_is_rejected(hw_state):
    hw, state = hw_state
    rm = RadiusMode(hw)
    rm.enter()
    rm.setup.arc_type, rm.setup.arc_radius_mm, rm.setup.insert_rad_mm = 0, 4.0, 5.0
    rm.step = 16
    rm.confirm()
    assert rm.step == 13 and rm.fault


def test_estop_stops_arc(hw_state, trace):
    hw, state = hw_state
    rm = _setup(hw, state, 1, stock_above_centre_mm=20.0)
    state.estop = True
    rm._run_arc()
    assert rm.step == 50 and rm.fault == "E-STOP"
    (fault,) = trace("motion.fault")
    assert fault["reason"] == "E-STOP" and fault["estop"] == "True"
    assert trace("radius.pass") == [], "no pass completed"
