"""Handwheel following at limit switches, limits disabled, and the debug-log paths."""

import pytest

import config as cfg
from core.motion_controller import MotionController


@pytest.fixture
def mc(hw_state, monkeypatch):
    hw, state = hw_state
    monkeypatch.setattr(cfg, "JOG_Z_MAX_RATE_SPS", 0)        # no pacing delay in tests
    m = MotionController(hw)
    m._resync_encoders()
    return m, hw, state


def _turn(m, hw, axis, counts):
    (hw.simulate_z_encoder if axis == "z" else hw.simulate_x_encoder)(counts)
    (m._process_z_handwheel if axis == "z" else m._process_x_handwheel)()


def test_whole_axis_z_limit_blocks_and_resumes_cleanly(mc):
    m, hw, st = mc
    st.limit_z = True
    _turn(m, hw, "z", 50)
    assert st.mtr_pos_z == 0 and m._z_enc_buf == 0.0
    st.limit_z = False
    _turn(m, hw, "z", 2)
    assert st.mtr_pos_z > 0, "jogging resumes without the counts turned while blocked"
    assert st.mtr_pos_z <= 2 * cfg.Z_COUNT_ADJUST + 1


@pytest.mark.parametrize("axis", ["z", "x"])
def test_directional_limit_blocks_only_towards_the_switch(mc, axis):
    m, hw, st = mc
    setattr(st, f"limit_{axis}_plus", True)
    _turn(m, hw, axis, 20)
    assert getattr(st, f"mtr_pos_{axis}") == 0
    _turn(m, hw, axis, -40)
    assert getattr(st, f"mtr_pos_{axis}") < 0, "moving away from the switch is allowed"
    setattr(st, f"limit_{axis}_plus", False)
    setattr(st, f"limit_{axis}_minus", True)
    before = getattr(st, f"mtr_pos_{axis}")
    _turn(m, hw, axis, -40)
    assert getattr(st, f"mtr_pos_{axis}") == before


def test_limits_disabled_reads_nothing(mc, monkeypatch):
    m, hw, st = mc
    hw.trigger_limit("Z", "+", True)
    monkeypatch.setattr(cfg, "LIMITS_ENABLED", False)
    m._check_limits()
    assert not (st.limit_z or st.limit_z_plus or st.limit_x)
    monkeypatch.setattr(cfg, "LIMITS_ENABLED", True)
    m._check_limits()
    assert st.limit_z and st.limit_z_plus


def test_debug_logging_paths(mc, monkeypatch, caplog):
    m, hw, st = mc
    m._debug = True
    monkeypatch.setattr(cfg, "DEBUG_STEP_LOG", True)
    caplog.set_level("DEBUG", logger="core.motion")
    _turn(m, hw, "z", 2)
    _turn(m, hw, "x", 2)
    st.limit_z = st.limit_x = True
    _turn(m, hw, "z", 2)
    _turn(m, hw, "x", 2)
    st.limit_z = st.limit_x = False
    st.limit_z_plus = st.limit_x_plus = True
    _turn(m, hw, "z", 2)
    _turn(m, hw, "x", 2)
    m._check_limits()
    text = " ".join(r.getMessage() for r in caplog.records)
    for want in ("Z handwheel", "X handwheel", "Z step", "X step", "BLOCKED"):
        assert want in text


def test_jog_ratio_is_clamped(mc):
    m, _hw, st = mc
    st.jog_ratio_z, st.jog_ratio_x = 99.0, 0.1
    assert m._jog_ratio("z") == cfg.JOG_Z_RATIO_MAX
    assert m._jog_ratio("x") == cfg.JOG_RATIO_MIN


def test_z_pacing_ramps_up(mc, monkeypatch):
    m, _hw, _st = mc
    monkeypatch.setattr(cfg, "JOG_Z_MAX_RATE_SPS", 20000)
    m._z_rate, m._z_last_t = 0.0, 0.0
    m._pace_z_step()
    first = m._z_rate
    for _ in range(20):
        m._pace_z_step()
    assert first == min(cfg.JOG_Z_START_RATE_SPS, 20000) and m._z_rate > first
