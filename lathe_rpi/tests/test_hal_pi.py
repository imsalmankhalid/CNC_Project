"""Real Pi HALs (gpiozero/lgpio for Pi 5, pigpio for Pi 3/4) driven through fake GPIO modules."""

import importlib
import sys

import pytest

import config as cfg
from tests import fake_gpio


@pytest.fixture
def fakes(monkeypatch):
    f = fake_gpio.install(monkeypatch)
    monkeypatch.setattr(cfg, "DEBUG_HAL", False)
    monkeypatch.delenv("LATHE_DEBUG_HAL", raising=False)
    yield f
    for hal in ("hal.rpi5_interface", "hal.rpi_interface"):
        sys.modules.pop(hal, None)


@pytest.fixture
def pi5(fakes, monkeypatch):
    mod = importlib.import_module("hal.rpi5_interface")
    monkeypatch.setattr(mod.Rpi5Interface, "_ENABLE_SETTLE_S", 0.0)
    hw = mod.Rpi5Interface()
    hw.initialise()
    yield hw
    hw.shutdown()


@pytest.fixture
def pi4(fakes):
    mod = importlib.import_module("hal.rpi_interface")
    hw = mod.RpiInterface()
    hw.initialise()
    yield hw, fakes.pi
    hw.shutdown()


# ── Pi 5 (gpiozero + lgpio) ──────────────────────────────────────────────────

def test_pi5_uses_configured_pins_and_enables_drives(pi5):
    assert (pi5._z_dec.a, pi5._z_dec.b) == (cfg.GPIO_Z_ENC_A, cfg.GPIO_Z_ENC_B)
    assert (pi5._x_dec.a, pi5._x_dec.b) == (cfg.GPIO_X_ENC_A, cfg.GPIO_X_ENC_B)
    assert pi5._z_step_pin.pin == cfg.GPIO_Z_STEP and pi5._x_step_pin.pin == cfg.GPIO_X_STEP
    assert pi5._z_enable_pin.value and pi5._x_enable_pin.value
    assert pi5._halfnut_btn.pull_up == bool(cfg.HALFNUT_ACTIVE_LOW)
    assert pi5._spindle_pin.pull_up is False


def test_pi5_steps_and_direction(pi5):
    pi5.z_step(5)
    assert pi5._z_step_pin.rises == 5 and pi5._z_dir_pin.value is True
    pi5.z_step(-3)
    assert pi5._z_step_pin.rises == 8 and pi5._z_dir_pin.value is False
    pi5.x_step(2)
    assert pi5._x_step_pin.rises == 2
    pi5.z_step(0)
    assert pi5._z_step_pin.rises == 8


def test_pi5_encoders(pi5):
    pi5._z_dec.steps, pi5._x_dec.steps = 120, -7
    assert (pi5.get_z_encoder(), pi5.get_x_encoder()) == (120, -7)
    pi5.set_z_encoder(0)
    pi5.set_x_encoder(5)
    assert (pi5._z_dec.steps, pi5._x_dec.steps) == (0, 5)


def test_pi5_pot_scaling_and_glitch_hold(pi5, monkeypatch):
    monkeypatch.setattr(cfg, "POT_REF_VOLTAGE", 3.3)
    pi5._ads_chan.voltage = 1.65
    assert pi5.read_potentiometer() == 512
    pi5._ads_chan.voltage = 9.9
    assert pi5.read_potentiometer() == 1023
    pi5._ads_chan.fail = True
    assert pi5.read_potentiometer() == 1023, "an I2C glitch keeps the last reading"


@pytest.mark.parametrize("nc, closed, hit", [(True, True, False), (True, False, True),
                                              (False, True, True), (False, False, False)])
def test_pi5_limit_switch_types(pi5, monkeypatch, nc, closed, hit):
    monkeypatch.setattr(cfg, "LIMIT_NORMALLY_CLOSED", nc)
    pi5._limits[("Z", "+")].is_pressed = closed
    assert pi5.read_limit_switch("Z", "+") is hit
    assert pi5.read_limit_switch("Q", "+") is False


@pytest.mark.parametrize("invert, pressed, engaged", [(False, True, True), (False, False, False),
                                                       (True, True, False), (True, False, True)])
def test_pi5_halfnut_invert(pi5, monkeypatch, invert, pressed, engaged):
    monkeypatch.setattr(cfg, "HALFNUT_INVERT", invert)
    pi5._halfnut_btn.is_pressed = pressed
    assert pi5.read_halfnut() is engaged


def test_pi5_buttons_spindle_and_enable(pi5):
    pi5._btns[2].is_pressed = True
    assert pi5.read_button(2) and not pi5.read_button(1) and not pi5.read_button(9)
    hits = []
    pi5.register_spindle_callback(lambda: hits.append(1))
    pi5._spindle_pin.when_pressed()
    assert hits == [1]
    pi5.enable_z_motor(False)
    pi5.enable_x_motor(False)
    assert not pi5._z_enable_pin.value and not pi5._x_enable_pin.value
    pi5.enable_z_motor(True)
    assert pi5._z_enable_pin.value


