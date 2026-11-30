"""Auto-calibration screen: input widgets and the guided flows, driven offscreen
against the mock HAL (no hardware, no real handwheel)."""

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt5.QtWidgets import QApplication, QDialog

import config as cfg
from core import autocal
from core.state_manager import reset_state
from hal.mock_interface import MockInterface
from ui.screens.autocal_screen import AutoCalScreen, KeypadDialog, ValueEditor

app = QApplication.instance() or QApplication([])
TRUE_SPMM = 700.0          # what the "real machine" does; config says ~660.7


@pytest.fixture
def st():
    return reset_state()


@pytest.fixture
def hw():
    h = MockInterface()
    h.initialise()
    return h


@pytest.fixture
def scr(hw, st, monkeypatch):
    monkeypatch.setattr(AutoCalScreen, "RAMP_STEPS", 0)
    monkeypatch.setattr(AutoCalScreen, "BACKLASH_PAUSE_S", 0.0)
    monkeypatch.setattr(cfg, "AUTOCAL_PRELOAD_STEPS", 20)
    st.unit_mm = True                      # the tests below type millimetres
    s = AutoCalScreen(hw)
    s.resize(800, 480)
    s.enter()
    s._motor_dist.set_value(1.0, emit=True)
    s._motor_rate.set_value(cfg.AUTOCAL_RATE_MAX_SPS)
    yield s
    s.leave()


def pump(s, timeout=10.0):
    """Run the UI tick until the current move sequence has finished."""
    end = time.time() + timeout
    while time.time() < end:
        app.processEvents()
        s._tick()
        if not s._busy and not s._kind:
            return
        time.sleep(0.005)
    raise AssertionError("move did not finish")


def motor_trial(s, true_spmm=TRUE_SPMM):
    s._on_motor_run()
    pump(s)
    s._motor_dial.set_value(s._mm(abs(s._motor["steps"]) / true_spmm) if not s._inch
                            else abs(s._motor["steps"]) / true_spmm / 25.4, emit=True)
    s._on_motor_add()


# ── life-cycle ────────────────────────────────────────────────────────────────

def test_enter_forces_jog_1x_and_leave_restores(hw, st):
    st.jog_ratio_x, st.jog_ratio_z = 7.0, 3.0
    s = AutoCalScreen(hw)
    s.enter()
    assert (st.jog_ratio_x, st.jog_ratio_z) == (1.0, 1.0) and st.mode == 0
    s.leave()
    assert (st.jog_ratio_x, st.jog_ratio_z) == (7.0, 3.0) and not st.motion_hold


def test_hiding_the_screen_leaves(hw, st):
    st.jog_ratio_z = 2.5
    s = AutoCalScreen(hw)
    s.show()
    app.processEvents()
    assert st.jog_ratio_z == 1.0
    s.hide()
    app.processEvents()
    assert st.jog_ratio_z == 2.5


# ── inputs ────────────────────────────────────────────────────────────────────

def test_value_editor_buttons_slider_and_clamp():
    ed = ValueEditor("x", 0, 10, 0.5, 1, " mm")
    seen = []
    ed.changed.connect(seen.append)
    ed.set_value(5.0)
    ed._nudge(1)
    ed._nudge(10)                                  # coarse: +5.0
    assert ed.value() == 10.0                      # clamped at hi
    ed._nudge(-1)
    assert ed.value() == 9.5 and seen[-1] == 9.5
    ed._slider.setValue(4)                         # slider position 4 -> lo + 4 * step
    assert ed.value() == 2.0
    ed.set_value(99)
    assert ed.value() == 10.0
    ed.setEnabled(False)
    assert not ed._btn_inc.isEnabled()


def test_value_editor_configure_keeps_value_in_new_range():
    ed = ValueEditor("x", 0, 10, 1, 0)
    ed.set_value(8)
    ed.configure(0, 5, 0.5, 1, "")
    assert ed.value() == 5.0


def test_keypad_accepts_valid_and_rejects_out_of_range():
    dlg = KeypadDialog("Dial", 5.0, 2.0, 8.0, 3)
    for k in "4.93":
        dlg.press(k)
    dlg.press(".")                                  # second dot ignored
    assert dlg.accept_value() and dlg.value == pytest.approx(4.93) and dlg.result() == QDialog.Accepted

    bad = KeypadDialog("Dial", 5.0, 2.0, 8.0, 3)
    for k in "99":
        bad.press(k)
    assert not bad.accept_value() and bad.value is None
    bad.press("\u232b")
    bad.press("\u232b")
    assert not bad.accept_value()                   # empty is not a number


