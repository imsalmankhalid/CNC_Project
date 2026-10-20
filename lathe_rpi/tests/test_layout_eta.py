"""Layout and time-remaining tests: every screen fits the 800x480 panel, and the
estimate is sane before, during and after a job."""

import os
import sys

if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")   # real metrics offscreen
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import time

import pytest
from PyQt5.QtWidgets import QApplication

import config as cfg
from demo import setup_profile_job, setup_sphere_job, setup_thread_job
from modes.base_mode import BaseMode
from modes.profile_mode import ProfileMode
from modes.radius_mode import RadiusMode
from modes.threading_mode import ThreadingMode
from tests.test_threading_passes import Spindle

app = QApplication.instance() or QApplication([])
PANEL_W, PANEL_H = cfg.DISPLAY_WIDTH, cfg.DISPLAY_HEIGHT


def test_every_screen_fits_the_panel(hw, tmp_path, monkeypatch):
    monkeypatch.setattr(cfg, "CALIBRATION_FILE", tmp_path / "cal.json")
    monkeypatch.setattr(cfg, "FULLSCREEN", False)
    from PyQt5.QtGui import QFontDatabase
    if not QFontDatabase().families():
        pytest.skip("no fonts available to Qt - minimum sizes would be meaningless")
    from ui.app import MainWindow
    w = MainWindow(hw=hw)
    too_big = []
    for i in range(w._stack.count()):
        hint = w._stack.widget(i).minimumSizeHint()
        if hint.width() > PANEL_W or hint.height() > PANEL_H:
            too_big.append(f"{type(w._stack.widget(i)).__name__} {hint.width()}x{hint.height()}")
    w.close()
    assert not too_big, f"screens larger than {PANEL_W}x{PANEL_H}: {too_big}"


def test_format_duration():
    f = BaseMode.format_duration
    assert (f(0), f(8.4), f(102), f(3599.4), f(3599.6), f(3725)) == (
        "0:00", "0:08", "1:42", "59:59", "1 h 00 min", "1 h 02 min")


def _profile(hw, state, feed):
    pm = ProfileMode(hw)
    pm.enter()
    setup_profile_job(pm, state)
    state.feed_rate_mm = feed
    return pm


def test_estimate_scales_with_feed_and_passes(hw_state):
    hw, state = hw_state
    pm = _profile(hw, state, 300.0)
    slow = pm.time_left()
    state.feed_rate_mm = 600.0
    fast = pm.time_left()
    rapids = slow - 2 * (slow - fast)          # rapid moves don't depend on the feed
    assert slow > fast > slow / 2 and 0 <= rapids < 0.2 * slow
    assert pm.time_left() == pytest.approx(sum(pm.pass_seconds(k) for k in range(pm.setup.pass_total)))


def test_estimate_learns_from_completed_passes(hw_state):
    hw, state = hw_state
    pm = _profile(hw, state, 300.0)
    n, plan = pm.setup.pass_total, pm.pass_seconds(0)
    pm._pass_actual = {0: plan * 2.0, 1: pm.pass_seconds(1) * 2.0}   # machine runs at half speed
    pm.setup.pass_current = 3                                         # pass 3 starting
    pm._pass_begin()
    left = pm.time_left()
    expected = 2.0 * sum(pm.pass_seconds(k) for k in range(2, n))
    assert left == pytest.approx(expected, rel=0.02)
    pm._pass_t0 -= 5.0                                                # 5 s into pass 3
    assert pm.time_left() == pytest.approx(expected - 5.0, rel=0.02)


def test_estimate_counts_down_to_zero_over_a_real_run(state, monkeypatch):
    from hal.sim_interface import SimInterface
    hw = SimInterface()                      # real step time: rapids cost what the plan assumes
    hw.initialise()
    rm = RadiusMode(hw)
    rm.enter()
    setup_sphere_job(rm, state)
    rm.setup.cut_depth_cnt = int(2.5 * cfg.X_MTR_CNT_PER_REV / cfg.X_PITCH)   # few, short passes
    rm._calc_arc_passes()
    state.feed_rate_mm = 400.0
    samples, real_step = [], rm._step

    def spy(axis, n):
        real_step(axis, n)
        if hw.z_steps_issued % 200 == 0:
            samples.append(rm.time_left())

    monkeypatch.setattr(rm, "_step", spy)
    t0, before = time.monotonic(), rm.time_left()
    rm._run_arc()
    took = time.monotonic() - t0
    assert rm.step == 40
    assert before == pytest.approx(took, rel=0.35), "first estimate within 35 % of the real run"
    assert samples[-1] < 0.15 * before, "estimate approaches zero at the end"
    worst_rise = max(b - a for a, b in zip(samples, samples[1:]))
    assert worst_rise < 0.25 * before, "estimate must not jump up during the run"


def test_thread_estimate_uses_spindle_rpm(hw_state, monkeypatch):
    hw, state = hw_state
    monkeypatch.setattr(cfg, "MAX_STEP_RATE_HZ", 1e9)        # isolate the spindle-synced part
    tm = ThreadingMode(hw)
    tm.enter()
    setup_thread_job(tm, state, length_mm=6.0)
    state.spindle_rpm = 300.0
    at300 = tm.time_left()
    state.spindle_rpm = 600.0
    at600 = tm.time_left()
    assert at600 == pytest.approx(at300 / 2, rel=0.02)
    with Spindle(hw, state, rpm=600):
        t0 = time.monotonic()
        tm._run_thread_pass()
        took = time.monotonic() - t0
    assert tm.pass_seconds(0) == pytest.approx(took, rel=0.6)
    s = tm.setup
    ratio = min(max(tm._pass_actual[0] / tm.pass_seconds(0), 0.5), 3.0)
    expected = ratio * sum(tm.pass_seconds(k) for k in range(1, len(s.schedule)))
    assert s.pass_num == 1 and tm.time_left() == pytest.approx(expected, rel=0.01), \
        "remaining passes scaled by what the completed pass really took"