def test_pi5_pulse_train_uses_lgpio(pi5, fakes):
    assert pi5.z_train_queue(100, 125, forward=False)
    assert fakes.lgpio.pulses[-1] == (cfg.GPIO_Z_STEP, min(int(cfg.STEP_PULSE_US), 62),
                                      125 - min(int(cfg.STEP_PULSE_US), 62), 100)
    assert pi5._z_dir_pin.value is False
    assert pi5.z_train_room() == 4 and not pi5.z_train_busy()
    fakes.lgpio.room = 0
    assert not pi5.z_train_queue(10, 125)
    pi5.z_train_abort()
    assert fakes.lgpio.pulses[-1][3] == 0


def test_pi5_shutdown_disables_and_releases_pins(fakes, monkeypatch):
    mod = importlib.import_module("hal.rpi5_interface")
    monkeypatch.setattr(mod.Rpi5Interface, "_ENABLE_SETTLE_S", 0.0)
    hw = mod.Rpi5Interface()
    hw.initialise()
    hw.shutdown()
    assert not hw._z_enable_pin.value and hw._z_enable_pin.closed and hw._z_dec.closed
    assert all(b.closed for b in hw._limits.values())


def test_pi5_without_gpiozero_refuses(fakes, monkeypatch):
    mod = importlib.import_module("hal.rpi5_interface")
    monkeypatch.setattr(mod, "_GPIOZERO_AVAILABLE", False)
    with pytest.raises(RuntimeError, match="gpiozero"):
        mod.Rpi5Interface()


def test_pi5_debug_logging_does_not_change_values(fakes, monkeypatch, caplog):
    monkeypatch.setenv("LATHE_DEBUG_HAL", "1")
    mod = importlib.import_module("hal.rpi5_interface")
    monkeypatch.setattr(mod.Rpi5Interface, "_ENABLE_SETTLE_S", 0.0)
    hw = mod.Rpi5Interface()
    hw.initialise()
    caplog.set_level("DEBUG", logger="hal.rpi5")
    hw._z_dec.steps = 3
    assert hw.get_z_encoder() == 3 and hw.get_x_encoder() == 0
    assert any("Z encoder = 3" in r.getMessage() for r in caplog.records)
    hw.shutdown()


# ── Pi 3/4 (pigpio) ──────────────────────────────────────────────────────────

def test_pi4_sets_modes_and_enables_drives(pi4):
    hw, pi = pi4
    assert pi.levels[cfg.GPIO_Z_ENABLE] == 1 and pi.levels[cfg.GPIO_X_ENABLE] == 1
    assert pi.modes[cfg.GPIO_Z_STEP] == 1 and pi.modes[cfg.GPIO_SPINDLE] == 0


def test_pi4_quadrature_decoder_counts_both_ways(pi4):
    hw, pi = pi4
    dec = hw._z_dec
    a, b = cfg.GPIO_Z_ENC_A, cfg.GPIO_Z_ENC_B
    pi.levels[a] = pi.levels[b] = 0
    dec._last_a = dec._last_b = 0
    for pin, level in ((a, 1), (b, 1), (a, 0), (b, 0)):     # one full cycle forward
        pi.levels[pin] = level
        dec._edge(pin, level, 0)
    forward = hw.get_z_encoder()
    for pin, level in ((b, 1), (a, 1), (b, 0), (a, 0)):     # and back
        pi.levels[pin] = level
        dec._edge(pin, level, 0)
    assert abs(forward) == 4 and hw.get_z_encoder() == 0
    hw.set_z_encoder(10)
    assert hw.get_z_encoder() == 10


def test_pi4_steps_build_waveforms(pi4):
    hw, pi = pi4
    hw.z_step(3)
    assert pi.levels[cfg.GPIO_Z_DIR] == 1 and len(pi.waves[-1]) == 6
    hw.x_step(-2)
    assert pi.levels[cfg.GPIO_X_DIR] == 0 and len(pi.waves[-1]) == 4


@pytest.mark.parametrize("nc, level, hit", [(True, 0, False), (True, 1, True), (False, 0, True), (False, 1, False)])
def test_pi4_limit_switch_types(pi4, monkeypatch, nc, level, hit):
    hw, pi = pi4
    monkeypatch.setattr(cfg, "LIMIT_NORMALLY_CLOSED", nc)
    pi.levels[cfg.GPIO_LIM_X_PLUS] = level
    assert hw.read_limit_switch("X", "+") is hit


def test_pi4_inputs_pot_and_spindle(pi4, monkeypatch):
    hw, pi = pi4
    pi.levels[cfg.GPIO_BTN_1] = 0
    assert hw.read_button(1) and not hw.read_button(2)
    monkeypatch.setattr(cfg, "HALFNUT_ACTIVE_LOW", True)
    monkeypatch.setattr(cfg, "HALFNUT_INVERT", False)
    pi.levels[cfg.GPIO_HALFNUT] = 0
    assert hw.read_halfnut()
    hw._ads_chan.voltage = 3.3 / 4
    assert hw.read_potentiometer() == 256
    hits = []
    hw.register_spindle_callback(lambda: hits.append(1))
    pin, _edge, fn = pi.callbacks[-1]
    fn(pin, 1, 0)
    assert pin == cfg.GPIO_SPINDLE and hits == [1]
    hw.enable_z_motor(False)
    assert pi.levels[cfg.GPIO_Z_ENABLE] == 0


def test_pi4_requires_pigpiod(fakes):
    mod = importlib.import_module("hal.rpi_interface")
    fakes.pi.connected = False
    with pytest.raises(RuntimeError, match="pigpiod"):
        mod.RpiInterface().initialise()