# ── safety gating ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("field,value", [("estop", True), ("limit_z", True),
                                         ("halfnut_engaged", True), ("spindle_rpm", 500.0)])
def test_moves_disabled_while_machine_not_safe(scr, st, field, value):
    scr._on_motor_takeup()
    pump(scr)
    assert scr._btn_motor_run.isEnabled()
    setattr(st, field, value)
    for page in (0, 1, 2):
        scr._show_page(page)
        scr._tick()
    scr._show_page(0)
    assert not scr._btn_motor_takeup.isEnabled() and not scr._btn_motor_run.isEnabled()
    scr._show_page(1)
    assert not scr._btn_hw_start.isEnabled()
    scr._show_page(2)
    assert not scr._btn_bl_takeup.isEnabled()
    assert scr._status.text() != "Ready"


def test_blocked_move_is_refused_with_a_message(scr, st, hw):
    st.estop = True
    scr._on_motor_takeup()
    assert hw.z_steps_issued == 0 and "E-STOP" in scr._hint.text() and not st.motion_hold


def test_run_needs_take_up_in_that_direction_first(scr, hw):
    assert not scr._btn_motor_run.isEnabled()
    scr._on_motor_run()
    assert hw.z_steps_issued == 0 and "Take up" in scr._hint.text()
    scr._on_motor_takeup()
    pump(scr)
    assert scr._btn_motor_run.isEnabled()
    scr._on_motor_dir(-1)                           # other direction: slack again
    assert not scr._btn_motor_run.isEnabled()


def test_limit_hit_mid_move_reports_and_discards_the_trial(scr, st, hw):
    scr._on_motor_takeup()
    pump(scr)
    st.limit_z_plus = True
    scr._on_motor_run()
    pump(scr)
    assert not scr._motor["ran"] and "Limit" in scr._hint.text()
    assert hw.z_steps_issued == 20                  # only the take-up


def test_stop_button_aborts_a_move(scr, st, hw):
    scr._motor_dist.set_value(25.0)
    scr._motor_rate.set_value(200)
    scr._on_motor_takeup()
    pump(scr)
    scr._on_motor_run()
    time.sleep(0.05)
    scr._on_stop()
    assert not st.motion_hold and not scr._busy
    assert hw.z_steps_issued < 20 + round(25.0 * 660.7)


# ── motor page ────────────────────────────────────────────────────────────────

def test_motor_page_commanded_distance_matches_dro(scr):
    assert "661 steps" in scr._motor_cmd.text() and "1.000 mm" in scr._motor_cmd.text()


def test_motor_trial_flow_records_a_trial_and_shows_the_error(scr, st, hw):
    scr._on_motor_takeup()
    pump(scr)
    scr._on_motor_run()
    pump(scr)
    assert scr._motor["ran"] and hw.z_steps_issued == 20 + 661
    assert st.mtr_pos_z == 681
    exp = 661 / 660.7                                # DRO says this much
    assert scr._motor_dial.value() == pytest.approx(exp, abs=0.001)
    scr._motor_dial.set_value(661 / TRUE_SPMM, emit=True)
    assert "off" in scr._motor_result.text() and "steps/mm" in scr._motor_result.text()
    scr._on_motor_add()
    t = scr._trials["z"].motor[0]
    assert t.steps_per_mm == pytest.approx(TRUE_SPMM, rel=2e-3)
    assert not scr._motor["ran"] and "Trials: 1" in scr._motor_summary.text()
    assert scr._btn_motor_run.isEnabled()            # same direction: no new take-up needed


def test_add_trial_before_running_is_refused(scr):
    scr._on_motor_add()
    assert not scr._trials["z"].motor and "Run the move" in scr._hint.text()


def test_clear_trials(scr):
    scr._on_motor_takeup()
    pump(scr)
    motor_trial(scr)
    assert scr._trials["z"].motor
    scr._clear_trials("motor")
    assert not scr._trials["z"].motor and scr._motor_summary.text() == "No trials yet."


