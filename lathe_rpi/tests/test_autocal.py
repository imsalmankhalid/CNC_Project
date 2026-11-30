"""Auto-calibration engine: derived constants, apply/persist, validation, proposals,
test moves, handwheel capture, and the whole flow against a machine whose real
steps/mm differs from the configured one."""

import json
import threading
import time

import pytest

import config as cfg
from core import autocal
from core.autocal import (AxisParams, HandwheelCapture, MoveRunner, TrialSet,
                          build_proposal, current_params, validate)
from core.motion_controller import MotionController
from core.state_manager import reset_state


@pytest.fixture
def st():
    return reset_state()


# ── config.recompute_derived ──────────────────────────────────────────────────

def test_recompute_derived_follows_the_calibration_values():
    cfg.Z_STEPS_PER_MM_CAL = 800.0
    cfg.Z_ENC_CNT_PER_REV = 400
    cfg.recompute_derived()
    assert cfg.Z_PITCH == pytest.approx(1.0)                       # 800 steps/rev at 800 steps/mm
    # steps per encoder count = handwheel_mm / enc * steps_per_mm
    assert cfg.Z_COUNT_ADJ_INV == pytest.approx(1.0 / (cfg.Z_HANDWHEEL / 400 * 800.0))
    assert cfg.Z_MAX_ENC_BUF == pytest.approx(cfg.Z_BUF_MULT * 400)


def test_recompute_derived_without_cal_uses_screw_geometry():
    cfg.X_STEPS_PER_MM_CAL = None
    cfg.recompute_derived()
    assert cfg.X_PITCH == pytest.approx(cfg.X_SCR_PITCH * cfg.X_MTR_PULLEY / cfg.X_SCR_PULLEY)


def test_current_params_match_config():
    p = current_params("z")
    assert p.steps_per_mm == pytest.approx(cfg.Z_MTR_CNT_PER_REV / cfg.Z_PITCH)
    assert p.enc_per_rev == cfg.Z_ENC_CNT_PER_REV
    assert p.steps_per_enc_count == pytest.approx(cfg.Z_COUNT_ADJUST)


# ── apply / persist ───────────────────────────────────────────────────────────

def test_apply_changes_live_config_and_dro(st):
    p = AxisParams(steps_per_mm=700.0, enc_per_rev=200.0, handwheel_mm=cfg.Z_HANDWHEEL)
    autocal.apply_params("z", p)
    assert cfg.Z_STEPS_PER_MM_CAL == pytest.approx(700.0)
    st.mtr_pos_z = 7000
    assert st.z_display_mm() == pytest.approx(10.0)                 # DRO reads steps / steps_per_mm


def test_apply_persists_and_loads_back(st):
    autocal.apply_params("x", AxisParams(200.0, 130.0, cfg.X_HANDWHEEL))
    data = json.loads(open(cfg.AUTOCAL_FILE, encoding="utf-8").read())
    assert data["axes"]["x"]["steps_per_mm"] == 200.0
    cfg.X_STEPS_PER_MM_CAL, cfg.X_ENC_CNT_PER_REV = 190.1, 125
    cfg.recompute_derived()
    assert autocal.load_and_apply() == ["x"]
    assert cfg.X_STEPS_PER_MM_CAL == pytest.approx(200.0)
    assert cfg.X_ENC_CNT_PER_REV == 130


def test_apply_writes_history(st, tmp_path):
    autocal.apply_params("z", AxisParams(680.0, 200.0, cfg.Z_HANDWHEEL), trials={"motor": []})
    line = (tmp_path / "autocal_history.jsonl").read_text(encoding="utf-8").strip()
    rec = json.loads(line)
    assert rec["axis"] == "z" and rec["after"]["steps_per_mm"] == 680.0
    assert rec["before"]["steps_per_mm"] == pytest.approx(660.7, rel=1e-3)


def test_load_ignores_missing_corrupt_and_out_of_range(tmp_path):
    assert autocal.load_and_apply() == []                           # no file
    path = tmp_path / "autocal.json"
    path.write_text("{not json", encoding="utf-8")
    assert autocal.load_and_apply() == []
    path.write_text(json.dumps({"axes": {"z": {"steps_per_mm": 5, "enc_per_rev": 200,
                                               "handwheel_mm": 15}}}), encoding="utf-8")
    before = cfg.Z_STEPS_PER_MM_CAL
    assert autocal.load_and_apply() == []
    assert cfg.Z_STEPS_PER_MM_CAL == before


def test_apply_refuses_invalid_values(st):
    before = cfg.Z_STEPS_PER_MM_CAL
    with pytest.raises(ValueError):
        autocal.apply_params("z", AxisParams(1.0, 200.0, 15.0))
    assert cfg.Z_STEPS_PER_MM_CAL == before


