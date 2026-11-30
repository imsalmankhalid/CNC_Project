"""Per-axis handwheel direction (invert) and the main-screen layout that exposes it."""

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt5.QtCore import QPoint, QRect
from PyQt5.QtWidgets import QApplication, QPushButton, QLabel

import config as cfg
from core import settings_store
from core.motion_controller import MotionController
from core.state_manager import reset_state
from hal.mock_interface import MockInterface
from modes.standard_mode import StandardMode
from ui.screens.main_screen import MainScreen
from ui.theme import STYLESHEET

app = QApplication.instance() or QApplication([])


@pytest.fixture
def st():
    return reset_state()


@pytest.fixture
def hw():
    h = MockInterface()
    h.initialise()
    return h


def follow(hw, st, axis, counts):
    """Run the follower briefly and return the steps it issued on *axis*."""
    mc = MotionController(hw)
    mc.start()
    try:
        getattr(hw, f"simulate_{axis}_encoder")(counts)
        time.sleep(0.4)
    finally:
        mc.stop()
    return getattr(hw, f"{axis}_steps_issued")


# ── follower direction ────────────────────────────────────────────────────────

@pytest.mark.parametrize("axis", ["x", "z"])
def test_normal_direction_follows_the_wheel(hw, st, axis):
    assert follow(hw, st, axis, 3) > 0


@pytest.mark.parametrize("axis", ["x", "z"])
def test_inverted_axis_moves_opposite_to_the_wheel(hw, st, axis):
    setattr(st, f"invert_{axis}", True)
    assert follow(hw, st, axis, 3) < 0
    assert getattr(st, f"mtr_pos_{axis}") < 0


def test_invert_is_per_axis(hw, st):
    st.invert_x = True
    mc = MotionController(hw)
    mc.start()
    try:
        hw.simulate_x_encoder(3)
        hw.simulate_z_encoder(3)
        time.sleep(0.4)
    finally:
        mc.stop()
    assert hw.x_steps_issued < 0 < hw.z_steps_issued


@pytest.mark.parametrize("axis", ["x", "z"])
def test_inverted_axis_returns_to_start_when_wheel_reverses(hw, st, axis):
    setattr(st, f"invert_{axis}", True)
    mc = MotionController(hw)
    mc.start()
    try:
        getattr(hw, f"simulate_{axis}_encoder")(4)
        time.sleep(0.3)
        getattr(hw, f"simulate_{axis}_encoder")(-4)
        time.sleep(0.3)
    finally:
        mc.stop()
    assert abs(getattr(hw, f"{axis}_steps_issued")) <= 2


# ── persistence ───────────────────────────────────────────────────────────────

def test_invert_roundtrip_and_default():
    assert settings_store.load_invert("x") is False
    settings_store.save_invert("x", True)
    assert settings_store.load_invert("x") is True and settings_store.load_invert("z") is False


def test_saving_invert_keeps_jog_ratio():
    settings_store.save_jog_ratio("x", 3.0)
    settings_store.save_invert("x", True)
    assert settings_store.load_jog_ratio("x") == 3.0


# ── main screen ───────────────────────────────────────────────────────────────

@pytest.fixture
def screen(hw, st):
    s = MainScreen(StandardMode(hw))
    s.setStyleSheet(STYLESHEET)
    s.resize(800, 480)
    s.show()
    app.processEvents()
    yield s
    s.close()


def test_toggles_start_normal(screen):
    for axis in "xz":
        btn = screen._inv_btns[axis]
        assert not btn.isChecked() and btn.text() == "WHEEL NORMAL"


def test_clicking_toggle_sets_state_and_saves(screen, st):
    screen._inv_btns["x"].click()
    assert st.invert_x and not st.invert_z
    assert settings_store.load_invert("x") is True
    assert screen._inv_btns["x"].text() == "WHEEL REVERSED"
    screen._inv_btns["x"].click()
    assert not st.invert_x and settings_store.load_invert("x") is False
    screen._inv_btns["z"].click()
    assert st.invert_z and settings_store.load_invert("z") is True


def test_toggle_follows_state_changes(screen, st):
    st.invert_z = True
    screen._refresh()
    assert screen._inv_btns["z"].isChecked() and screen._inv_btns["z"].text() == "WHEEL REVERSED"


def test_saved_direction_is_restored_on_start(hw, st):
    settings_store.save_invert("z", True)
    s = MainScreen(StandardMode(hw))
    assert st.invert_z and s._inv_btns["z"].isChecked() and not s._inv_btns["x"].isChecked()


def test_jog_sliders_still_work_inside_the_axis_cards(screen, st):
    screen._jog_ui["z"][0].setValue(4)
    assert st.jog_ratio_z == pytest.approx(2.0)


def _rect_in(widget, ancestor) -> QRect:
    return QRect(widget.mapTo(ancestor, QPoint(0, 0)), widget.size())


def test_everything_fits_inside_800x480(screen):
    area = screen.rect()
    for w in screen.findChildren((QPushButton, QLabel)):
        if w is screen._alarm_banner or not w.isVisibleTo(screen):
            continue
        r = _rect_in(w, screen)
        assert area.contains(r), f"{w.objectName() or w.text()} sticks out: {r}"


def test_axis_card_controls_do_not_overlap(screen):
    for axis in "xz":
        toggle = screen._inv_btns[axis]
        slider, _ = screen._jog_ui[axis]
        minus, plus = screen._jog_btns[axis]
        parts = [_rect_in(w, screen) for w in (minus, slider, plus, toggle)]
        for i, a in enumerate(parts):
            for b in parts[i + 1:]:
                assert not a.intersects(b), f"{axis}: controls overlap"
        value = _rect_in(getattr(screen, f"_{axis}_val"), screen)
        assert all(not value.intersects(p) for p in parts)


def test_dro_values_are_large_and_unclipped(screen, st):
    st.mtr_pos_x, st.mtr_pos_z = 99999, -99999
    screen._refresh()
    for axis in "xz":
        lbl = getattr(screen, f"_{axis}_val")
        assert lbl.fontMetrics().horizontalAdvance(lbl.text()) <= lbl.width()
        assert lbl.height() >= 60


def test_button_labels_are_not_clipped(screen):
    buttons = [screen._btn_estop, screen._inv_btns["x"], screen._inv_btns["z"],
               *screen._hn_dir_btns.values()]
    for b in buttons:
        assert b.fontMetrics().horizontalAdvance(b.text()) <= b.width(), b.text()
    screen._inv_btns["x"].setChecked(True)               # longest label
    app.processEvents()
    assert screen._inv_btns["x"].fontMetrics().horizontalAdvance(
        screen._inv_btns["x"].text()) <= screen._inv_btns["x"].width()


def test_estop_reset_label_fits(screen, st):
    screen._on_estop()
    assert st.estop and screen._btn_estop.text() == "RESET\nE-STOP"
    r = _rect_in(screen._btn_estop, screen)
    assert screen.rect().contains(r)
    screen._on_estop()
    assert not st.estop
