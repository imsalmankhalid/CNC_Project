"""E-STOP acts on the hardware: ClearPath ENABLE dropped, physical switch input, latching."""

import importlib
import sys

import pytest

import config as cfg
from core.motion_controller import MotionController
from tests import fake_gpio


@pytest.fixture
def mc(hw_state, monkeypatch):
    hw, st = hw_state
    monkeypatch.setattr(cfg, "JOG_X_SMOOTH_S", 0)
    t = [100.0]
    m = MotionController(hw)
    m._clock = lambda: t[0]
    m._resync_encoders()
    return m, hw, st, t


def test_estop_drops_both_enables_and_reset_restores_them(mc, trace):
    m, hw, st, t = mc
    st.estop = True
    m._check_estop()
    assert not hw.z_enabled and not hw.x_enabled
    assert trace("safety.drives")[-1]["enabled"] == "False"
    st.estop = False
    m._check_estop()
    assert hw.z_enabled and hw.x_enabled
    assert trace("safety.drives")[-1]["enabled"] == "True"


def test_handwheel_waits_for_drives_to_come_ready_after_reset(mc):
    m, hw, st, t = mc
    st.estop = True
    m._check_estop()
    st.estop = False
    m._check_estop()
    hw.simulate_x_encoder(20)
    m._handwheel_cycle()
    assert hw.x_steps_issued == 0, "drive still settling"
    t[0] += cfg.DRIVE_ENABLE_SETTLE_S + 0.01
    hw.simulate_x_encoder(20)
    m._handwheel_cycle()
    assert hw.x_steps_issued > 0
    assert hw.x_steps_issued <= 20 * cfg.X_COUNT_ADJUST + 1, "wheel turned while settling is dropped"


def test_physical_switch_trips_and_latches(mc, trace):
    m, hw, st, _t = mc
    hw.estop_input = True
    m._check_estop()
    assert st.estop and not hw.z_enabled
    assert trace("safety.estop")[-1]["source"] == "switch"
    st.estop = False                       # RESET on screen while the switch is still open
    m._check_estop()
    assert st.estop and not hw.z_enabled, "reset refused while the switch is open"
    hw.estop_input = False                 # released: still latched until RESET
    m._check_estop()
    assert st.estop and not hw.z_enabled
    st.estop = False
    m._check_estop()
    assert hw.z_enabled and hw.x_enabled


def test_estop_aborts_a_running_pulse_train(mc):
    m, hw, st, _t = mc
    aborted = []
    hw.supports_z_pulse_train = True
    hw.z_train_abort = lambda: aborted.append(1)
    st.estop = True
    m._check_estop()
    m._check_estop()
    assert aborted == [1]


def test_drive_cut_can_be_turned_off(mc, monkeypatch):
    m, hw, st, _t = mc
    monkeypatch.setattr(cfg, "ESTOP_DISABLES_DRIVES", False)
    st.estop = True
    m._check_estop()
    assert hw.z_enabled and hw.x_enabled


def test_motion_loop_cuts_drives_within_a_cycle(hw_state):
    import time
    hw, st = hw_state
    m = MotionController(hw)
    m.start()
    try:
        st.estop = True
        deadline = time.time() + 1.0
        while hw.z_enabled and time.time() < deadline:
            time.sleep(0.001)
        assert not hw.z_enabled and not hw.x_enabled
    finally:
        m.stop()
        st.estop = False


def test_main_screen_follows_the_physical_switch(hw_state):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt5.QtWidgets import QApplication
    from modes.standard_mode import StandardMode
    from ui.screens.main_screen import MainScreen
    _app = QApplication.instance() or QApplication([])
    hw, st = hw_state
    s = MainScreen(StandardMode(hw))
    s._timer.stop()
    st.estop = True                        # set by the motion loop, not the button
    s._refresh()
    assert "RESET" in s._btn_estop.text()
    s._btn_estop.click()
    assert not st.estop and "RESET" not in s._btn_estop.text()


# ── Pi HAL inputs ────────────────────────────────────────────────────────────

@pytest.fixture
def fakes(monkeypatch):
    f = fake_gpio.install(monkeypatch)
    monkeypatch.setattr(cfg, "DEBUG_HAL", False)
    monkeypatch.setattr(cfg, "GPIO_ESTOP", 18)
    monkeypatch.delenv("LATHE_DEBUG_HAL", raising=False)
    yield f
    for hal in ("hal.rpi5_interface", "hal.rpi_interface"):
        sys.modules.pop(hal, None)


def test_pi5_estop_input_is_normally_closed(fakes, monkeypatch):
    mod = importlib.import_module("hal.rpi5_interface")
    monkeypatch.setattr(mod.Rpi5Interface, "_ENABLE_SETTLE_S", 0.0)
    hw = mod.Rpi5Interface()
    hw.initialise()
    try:
        assert hw._estop_btn.pull_up is True
        hw._estop_btn.is_pressed = True        # contact closed to GND = run
        assert hw.read_estop_input() is False
        hw._estop_btn.is_pressed = False       # pressed / wire broken
        assert hw.read_estop_input() is True
    finally:
        hw.shutdown()
    assert hw._estop_btn.closed


def test_pi4_estop_input_is_normally_closed(fakes):
    mod = importlib.import_module("hal.rpi_interface")
    hw = mod.RpiInterface()
    hw.initialise()
    try:
        fakes.pi.levels[18] = 0
        assert hw.read_estop_input() is False
        fakes.pi.levels[18] = 1
        assert hw.read_estop_input() is True
    finally:
        hw.shutdown()


def test_unwired_estop_input_never_trips(hw_state):
    from hal.hardware_interface import HardwareInterface
    hw, _st = hw_state
    assert HardwareInterface.read_estop_input(hw) is False
