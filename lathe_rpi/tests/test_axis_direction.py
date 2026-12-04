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
# Invert persistence (load_invert/save_invert) and the main-screen toggles are
# part of the HMI redesign, which is not ported to this branch yet.  The tests
# above cover the functional direction logic in the motion controller.
