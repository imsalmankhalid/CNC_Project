"""Smooth handwheel follower (core/motion_controller.py) on a simulated clock."""

import math
import statistics
import sys

import pytest

import config as cfg
from core.motion_controller import MotionController

DT = 0.0005   # motion loop period


def _run(mc, hw, seconds, z_cps=0.0, x_cps=0.0, t0=0.0):
    """Turn the wheels at a constant count rate; return (t, z_steps, x_steps) per cycle."""
    t, out = t0, []
    mc._clock = lambda: t
    zc = xc = 0.0
    for _ in range(round(seconds / DT)):
        t += DT
        zc += z_cps * DT
        xc += x_cps * DT
        if abs(zc) >= 1:
            hw.simulate_z_encoder(int(zc))
            zc -= int(zc)
        if abs(xc) >= 1:
            hw.simulate_x_encoder(int(xc))
            xc -= int(xc)
        z0, x0 = hw.z_steps_issued, hw.x_steps_issued
        mc._handwheel_cycle()
        out.append((t, hw.z_steps_issued - z0, hw.x_steps_issued - x0))
    return out


@pytest.fixture
def mc(hw_state):
    hw, st = hw_state
    st.jog_ratio_z = st.jog_ratio_x = 1.0
    m = MotionController(hw)
    m._resync_encoders()
    return m, hw, st


def _rate(rows, idx, window=0.01):
    """Steps per second in consecutive windows."""
    n = round(window / DT)
    return [sum(r[idx] for r in rows[i:i + n]) / window for i in range(0, len(rows) - n + 1, n)]


@pytest.mark.parametrize("wheel_rev_s", [0.1, 0.25, 0.5])
def test_z_steady_wheel_gives_an_even_step_stream(mc, wheel_rev_s):
    m, hw, _st = mc
    cps = wheel_rev_s * cfg.Z_ENC_CNT_PER_REV
    rows = _run(m, hw, 1.0, z_cps=cps)[1000:]          # after 0.5 s settling
    rates = _rate(rows, 1)
    want = cps / cfg.Z_COUNT_ADJ_INV
    assert statistics.mean(rates) == pytest.approx(want, rel=0.05)
    # The old pacer stopped dead for 14-70 ms between 50-step bursts.
    assert min(rates) > 0.4 * want and max(rates) < 1.6 * want
    moving = [i for i, r in enumerate(rows) if r[1]]
    assert max(b - a for a, b in zip(moving, moving[1:])) * DT < 0.004


def test_z_never_exceeds_max_rate_and_ends_on_the_wheel_position(mc):
    m, hw, st = mc
    rows = _run(m, hw, 0.3, z_cps=2.0 * cfg.Z_ENC_CNT_PER_REV)   # faster than Z can follow
    rows += _run(m, hw, 0.5, t0=rows[-1][0])                       # wheel stopped
    assert max(_rate(rows, 1, 0.005)) <= cfg.JOG_Z_MAX_RATE_SPS * 1.05
    assert rows[-1][1] == 0 and st.mtr_pos_z == hw.z_steps_issued > 0


def test_z_stops_smoothly_after_the_wheel_stops(mc):
    m, hw, st = mc
    cps = 0.25 * cfg.Z_ENC_CNT_PER_REV
    rows = _run(m, hw, 0.5, z_cps=cps)
    sent = hw.get_z_encoder()
    rows = _run(m, hw, 0.3, t0=rows[-1][0])
    rates = _rate(rows, 1, 0.005)
    quantum = 2 / 0.005                                   # +-1 step per 5 ms window
    assert rates[0] > 0                                   # keeps moving briefly ...
    assert all(b <= a + quantum for a, b in zip(rates, rates[1:]))   # ... slowing down
    assert sum(rates[-10:]) == 0                          # stopped within 0.25 s
    assert st.mtr_pos_z == pytest.approx(sent / cfg.Z_COUNT_ADJ_INV, abs=1)


def test_reversal_returns_to_start(mc):
    m, hw, st = mc
    rows = _run(m, hw, 0.2, z_cps=100)
    rows = _run(m, hw, 0.2, z_cps=-100, t0=rows[-1][0])
    _run(m, hw, 0.3, t0=rows[-1][0])
    assert abs(st.mtr_pos_z) <= 1


def test_x_keeps_following_while_z_is_turned(mc):
    m, hw, _st = mc
    rows = _run(m, hw, 0.5, z_cps=200, x_cps=125)[200:]
    x_rates = _rate(rows, 2)
    assert min(x_rates) > 0 and min(_rate(rows, 1)) > 0


def test_hold_drops_pending_motion(mc):
    m, hw, st = mc
    rows = _run(m, hw, 0.1, z_cps=200)
    st.motion_hold = True
    _run(m, hw, 0.05, t0=rows[-1][0])
    issued = hw.z_steps_issued
    st.motion_hold = False
    _run(m, hw, 0.2, t0=rows[-1][0] + 0.05)
    assert hw.z_steps_issued == issued


def test_limit_stops_the_smooth_motion(mc):
    m, hw, st = mc
    rows = _run(m, hw, 0.1, z_cps=200)
    st.limit_z_plus = True
    rows = _run(m, hw, 0.1, z_cps=200, t0=rows[-1][0])
    assert sum(r[1] for r in rows) == 0


def test_start_sets_gil_switch_interval_and_restarts_cleanly(hw_state):
    hw, _st = hw_state
    old = sys.getswitchinterval()
    m = MotionController(hw)
    try:
        m.start()
        assert sys.getswitchinterval() == pytest.approx(cfg.MOTION_SWITCH_INTERVAL_S)
    finally:
        m.stop()
        sys.setswitchinterval(old)


def test_instant_mode_sends_counts_at_once(mc, monkeypatch):
    m, hw, _st = mc
    monkeypatch.setattr(cfg, "JOG_Z_SMOOTH_S", 0)
    hw.simulate_z_encoder(2)
    m._process_z_handwheel()
    assert hw.z_steps_issued == math.floor(2 / cfg.Z_COUNT_ADJ_INV)
