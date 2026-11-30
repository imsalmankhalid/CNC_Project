"""Trace records for operator actions, safety events, crashes, and the support bundle."""

import logging
import os
import sys
import threading
import zipfile

if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtWidgets import QApplication

import config as cfg
import log_setup
from core.motion_controller import MotionController

app = QApplication.instance() or QApplication([])


def test_session_info_has_date_and_version():
    info = log_setup.session_info()
    assert len(info["date"]) == 10 and info["version"] and info["python"]


def test_thread_crash_is_logged_with_traceback(caplog, monkeypatch):
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    log_setup._install_crash_logging()
    caplog.set_level(logging.ERROR)

    def boom():
        raise ValueError("bad value")
    t = threading.Thread(target=boom, name="Worker")
    t.start()
    t.join()
    (rec,) = [r for r in caplog.records if "system.error" in r.getMessage()]
    assert "thread=Worker" in rec.getMessage() and rec.exc_info


def test_limit_edges_are_logged_once(hw_state, trace):
    hw, state = hw_state
    mc = MotionController(hw)
    hw.trigger_limit("Z", "+", True)
    mc._check_limits()
    mc._check_limits()
    hw.trigger_limit("Z", "+", False)
    mc._check_limits()
    edges = trace("safety.limit")
    assert [e["z_plus"] for e in edges] == ["True", "False"]


def test_wizard_confirm_logs_operator_input(hw_state, trace, monkeypatch):
    from modes.profile_mode import ProfileMode
    from ui.screens.profile_screen import ProfileScreen
    hw, state = hw_state
    pm = ProfileMode(hw)
    pm.enter()
    scr = ProfileScreen(pm)
    state.mtr_pos_x = 1500
    scr._btn_ok.click()
    (rec,) = trace("mode.confirm")
    assert rec["mode"] == "Profile" and rec["step"] == "0" and rec["to"] == "4"
    assert rec["stock_rad_cnt"] == "1500" and rec["fault"] == "-"


def test_support_bundle_contains_log_and_config(tmp_path, monkeypatch):
    log = tmp_path / "lathe.log"
    log.write_text("12:00:00 INFO    modes: thread.plan size=M10x1.5\n")
    monkeypatch.setattr(cfg, "LOG_FILE", str(log))
    path = log_setup.make_bundle(str(tmp_path))
    names = zipfile.ZipFile(path).namelist()
    assert "version.txt" in names and "config.py" in names
    assert any(n.endswith("lathe.log") for n in names)
