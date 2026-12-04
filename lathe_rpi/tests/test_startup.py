"""Start-up paths: hardware back-end selection, run_app, main.py, log tools, panel buttons."""

import json
import os
import runpy
import sys
import types

if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt5.QtWidgets import QApplication

import config as cfg
import ui.app as app_mod
from hal.mock_interface import MockInterface
from modes.standard_mode import StandardMode

app = QApplication.instance() or QApplication([])
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ── hardware back-end selection ──────────────────────────────────────────────

def _fake_hal(monkeypatch, name, cls_name, fail=False):
    mod = types.ModuleType(name)

    class HW:
        def __init__(self):
            if fail:
                raise RuntimeError("no GPIO")

        def initialise(self):
            self.ready = True
    setattr(mod, cls_name, HW)
    monkeypatch.setitem(sys.modules, name, mod)
    return HW


def test_desktop_refuses_to_run_without_the_lathe(monkeypatch):
    monkeypatch.setattr(app_mod.platform, "system", lambda: "Windows")
    with pytest.raises(app_mod.HardwareUnavailable, match="sim_run.py"):
        app_mod._create_hardware()


def test_pi5_backend_is_preferred(monkeypatch):
    monkeypatch.setattr(app_mod.platform, "system", lambda: "Linux")
    monkeypatch.setattr(app_mod.platform, "machine", lambda: "aarch64")
    monkeypatch.setattr(cfg, "FULLSCREEN", False)
    monkeypatch.setattr(sys, "argv", ["main.py"])
    hw5 = _fake_hal(monkeypatch, "hal.rpi5_interface", "Rpi5Interface")
    hw = app_mod._create_hardware()
    assert isinstance(hw, hw5) and hw.ready and cfg.FULLSCREEN is True


def test_pi_falls_back_to_pigpio_and_never_to_a_mock(monkeypatch):
    monkeypatch.setattr(app_mod.platform, "system", lambda: "Linux")
    monkeypatch.setattr(app_mod.platform, "machine", lambda: "armv7l")
    monkeypatch.setattr(cfg, "FULLSCREEN", False)
    monkeypatch.setattr(sys, "argv", ["main.py", "--windowed"])
    _fake_hal(monkeypatch, "hal.rpi5_interface", "Rpi5Interface", fail=True)
    hw4 = _fake_hal(monkeypatch, "hal.rpi_interface", "RpiInterface")
    assert isinstance(app_mod._create_hardware(), hw4)
    assert cfg.FULLSCREEN is False, "--windowed keeps the window"
    _fake_hal(monkeypatch, "hal.rpi_interface", "RpiInterface", fail=True)
    with pytest.raises(app_mod.HardwareUnavailable, match="Rpi5Interface: no GPIO"):
        app_mod._create_hardware()


def test_run_app_without_hardware_shows_why_and_exits(monkeypatch):
    shown = []
    monkeypatch.setattr(cfg, "SPLASH_ENABLED", False)
    monkeypatch.setattr(app_mod, "QApplication", lambda argv: types.SimpleNamespace(
        setApplicationName=lambda n: None))
    monkeypatch.setattr(app_mod.platform, "system", lambda: "Windows")
    monkeypatch.setattr(app_mod.QMessageBox, "critical", lambda *a: shown.append(a[2]))
    monkeypatch.setattr(app_mod, "MainWindow", lambda **kw: pytest.fail("must not start the HMI"))
    with pytest.raises(SystemExit) as exc:
        app_mod.run_app()
    assert exc.value.code == 2 and "not the lathe's" in shown[0]


def test_run_app_builds_the_window_and_exits_with_qt(monkeypatch):
    calls = []

    class FakeApp:
        def __init__(self, argv):
            calls.append("app")

        def setApplicationName(self, name):
            calls.append(name)

        def setOverrideCursor(self, cursor):
            calls.append("cursor")

        def exec_(self):
            return 3

    class FakeWindow:
        def __init__(self, hw=None):
            calls.append(type(hw).__name__)

        def show(self):
            calls.append("show")

    monkeypatch.setattr(app_mod, "QApplication", FakeApp)
    monkeypatch.setattr(app_mod, "MainWindow", FakeWindow)
    monkeypatch.setattr(app_mod, "_create_hardware", lambda: types.SimpleNamespace())
    monkeypatch.setattr(cfg, "FULLSCREEN", True)
    monkeypatch.setattr(cfg, "SPLASH_ENABLED", False)
    with pytest.raises(SystemExit) as exc:
        app_mod.run_app()
    assert exc.value.code == 3 and calls == ["app", "MbW Lathe", "cursor", "SimpleNamespace", "show"]


