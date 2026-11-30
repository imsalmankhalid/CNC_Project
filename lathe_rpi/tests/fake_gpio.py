"""Fake gpiozero / lgpio / pigpio / Adafruit ADC modules so the real Pi HALs run on a PC.

``install(monkeypatch)`` puts the fakes in ``sys.modules`` and returns them; the HAL
module must be (re)imported afterwards.
"""

from __future__ import annotations

import sys
import types


class FakeOutput:
    def __init__(self, pin, initial_value=False):
        self.pin, self.value, self.rises, self.closed = pin, bool(initial_value), 0, False

    def on(self):
        if not self.value:
            self.rises += 1
        self.value = True

    def off(self):
        self.value = False

    def close(self):
        self.closed = True


class FakeButton:
    def __init__(self, pin, pull_up=True):
        self.pin, self.pull_up, self.is_pressed, self.when_pressed, self.closed = pin, pull_up, False, None, False

    def close(self):
        self.closed = True


class FakeEncoder:
    def __init__(self, a, b, max_steps=0):
        self.a, self.b, self.steps, self.closed = a, b, 0, False

    def close(self):
        self.closed = True


class FakeVoltage:
    def __init__(self, ads, pin):
        self.voltage, self.fail = 1.65, False

    def __getattribute__(self, name):
        if name == "voltage" and object.__getattribute__(self, "fail"):
            raise OSError("I2C glitch")
        return object.__getattribute__(self, name)


class FakePi:
    """pigpio.pi with levels per pin, recorded writes, callbacks and waveforms."""

    def __init__(self):
        self.connected = True
        self.levels: dict[int, int] = {}
        self.writes: list[tuple[int, int]] = []
        self.modes: dict[int, int] = {}
        self.pulls: dict[int, int] = {}
        self.callbacks: list[tuple[int, int, object]] = []
        self.waves: list[list] = []
        self._pending: list = []
        self.stopped = False

    def set_mode(self, pin, mode):
        self.modes[pin] = mode

    def set_pull_up_down(self, pin, pud):
        self.pulls[pin] = pud

    def read(self, pin):
        return self.levels.get(pin, 1)

    def write(self, pin, level):
        self.levels[pin] = level
        self.writes.append((pin, level))

    def callback(self, pin, edge, fn):
        self.callbacks.append((pin, edge, fn))
        return object()

    def wave_clear(self):
        self._pending = []

    def wave_add_generic(self, pulses):
        self._pending = list(pulses)

    def wave_create(self):
        self.waves.append(self._pending)
        return len(self.waves) - 1

    def wave_send_once(self, wid):
        pass

    def wave_tx_busy(self):
        return 0

    def wave_delete(self, wid):
        pass

    def stop(self):
        self.stopped = True


def install(monkeypatch):
    fakes = types.SimpleNamespace()

    gz = types.ModuleType("gpiozero")
    gz.RotaryEncoder, gz.Button, gz.OutputDevice = FakeEncoder, FakeButton, FakeOutput
    gz.Device = type("Device", (), {"pin_factory": None})
    pins = types.ModuleType("gpiozero.pins")
    lgf = types.ModuleType("gpiozero.pins.lgpio")

    class LGPIOFactory:
        def __init__(self, chip=0):
            self.chip, self._handle = chip, 7
    lgf.LGPIOFactory = LGPIOFactory

    lg = types.ModuleType("lgpio")
    lg.TX_PWM = 1
    lg.room, lg.busy, lg.pulses = 4, 0, []
    lg.tx_room = lambda h, pin, kind: lg.room
    lg.tx_busy = lambda h, pin, kind: lg.busy
    lg.tx_pulse = lambda h, pin, on, off, offset, count: lg.pulses.append((pin, on, off, count)) or 0

    board = types.ModuleType("board")
    board.SCL, board.SDA = "SCL", "SDA"
    busio = types.ModuleType("busio")
    busio.I2C = lambda scl, sda: ("i2c", scl, sda)
    ada = types.ModuleType("adafruit_ads1x15")
    ain = types.ModuleType("adafruit_ads1x15.analog_in")
    ain.AnalogIn = FakeVoltage
    base = types.ModuleType("adafruit_ads1x15.ads1x15")
    base.Pin = types.SimpleNamespace(A0=0, A1=1, A2=2, A3=3)
    a1015 = types.ModuleType("adafruit_ads1x15.ads1015")
    a1015.ADS1015 = lambda i2c: ("ads1015", i2c)
    a1115 = types.ModuleType("adafruit_ads1x15.ads1115")
    a1115.ADS1115 = lambda i2c: ("ads1115", i2c)

    pg = types.ModuleType("pigpio")
    pg.INPUT, pg.OUTPUT, pg.PUD_UP, pg.PUD_DOWN = 0, 1, 2, 1
    pg.EITHER_EDGE, pg.RISING_EDGE = 2, 0
    pg.pulse = lambda on, off, us: (on, off, us)
    fakes.pi = FakePi()
    pg.pi = lambda: fakes.pi

    for name, mod in {"gpiozero": gz, "gpiozero.pins": pins, "gpiozero.pins.lgpio": lgf, "lgpio": lg,
                      "board": board, "busio": busio, "adafruit_ads1x15": ada,
                      "adafruit_ads1x15.analog_in": ain, "adafruit_ads1x15.ads1x15": base,
                      "adafruit_ads1x15.ads1015": a1015, "adafruit_ads1x15.ads1115": a1115,
                      "pigpio": pg}.items():
        monkeypatch.setitem(sys.modules, name, mod)
    for hal in ("hal.rpi5_interface", "hal.rpi_interface"):
        monkeypatch.delitem(sys.modules, hal, raising=False)
    fakes.lgpio, fakes.gpiozero = lg, gz
    return fakes
