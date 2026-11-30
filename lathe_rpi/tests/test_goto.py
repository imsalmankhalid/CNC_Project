"""GO TO moves (core/goto.py), the half-nut progress/start-of-cut, and the DRO-screen job banner."""

import os
import sys
import time

if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt5.QtWidgets import QApplication

import config as cfg
from core.goto import PositionMover
from core.halfnut import HalfNutController

app = QApplication.instance() or QApplication([])


@pytest.fixture
def mover(hw_state, monkeypatch):
    hw, st = hw_state
    monkeypatch.setattr(cfg, "GOTO_RATE_MM_MIN", 3000.0)
    monkeypatch.setattr(cfg, "GOTO_ACCEL_MM_S2", 2000.0)
    return PositionMover(hw), hw, st


def _wait(m, timeout=5.0):
    m.wait(timeout)
    assert not m.running


def test_moves_to_the_z_stop_exactly_and_releases_the_axis(mover, trace):
    m, hw, st = mover
    st.mem_stop_z[0] = 2000
    assert m.start("zstop") == ""
    assert st.auto_motion
    _wait(m)
    assert st.mtr_pos_z == 2000 == hw.z_steps_issued
    assert not st.auto_motion and st.job_text == "" and st.job_result == "target"
    assert trace("goto.done")[-1]["result"] == "target"


def test_returns_to_the_start_of_the_last_cut(mover):
    m, hw, st = mover
    st.mtr_pos_z, st.cut_start_z = 1500, -300
    assert m.start("cut_start") == ""
    _wait(m)
    assert st.mtr_pos_z == -300 and hw.z_steps_issued == -1800


@pytest.mark.parametrize("setup, reason", [
    (lambda st: setattr(st, "estop", True), "E-STOP"),
    (lambda st: setattr(st, "mode", 1), "DRO screen"),
    (lambda st: setattr(st, "halfnut_engaged", True), "half-nut"),
    (lambda st: setattr(st, "motion_hold", True), "calibration"),
    (lambda st: None, "not set"),
])
def test_refuses_unsafe_or_unset_moves(mover, setup, reason):
    m, hw, st = mover
    setup(st)
    assert reason in m.start("zstop")
    assert hw.z_steps_issued == 0 and not st.auto_motion


def test_refuses_when_already_there(mover):
    m, _hw, st = mover
    st.mem_stop_z[0] = st.mtr_pos_z = 50
    assert m.start("zstop") == "already there"


@pytest.mark.parametrize("trip, result", [("estop", "estop"), ("stop", "abort"), ("limit", "limit")])
def test_stops_midway(mover, monkeypatch, trip, result):
    m, hw, st = mover
    monkeypatch.setattr(cfg, "GOTO_RATE_MM_MIN", 60.0)          # slow: ~11 steps/s per mm... long move
    st.mem_stop_z[0] = 100_000
    assert m.start("zstop") == ""
    time.sleep(0.15)
    if trip == "estop":
        st.estop = True
    elif trip == "stop":
        m.stop()
    else:
        st.limit_z_plus = True
    _wait(m)
    assert st.job_result == result and 0 < st.mtr_pos_z < 100_000
    assert not st.auto_motion


def test_limit_behind_does_not_stop_the_move(mover):
    m, _hw, st = mover
    st.mem_stop_z[0] = 500
    st.limit_z_minus = True
    m.start("zstop")
    _wait(m)
    assert st.job_result == "target" and st.mtr_pos_z == 500


def test_progress_is_published_while_moving(mover, monkeypatch):
    m, _hw, st = mover
    monkeypatch.setattr(cfg, "GOTO_RATE_MM_MIN", 120.0)
    st.mem_stop_z[0] = 3000
    m.start("zstop")
    time.sleep(0.2)
    assert st.job_text and 0 < st.job_frac < 1 and st.job_eta_s > 0
    m.stop()
    _wait(m)


def test_halfnut_feed_records_start_of_cut_and_progress(hw_state, monkeypatch):
    hw, st = hw_state
    monkeypatch.setattr(cfg, "HALFNUT_START_FEED_MM", 1000.0)
    st.mtr_pos_z, st.feed_rate_mm, st.halfnut_dir = 700, 1000.0, 1
    st.mem_stop_z[0] = 760
    hw.set_halfnut(True)
    hn = HalfNutController(hw)
    seen = []
    orig = hn._report
    hn._report = lambda *a: (orig(*a), seen.append((st.job_text, st.job_frac)))[0]
    hn._running = True
    hn._feed()
    assert st.cut_start_z == 700 and st.mtr_pos_z == 760 and st.job_result == "target"
    assert seen[0][0] == "FEED \u2192 Z-STOP" and seen[-1][1] == pytest.approx(1.0)


def test_report_without_a_stop_has_no_eta(hw_state):
    hw, st = hw_state
    hn = HalfNutController(hw)
    hn._report(10, 100, 50.0, False)
    assert st.job_frac == st.job_eta_s == -1.0
    hn._report(25, 100, 60.0, True)
    assert st.job_frac == 0.25 and st.job_eta_s == pytest.approx(75 / cfg.Z_STEPS_PER_MM * 60 / 60.0)


# ── DRO screen ────────────────────────────────────────────────────────────────

@pytest.fixture
def screen(hw_state):
    from modes.standard_mode import StandardMode
    from ui.screens.main_screen import MainScreen
    hw, st = hw_state
    s = MainScreen(StandardMode(hw))
    s._timer.stop()
    return s, st


def test_dialog_enables_only_reachable_targets(screen):
    from ui.goto_dialog import GotoDialog
    s, st = screen
    st.mem_stop_z[0] = 1234
    d = GotoDialog(s._mover, s)
    assert d.buttons["zstop"].isEnabled() and not d.buttons["cut_start"].isEnabled()
    assert "not set" in d.buttons["cut_start"].text()
    st.estop = True
    d = GotoDialog(s._mover, s)
    assert not any(b.isEnabled() for b in d.buttons.values()) and "E-STOP" in d.note.text()
    d.buttons["zstop"].setEnabled(True)
    d.buttons["zstop"].click()
    assert d.choice == "zstop"


def test_banner_shows_progress_and_beeps_at_the_target(screen, monkeypatch):
    from ui import sounds
    s, st = screen
    played = []
    monkeypatch.setattr(sounds, "play", lambda ev, background=True: played.append(ev))
    st.job_text, st.job_frac, st.job_eta_s = "FEED \u2192 Z-STOP", 0.4, 83.0
    s._refresh()
    text = s._alarm_banner.text()
    assert "FEED" in text and "40 %" in text and "1:23 left" in text
    assert s._job_bar.isVisibleTo(s) and not s._btn_modes.isEnabled()
    st.job_text, st.job_result = "", "target"
    s._refresh()
    assert played == ["move_done"] and s._alarm_banner.text() == "LIMITS OK"
    assert s._btn_modes.isEnabled()


def test_goto_button_starts_and_stops_a_move(screen, monkeypatch):
    s, st = screen
    import ui.goto_dialog as gd
    monkeypatch.setattr(cfg, "GOTO_RATE_MM_MIN", 60.0)
    st.mem_stop_z[0] = 100_000

    class Pick(gd.GotoDialog):
        def exec_(self):
            self.choice = "zstop"
            return 1
    monkeypatch.setattr(gd, "GotoDialog", Pick)
    s._btn_goto.click()
    assert s._mover.running
    s._refresh()
    assert "STOP" in s._btn_goto.text()
    s._btn_goto.click()
    s._mover.wait(5)
    assert st.job_result == "abort"