def test_backlash_roundtrip():
    assert autocal.saved_backlash_mm("z") is None
    autocal.save_backlash_mm("z", 0.0123)
    assert autocal.saved_backlash_mm("z") == pytest.approx(0.0123)


# ── validation ────────────────────────────────────────────────────────────────

def test_validate_flags_mm_inch_mixup():
    cur = current_params("z")
    errors, _ = validate("z", AxisParams(cur.steps_per_mm * 25.4, cur.enc_per_rev, cur.handwheel_mm), cur)
    assert any("mm / inch" in e for e in errors)


def test_validate_warns_on_large_but_allowed_change():
    cur = current_params("z")
    errors, warnings = validate("z", AxisParams(cur.steps_per_mm * 1.2, cur.enc_per_rev, cur.handwheel_mm), cur)
    assert not errors and warnings


def test_validate_range():
    cur = current_params("z")
    errors, _ = validate("z", AxisParams(cur.steps_per_mm, 5.0, cur.handwheel_mm), cur)
    assert errors


# ── trials & proposal ─────────────────────────────────────────────────────────

def test_trial_inputs_are_checked():
    ts = TrialSet()
    with pytest.raises(ValueError):
        ts.add_motor(1, 3000, 0.0)
    with pytest.raises(ValueError):
        ts.add_handwheel(1, 0, 100, 1.0, 5.0, 5.0)
    with pytest.raises(ValueError):
        ts.add_handwheel(1, 100, 100, 0.0, 5.0, 5.0)
    with pytest.raises(ValueError):
        ts.add_backlash(100, -0.1)


def test_proposal_from_motor_and_handwheel_trials():
    cur = AxisParams(660.7, 200.0, 15.24)
    ts = TrialSet()
    ts.add_motor(1, 3300, 4.7143)        # 700.0 steps/mm
    ts.add_motor(-1, 3300, 4.7143)
    ts.add_handwheel(1, 125, 2000, 1.0, 15.24, 2000 / 660.7, expected_steps=2000)
    ts.add_handwheel(-1, 126, 2000, 1.0, 15.24, 2000 / 660.7, expected_steps=2000)
    ts.add_backlash(250, 0.02)
    p = build_proposal("z", ts, cur)
    assert p.steps_per_mm == pytest.approx(700.0, rel=1e-3)
    assert p.steps_per_mm_source == "motor test"
    assert p.enc_per_rev == 125 or p.enc_per_rev == 126           # round(125.5)
    assert p.backlash_mm == pytest.approx(0.02)
    assert p.has_change
    assert p.params().steps_per_mm == pytest.approx(700.0, rel=1e-3)
    assert p.params(use_steps=False).steps_per_mm == cur.steps_per_mm


def test_proposal_warns_on_scatter_direction_and_crosscheck():
    cur = AxisParams(660.7, 200.0, 15.24)
    ts = TrialSet()
    ts.add_motor(1, 3300, 5.0)           # 660
    ts.add_motor(-1, 3300, 4.7)          # 702 : +/- disagree and trials scatter
    ts.add_handwheel(1, 200, 3000, 1.0, 5.0, 4.5)   # 600 steps/mm via handwheel
    w = " ".join(build_proposal("z", ts, cur).warnings)
    assert "differ" in w and "directions disagree" in w and "lost or added" in w


def test_proposal_handwheel_only_and_lost_steps_warning():
    cur = AxisParams(660.7, 200.0, 15.24)
    ts = TrialSet()
    ts.add_handwheel(1, 200, 2000, 1.0, 3.0, 3.0, expected_steps=3000)
    p = build_proposal("z", ts, cur)
    assert p.steps_per_mm_source == "handwheel test"
    w = " ".join(p.warnings)
    assert "motor test to confirm" in w and "expected steps" in w


def test_proposal_without_trials_changes_nothing():
    p = build_proposal("x", TrialSet(), AxisParams(190.1, 125.0, 2.54))
    assert p.steps_per_mm is None and p.enc_per_rev is None and not p.has_change


def test_spread_pct():
    assert autocal.spread_pct([100, 100]) == 0
    assert autocal.spread_pct([99, 101]) == pytest.approx(2.0)
    assert autocal.spread_pct([5]) == 0


# ── block reasons ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("field,value,text", [
    ("estop", True, "E-STOP"), ("limit_x", True, "limit"), ("limit_z", True, "limit"),
    ("halfnut_engaged", True, "half-nut"), ("spindle_rpm", 300.0, "spindle")])
def test_block_reason(st, field, value, text):
    assert autocal.block_reason(st) is None
    setattr(st, field, value)
    assert text.lower() in autocal.block_reason(st).lower()


# ── MoveRunner ────────────────────────────────────────────────────────────────

def run(hw, st, axis, steps, **kw):
    r = MoveRunner(hw, st, axis)
    r.start(steps, kw.pop("rate", 500_000), ramp_steps=0, threaded=False, **kw)
    return r