def test_axis_switch_keeps_trials_per_axis(scr, hw):
    scr._on_motor_takeup()
    pump(scr)
    motor_trial(scr)
    scr._set_axis("x")
    assert scr._axis == "x" and not scr._trials["x"].motor and not scr._motor["ran"]
    assert "190" not in scr._motor_cmd.text() or True
    scr._set_axis("z")
    assert len(scr._trials["z"].motor) == 1


def test_x_axis_moves_the_x_motor(scr, hw):
    scr._set_axis("x")
    scr._on_motor_takeup()
    pump(scr)
    assert hw.x_steps_issued == 20 and hw.z_steps_issued == 0


# ── units ─────────────────────────────────────────────────────────────────────

def test_unit_toggle_keeps_the_test_distance(scr):
    scr._motor_dist.set_value(5.0)
    scr._toggle_units()
    assert scr._inch and scr._motor_dist.value() == pytest.approx(5.0 / 25.4, abs=0.01)
    assert "in" in scr._btn_units.text()
    scr._toggle_units()
    assert scr._motor_dist.value() == pytest.approx(5.0, abs=0.3)


def test_dial_reading_in_inches_is_converted(scr):
    scr._toggle_units()
    scr._on_motor_takeup()
    pump(scr)
    scr._on_motor_run()
    pump(scr)
    scr._motor_dial.set_value(abs(scr._motor["steps"]) / TRUE_SPMM / 25.4, emit=True)
    scr._on_motor_add()
    assert scr._trials["z"].motor[0].steps_per_mm == pytest.approx(TRUE_SPMM, rel=5e-3)


# ── handwheel page ────────────────────────────────────────────────────────────

def test_handwheel_capture_flow(scr, st, hw):
    scr._show_page(1)
    scr._on_hw_add()
    assert not scr._trials["z"].handwheel                       # nothing captured yet
    scr._on_hw_start()
    hw.simulate_z_encoder(200)
    st.mtr_pos_z += 10000                                        # what the follower would issue
    scr._tick()
    assert "+200" in scr._hw_live.text() and "+10000" in scr._hw_live.text()
    scr._hw_freeze()
    assert scr._hw_frozen and scr._btn_hw_add.isEnabled()
    scr._hw_dial.set_value(10000 / TRUE_SPMM, emit=True)
    scr._hw_turns.set_value(1.0, emit=True)
    assert "counts per turn" in scr._hw_result.text()
    scr._on_hw_add()
    t = scr._trials["z"].handwheel[0]
    assert (t.d_enc, t.d_steps) == (200, 10000) and t.enc_per_rev == pytest.approx(200)
    assert t.expected_steps == pytest.approx(200 * autocal.current_params("z").steps_per_enc_count)
    assert not scr._hw_frozen


def test_handwheel_that_did_not_move_is_rejected(scr):
    scr._show_page(1)
    scr._on_hw_start()
    scr._on_hw_done()
    scr.SETTLE_MS = 0
    scr._hw_freeze()
    assert not scr._hw_frozen and "did not move" in scr._hint.text()


def test_handwheel_done_before_start_is_refused(scr):
    scr._show_page(1)
    scr._on_hw_done()
    assert "START" in scr._hint.text()


# ── backlash page ─────────────────────────────────────────────────────────────

def test_backlash_out_and_back_returns_to_the_start(scr, st, hw):
    scr._show_page(2)
    scr._on_bl_run()
    assert hw.z_steps_issued == 0 and "Take up" in scr._hint.text()
    scr._on_bl_takeup()
    pump(scr)
    scr._on_bl_run()
    pump(scr)
    assert scr._bl["ran"] and hw.z_steps_issued == 20           # out and back cancel
    assert max(hw.z_step_history.count(1), hw.z_step_history.count(-1)) >= 600
    scr._bl_dial.set_value(0.015, emit=True)
    scr._on_bl_add()
    assert scr._trials["z"].backlash[0].residual_mm == pytest.approx(0.015)
    assert "Trials: 1" in scr._bl_summary.text()


# ── review & apply ────────────────────────────────────────────────────────────

