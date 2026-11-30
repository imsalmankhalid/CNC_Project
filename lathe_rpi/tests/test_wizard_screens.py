"""Redesigned wizard screens (thread / profile / radius): step track, hero card, +/- hold
repeat, run progress, faults, unit-aware text and steps, and the lower area switching."""

import os
import sys
import threading

if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt5.QtWidgets import QApplication

import config as cfg
from core.state_manager import reset_state
from demo import setup_profile_job, setup_sphere_job, setup_thread_job
from hal.mock_interface import MockInterface
from modes.profile_mode import ProfileMode
from modes.radius_mode import RadiusMode
from modes.threading_mode import ThreadingMode
from ui.screens.profile_screen import ProfileScreen
from ui.screens.radius_screen import RadiusScreen
from ui.screens.thread_screen import ThreadScreen
from ui.theme import STYLESHEET
from ui.wizard import RepeatButton, StepTrack, fmt_len

app = QApplication.instance() or QApplication([])


@pytest.fixture
def st():
    s = reset_state()
    s.unit_mm = True
    return s


@pytest.fixture
def hw():
    h = MockInterface()
    h.initialise()
    return h


def make(cls, mode_cls, hw):
    mode = mode_cls(hw)
    mode.enter()
    scr = cls(mode)
    scr.setStyleSheet(STYLESHEET)
    scr.resize(800, 480)
    scr.show()
    app.processEvents()
    return mode, scr


def visible(w):
    return w.isVisibleTo(w.window())


# ── structure ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("cls,mode_cls", [(ThreadScreen, ThreadingMode), (ProfileScreen, ProfileMode),
                                          (RadiusScreen, RadiusMode)])
def test_every_mode_step_is_described_by_the_screen(cls, mode_cls, hw, st):
    """No step the mode can reach may be missing from the screen's STEPS / PHASES."""
    steps = {0, 2, 4, 6, 8, 11, 20, 22, 24, 30, 31, 40} if cls is ThreadScreen else (
        {0, 4, 7, 10, 20, 30, 40} if cls is ProfileScreen else {0, 2, 4, 7, 10, 13, 16, 20, 30, 40, 50})
    assert steps <= set(cls.STEPS)
    in_phases = {s for _, group in cls.PHASES for s in group}
    assert steps <= in_phases


def test_track_follows_the_step(hw, st):
    m, s = make(ThreadScreen, ThreadingMode, hw)
    assert s._track._current == 0
    for step, phase in ((6, 0), (8, 1), (22, 2), (31, 3), (40, 4)):
        m.step = step
        m._notify()
        app.processEvents()
        assert s._track._current == phase, step
    assert not s._track.grab().isNull()


def test_choice_steps_show_minus_plus_and_accept(hw, st):
    m, s = make(ThreadScreen, ThreadingMode, hw)
    assert visible(s._btn_dec) and visible(s._btn_inc) and visible(s._btn_ok)
    assert s._value.text() == m.current_thread_name
    s._btn_inc.step.emit()
    assert s._value.text() == m.current_thread_name == "M2x0.4" or m.setup.size_idx == 1
    s._btn_dec.step.emit()
    assert m.setup.size_idx == 0


def test_touch_steps_show_live_dro_and_hide_minus_plus(hw, st):
    m, s = make(ThreadScreen, ThreadingMode, hw)
    m.step = 8
    m._notify()
    st.mtr_pos_x = round(2.5 * cfg.X_MTR_CNT_PER_REV / cfg.X_PITCH)
    s._tick()
    assert not visible(s._btn_dec) and not visible(s._btn_inc)
    assert s._value.text().startswith("X +2.4") or s._value.text().startswith("X +2.5")
    assert "Z +0.000" in s._value.text()
    assert s._btn_ok.text().endswith("ACCEPT")


def test_accept_button_drives_the_mode(hw, st):
    m, s = make(ThreadScreen, ThreadingMode, hw)
    s._btn_ok.click()
    assert m.step == 2
    s._btn_ok.click()
    assert m.step == 4