@pytest.mark.parametrize("axis,steps", [("z", 250), ("x", -180)])
def test_runner_sends_exact_steps_and_tracks_position(hw, st, axis, steps):
    r = run(hw, st, axis, steps)
    assert r.error is None and r.steps_done == abs(steps)
    assert getattr(hw, f"{axis}_steps_issued") == steps
    assert getattr(st, f"mtr_pos_{axis}") == steps
    assert not st.motion_hold


def test_runner_threaded_holds_motion_and_releases(hw, st):
    r = MoveRunner(hw, st, "z")
    r.start(400, 4000, ramp_steps=0)
    assert st.motion_hold and r.running
    r.join()
    assert not st.motion_hold and r.steps_done == 400


def test_runner_abort_stops_early(hw, st):
    r = MoveRunner(hw, st, "z")
    r.start(100_000, 2000, ramp_steps=0)
    time.sleep(0.05)
    r.abort()
    r.join()
    assert r.error == "Stopped" and 0 < r.steps_done < 100_000
    assert hw.z_steps_issued == r.steps_done and not st.motion_hold


def test_runner_stops_at_direction_limit_only(hw, st):
    st.limit_z_plus = True
    r = run(hw, st, "z", -50)                    # moving away from the + limit is fine
    assert r.error is None and hw.z_steps_issued == -50
    r = run(hw, st, "z", 50)
    assert r.error == "Limit switch hit" and r.steps_done == 0


def test_runner_refuses_to_start_when_blocked(hw, st):
    st.estop = True
    r = run(hw, st, "x", 100)
    assert "E-STOP" in r.error and hw.x_steps_issued == 0 and not st.motion_hold


def test_runner_stops_when_estop_pressed_midway(hw, st):
    r = MoveRunner(hw, st, "x")
    r.start(100_000, 2000, ramp_steps=0)
    time.sleep(0.03)
    st.estop = True
    r.join()
    assert r.error == "E-STOP" and r.steps_done < 100_000


def test_runner_second_start_while_running_is_rejected(hw, st):
    r = MoveRunner(hw, st, "z")
    r.start(100_000, 2000, ramp_steps=0)
    with pytest.raises(RuntimeError):
        r.start(10, 1000, threaded=False)
    r.abort()
    r.join()


def test_runner_ramp_is_slower_at_the_ends(hw, st):
    t0 = time.perf_counter()
    r = MoveRunner(hw, st, "x")
    r.start(100, 20_000, ramp_steps=50, threaded=False)
    ramped = time.perf_counter() - t0
    assert r.steps_done == 100
    assert ramped > 100 / 20_000 * 2           # ramping from 4000 sps takes much longer than flat-out


# ── handwheel follower hold ───────────────────────────────────────────────────

def test_motion_hold_stops_following_without_a_jump_on_release(hw, st):
    mc = MotionController(hw)
    mc.start()
    try:
        st.motion_hold = True
        hw.simulate_x_encoder(100)
        time.sleep(0.1)
        assert hw.x_steps_issued == 0
        st.motion_hold = False
        time.sleep(0.1)
        assert hw.x_steps_issued == 0            # nothing "catches up" afterwards
        hw.simulate_x_encoder(10)
        time.sleep(0.1)
        assert hw.x_steps_issued != 0            # following works again
    finally:
        mc.stop()


# ── HandwheelCapture ──────────────────────────────────────────────────────────

def test_capture_counts_encoder_and_steps_since_arm(hw, st):
    hw.simulate_z_encoder(40)
    st.mtr_pos_z = 5
    cap = HandwheelCapture(hw, st, "z")
    assert cap.live() == (0, 0)                   # not armed yet
    cap.arm()
    hw.simulate_z_encoder(200)
    st.mtr_pos_z += 3000
    assert cap.live() == (200, 3000)
    assert cap.freeze() == (200, 3000)
    hw.simulate_z_encoder(50)
    assert cap.live() == (200, 3000) and not cap.armed


# ── whole flow: machine really has 700 steps/mm, config says 660.7 ───────────

def test_full_calibration_flow_makes_dro_match_the_dial(hw, st):
    true_spmm = 700.0
    cur = current_params("z")
    ts = TrialSet()
    for direction in (1, -1):
        steps = direction * round(5.0 * cur.steps_per_mm)
        r = run(hw, st, "z", steps)
        assert r.error is None
        ts.add_motor(direction, steps, abs(steps) / true_spmm)     # what the dial would show
    prop = build_proposal("z", ts, cur)
    assert prop.steps_per_mm == pytest.approx(true_spmm, rel=1e-4)
    autocal.apply_params("z", prop.params())
    st.mtr_pos_z = 0
    run(hw, st, "z", round(3.0 * true_spmm))
    assert st.z_display_mm() == pytest.approx(3.0, abs=0.01)       # DRO now equals the real 3 mm