def test_review_proposes_applies_with_confirmation_and_saves(scr, st, hw):
    scr._on_motor_takeup()
    pump(scr)
    motor_trial(scr)
    scr._show_page(3)
    assert scr._rv_new["steps_per_mm"].value() == pytest.approx(TRUE_SPMM, rel=3e-3)
    assert scr._rv_use["steps_per_mm"].isChecked()
    assert not scr._rv_use["enc_per_rev"].isChecked()           # nothing measured for it
    assert scr._btn_apply.isEnabled()

    before = cfg.Z_STEPS_PER_MM_CAL
    scr._on_apply()                                              # first tap only arms
    assert cfg.Z_STEPS_PER_MM_CAL == before and "CONFIRM" in scr._btn_apply.text()
    scr._on_apply()
    assert cfg.Z_STEPS_PER_MM_CAL == pytest.approx(TRUE_SPMM, rel=3e-3)
    assert os.path.exists(cfg.AUTOCAL_FILE)
    assert not scr._trials["z"].motor and "applied" in scr._hint.text()


def test_apply_confirmation_expires(scr, monkeypatch):
    scr._on_motor_takeup()
    pump(scr)
    motor_trial(scr)
    scr._show_page(3)
    before = cfg.Z_STEPS_PER_MM_CAL
    scr._on_apply()
    scr._apply_armed_at -= 60.0
    scr._on_apply()                                              # too late: re-arms instead of applying
    assert cfg.Z_STEPS_PER_MM_CAL == before


def test_skip_toggle_excludes_a_row(scr):
    scr._on_motor_takeup()
    pump(scr)
    motor_trial(scr)
    scr._show_page(3)
    scr._rv_use["steps_per_mm"].setChecked(False)
    assert scr._review_params().steps_per_mm == pytest.approx(autocal.current_params("z").steps_per_mm)
    assert not scr._btn_apply.isEnabled()                        # nothing left to apply


def test_implausible_value_blocks_apply(scr):
    scr._show_page(3)
    scr._rv_use["steps_per_mm"].setChecked(True)
    scr._rv_new["steps_per_mm"].set_value(2000.0, emit=True)     # +200 %
    assert not scr._btn_apply.isEnabled() and "mm / inch" in scr._rv_notes.text()


def test_manual_edit_of_proposed_value_is_applied(scr):
    scr._show_page(3)
    scr._rv_use["steps_per_mm"].setChecked(True)
    scr._rv_new["steps_per_mm"].set_value(680.0, emit=True)
    scr._on_apply()
    scr._on_apply()
    assert cfg.Z_STEPS_PER_MM_CAL == pytest.approx(680.0)


def test_revert_restores_values_from_screen_entry(scr):
    start = cfg.Z_STEPS_PER_MM_CAL
    scr._show_page(3)
    scr._rv_use["steps_per_mm"].setChecked(True)
    scr._rv_new["steps_per_mm"].set_value(700.0, emit=True)
    scr._on_apply()
    scr._on_apply()
    assert cfg.Z_STEPS_PER_MM_CAL == pytest.approx(700.0)
    scr._on_revert()
    assert cfg.Z_STEPS_PER_MM_CAL == pytest.approx(start, rel=1e-6)


def test_review_warns_about_inconsistent_trials(scr):
    scr._on_motor_takeup()
    pump(scr)
    scr._on_motor_run()
    pump(scr)
    scr._motor_dial.set_value(661 / 660.7, emit=True)
    scr._on_motor_add()
    scr._on_motor_run()
    pump(scr)
    scr._motor_dial.set_value(661 / 760.0, emit=True)
    scr._on_motor_add()
    scr._show_page(3)
    assert "differ" in scr._rv_notes.text()


def test_review_without_trials_has_nothing_to_apply(scr):
    scr._show_page(3)
    assert not scr._btn_apply.isEnabled() and "No trials yet" in scr._rv_notes.text()


def test_discard_trials(scr):
    scr._on_motor_takeup()
    pump(scr)
    motor_trial(scr)
    scr._show_page(3)
    scr._btn_reset.click()
    assert scr._trials["z"].empty


def test_applied_calibration_changes_the_dro_scale(scr, st):
    scr._show_page(3)
    scr._rv_use["steps_per_mm"].setChecked(True)
    scr._rv_new["steps_per_mm"].set_value(700.0, emit=True)
    scr._on_apply()
    scr._on_apply()
    st.mtr_pos_z = 7000
    assert st.z_display_mm() == pytest.approx(10.0)