def test_ready_step_has_run_button_and_rpm_line(hw, st):
    m, s = make(ThreadScreen, ThreadingMode, hw)
    setup_thread_job(m, st, length_mm=12.0)
    st.spindle_rpm = 420.0
    m._notify()
    assert m.step == 30
    assert s._btn_ok.text().endswith("RUN PASS") and visible(s._btn_ok)
    assert "Spindle 420 rpm" in s._sub.text() and "passes to go" in s._sub.text()
    assert "left" not in s._prompt.text()


def test_running_thread_pass_shows_progress_and_stop(hw, st):
    m, s = make(ThreadScreen, ThreadingMode, hw)
    setup_thread_job(m, st, length_mm=12.0)
    st.auto_motion = True
    m.step, m.setup.pass_num = 31, 3
    m._pass_begin()
    m._notify()
    assert not visible(s._btn_ok) and not visible(s._btn_dec)
    assert s._btn_exit.text().endswith("STOP")
    assert visible(s._bar) and s._bar.value() == 3 and s._bar.maximum() == len(m.setup.schedule)
    assert "left" in s._value.text()
    assert s._prompt.text() == "Running ..."


def test_done_hides_the_main_button(hw, st):
    m, s = make(ProfileScreen, ProfileMode, hw)
    m.step = 40
    m.setup.pass_total = 8
    m._notify()
    assert not visible(s._btn_ok) and "DONE" in s._value.text()
    assert s._btn_exit.text().endswith("EXIT")


def test_fault_is_shown_in_red_and_cleared_by_the_next_action(hw, st):
    m, s = make(ThreadScreen, ThreadingMode, hw)
    m.step = 24
    m.setup.z_end = 0
    st.mtr_pos_z = 100
    m._notify()
    s._btn_ok.click()                                     # Z start too close to Z end
    assert "at least" in s._sub.text() and s._sub.text().startswith("\u2715")
    assert "color" in s._sub.styleSheet()
    st.mtr_pos_z = round(20 * cfg.Z_MTR_CNT_PER_REV / cfg.Z_PITCH)
    s._btn_ok.click()
    assert m.step == 30 and "color" not in s._sub.styleSheet()


def test_profile_retract_too_close_gives_a_reason(hw, st):
    m, s = make(ProfileScreen, ProfileMode, hw)
    s._btn_ok.click()                                     # 0: stock touched at x = 0
    assert m.step == 4
    s._btn_ok.click()                                     # retract at the same place
    assert m.step == 4 and "outside the stock" in m.fault and "outside the stock" in s._sub.text()


def test_radius_retract_must_be_outside_the_stock(hw, st):
    m, s = make(RadiusScreen, RadiusMode, hw)
    m.step = 10
    m.setup.stock_rad_cnt = 500
    st.mtr_pos_x = 100
    m._notify()
    s._btn_ok.click()
    assert m.step == 10 and "outside the stock" in s._sub.text()
    st.mtr_pos_x = 900
    s._btn_ok.click()
    assert m.step == 13 and not m.fault


def test_radius_stopped_step_shows_the_reason(hw, st):
    m, s = make(RadiusScreen, RadiusMode, hw)
    m.step = 50
    m.fault = "Z limit switch"
    m._notify()
    assert "STOPPED" in s._value.text() and "Z limit switch" in s._sub.text()
    assert not visible(s._btn_ok)


# ── summary / lower area ──────────────────────────────────────────────────────

def test_summary_card_lists_the_job(hw, st):
    m, s = make(RadiusScreen, RadiusMode, hw)
    texts = [v.text() for _, v in s._summary_labels]
    assert "External Radius" in texts or "Internal Radius" in texts
    assert "Round" in texts


def test_lower_area_shows_work_view_only_when_the_job_exists(hw, st, monkeypatch):
    monkeypatch.setattr(cfg, "ANIMATION_ENABLED", True)
    m, s = make(RadiusScreen, RadiusMode, hw)
    assert s._view is not None and s._lower.currentIndex() == 0
    setup_sphere_job(m, st)
    m._notify()
    assert m.step == 20 and s._lower.currentIndex() == 1
    assert s._view._timer.isActive()