def test_run_app_shows_the_splash_until_the_window_is_ready(monkeypatch):
    import ui.splash as splash_mod
    events = []

    class FakeSplash:
        def __init__(self, qapp):
            events.append("splash")
            self.widget = types.SimpleNamespace(close=lambda: events.append("closed"))

        def finish(self, window):
            events.append("finish")

    class FakeWindow:
        def __init__(self, hw=None):
            events.append("window")

        def show(self):
            events.append("show")

    monkeypatch.setattr(splash_mod, "Splash", FakeSplash)
    monkeypatch.setattr(app_mod, "QApplication", lambda argv: types.SimpleNamespace(
        setApplicationName=lambda n: None, setOverrideCursor=lambda c: None, exec_=lambda: 0))
    monkeypatch.setattr(app_mod, "MainWindow", FakeWindow)
    monkeypatch.setattr(app_mod, "_create_hardware", lambda: object())
    monkeypatch.setattr(cfg, "SPLASH_ENABLED", True)
    with pytest.raises(SystemExit):
        app_mod.run_app()
    assert events == ["splash", "window", "finish", "show"]


def test_splash_picture_and_minimum_time(monkeypatch):
    import time
    from ui.splash import Splash, make_pixmap
    pix = make_pixmap(400, 240)
    assert (pix.width(), pix.height()) == (400, 240)
    img = pix.toImage()
    assert img.pixelColor(200, 5) != img.pixelColor(200, 120), "something is drawn"
    monkeypatch.setattr(cfg, "SPLASH_MIN_S", 0.2)
    monkeypatch.setattr(cfg, "FULLSCREEN", False)
    t0 = time.monotonic()
    s = Splash(app)
    assert s.widget.isVisible()
    s.finish(None)
    assert time.monotonic() - t0 >= 0.2


def test_main_py_windowed_flag(monkeypatch):
    started = []
    monkeypatch.setattr(app_mod, "run_app", lambda: started.append(1))
    monkeypatch.setattr(sys, "argv", ["main.py", "--windowed"])
    monkeypatch.setattr(cfg, "FULLSCREEN", True)
    runpy.run_path(os.path.join(ROOT, "main.py"), run_name="__main__")
    assert started == [1] and cfg.FULLSCREEN is False and sys.argv == ["main.py"]


# ── log tools ────────────────────────────────────────────────────────────────

def test_log_setup_cli_prints_traces_and_bundles(tmp_path, monkeypatch, capsys):
    log = tmp_path / "lathe.log"
    log.write_text("12:00:00 INFO    modes: thread.plan size=M10x1.5 nap=8\n"
                   "12:00:01 DEBUG   core.motion: Z step +1\n"
                   "12:00:02 INFO    modes: profile.plan passes=4\n")
    monkeypatch.setattr(sys, "argv", ["log_setup.py", str(log), "thread."])
    runpy.run_path(os.path.join(ROOT, "log_setup.py"), run_name="__main__")
    lines = capsys.readouterr().out.splitlines()
    assert [json.loads(x)["event"] for x in lines] == ["thread.plan"]

    monkeypatch.setattr(cfg, "LOG_FILE", str(log))
    monkeypatch.setattr(sys, "argv", ["log_setup.py", "--bundle"])
    with pytest.raises(SystemExit):
        runpy.run_path(os.path.join(ROOT, "log_setup.py"), run_name="__main__")
    assert capsys.readouterr().out.strip().endswith(".zip")


def test_setup_logging_writes_file_and_console(tmp_path, monkeypatch):
    import logging
    import log_setup
    root = logging.getLogger()
    saved = (root.level, list(root.handlers))
    monkeypatch.setattr(cfg, "LOG_FILE", str(tmp_path / "x" / "lathe.log"))
    monkeypatch.setattr(cfg, "LOG_TO_FILE", True)
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    import threading
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    try:
        path = log_setup.setup_logging(force=True)
        logging.getLogger("t").info("hello")
        for h in root.handlers:
            h.flush()
        text = open(path, encoding="utf-8").read()
        assert "session.start" in text and "machine.geometry" in text and "hello" in text
    finally:
        for h in list(root.handlers):
            root.removeHandler(h)
            h.close()
        root.setLevel(saved[0])
        for h in saved[1]:
            root.addHandler(h)


# ── physical panel buttons (standard mode) ───────────────────────────────────

def _hold(sm, hw, monkeypatch, btn, seconds):
    t = [100.0]
    monkeypatch.setattr("modes.standard_mode.time.monotonic", lambda: t[0])
    hw.press_button(btn, True)
    sm.tick()
    t[0] += seconds
    hw.press_button(btn, False)
    sm.tick()


def test_panel_buttons_short_long_and_mode(hw_state, monkeypatch):
    hw, st = hw_state
    sm = StandardMode(hw)
    sm.enter()
    st.mtr_pos_x = 777
    _hold(sm, hw, monkeypatch, 1, 0.2)
    assert st.active_mem_x == 1
    _hold(sm, hw, monkeypatch, 1, 2.0)
    assert st.mem_offset_x[1] == 777
    opened = []
    sm.register_mode_select_callback(lambda: opened.append(1))
    _hold(sm, hw, monkeypatch, 3, 2.5)
    assert opened == [1]
    _hold(sm, hw, monkeypatch, 2, 0.01)                 # shorter than the debounce: ignored
    sm.exit()
    hw.press_button(1, True)
    sm.tick()
    assert sm._btn_was_down[1] is False, "inactive mode ignores the buttons"