def test_summary_only_when_animation_is_disabled(hw, st, monkeypatch):
    monkeypatch.setattr(cfg, "ANIMATION_ENABLED", False)
    m, s = make(RadiusScreen, RadiusMode, hw)
    assert s._view is None and s._lower.count() == 1
    setup_sphere_job(m, st)
    m._notify()
    assert s._lower.currentIndex() == 0


# ── units ─────────────────────────────────────────────────────────────────────

def test_lengths_follow_the_dro_unit(hw, st):
    assert fmt_len(25.4) == "25.400 mm"
    st.unit_mm = False
    assert fmt_len(25.4) == "1.0000 in" and fmt_len(2.54, signed=True) == "+0.1000 in"


def test_radius_steps_are_round_in_inches(hw, st):
    st.unit_mm = False
    rm = RadiusMode(hw)
    rm.enter()
    rm.step = 13
    start = rm.setup.arc_radius_mm
    rm.select_next()
    assert rm.setup.arc_radius_mm - start == pytest.approx(0.025 * 25.4)
    st.unit_mm = True
    rm.select_next()
    assert rm.setup.arc_radius_mm - (start + 0.025 * 25.4) == pytest.approx(0.5)


def test_doc_and_od_steps_follow_the_unit(hw, st):
    xc = cfg.X_MTR_CNT_PER_REV / cfg.X_PITCH
    pm = ProfileMode(hw)
    pm.enter()
    pm.step = 20
    pm.setup.cut_depth_cnt = round(0.5 * xc)
    st.unit_mm = False
    before = pm.setup.cut_depth_cnt
    pm.select_next()
    assert (pm.setup.cut_depth_cnt - before) / xc == pytest.approx(0.002 * 25.4, abs=0.002)
    tm = ThreadingMode(hw)
    tm.enter()
    tm.step = 6
    tm.select_next()
    assert tm.setup.od_meas_offset == pytest.approx(0.0005 * 25.4, abs=1e-4)
    st.unit_mm = True
    tm.select_prev()
    assert tm.setup.od_meas_offset == pytest.approx(0.0005 * 25.4 - 0.01, abs=1e-4)


# ── hold-to-repeat ────────────────────────────────────────────────────────────

def test_repeat_button_steps_once_on_press_and_speeds_up_while_held():
    b = RepeatButton("+")
    count = []
    b.step.connect(lambda: count.append(1))
    b.pressed.emit()
    assert len(count) == 1 and b._timer.isActive() and b._timer.interval() == b.FIRST_MS
    intervals = []
    for _ in range(12):
        b._repeat()
        intervals.append(b._timer.interval())
    assert len(count) == 13
    assert intervals == sorted(intervals, reverse=True) and intervals[-1] == b.MIN_MS
    b.released.emit()
    assert not b._timer.isActive()


def test_holding_plus_runs_the_radius_up_quickly(hw, st):
    m, s = make(RadiusScreen, RadiusMode, hw)
    m.step = 13
    m._notify()
    start = m.setup.arc_radius_mm
    s._btn_inc.pressed.emit()
    for _ in range(20):
        s._btn_inc._repeat()
    s._btn_inc.released.emit()
    assert m.setup.arc_radius_mm == pytest.approx(start + 21 * 0.5)


# ── thread-safety: modes notify from a motion thread ──────────────────────────

def test_step_changes_from_a_worker_thread_reach_the_gui_thread(hw, st):
    m, s = make(RadiusScreen, RadiusMode, hw)
    seen = []
    orig = s._refresh

    def spy():
        seen.append(threading.current_thread() is threading.main_thread())
        orig()

    s._refresh = spy
    m.step = 30
    t = threading.Thread(target=m._notify)
    t.start()
    t.join()
    for _ in range(5):
        app.processEvents()
    assert seen and all(seen), "widgets must only be touched on the GUI thread"


def test_step_track_paints_all_phase_states():
    t = StepTrack(["A", "B", "C"])
    t.resize(600, 40)
    t.set_current(1)
    img = t.grab().toImage()
    assert img.width() == 600 and not img.isNull()
