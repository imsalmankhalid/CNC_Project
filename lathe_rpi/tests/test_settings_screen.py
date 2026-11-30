"""Settings screen, saved preferences and the mode-select tiles."""

import os
import sys

if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt5.QtWidgets import QApplication

import config as cfg
from core import settings_store
from hal.mock_interface import MockInterface
from modes.threading_mode import THREAD_TABLE, ThreadingMode, ThreadSetup

app = QApplication.instance() or QApplication([])


@pytest.fixture
def prefs(monkeypatch):
    for key in settings_store.PREFS:
        monkeypatch.setattr(cfg, key, getattr(cfg, key))


def test_prefs_round_trip_and_clamp(prefs):
    settings_store.save_pref("THRD_AUTO_SPRING", 9)
    settings_store.save_pref("LIMIT_SOUND", False)
    assert cfg.THRD_AUTO_SPRING == 4 and cfg.LIMIT_SOUND is False
    cfg.THRD_AUTO_SPRING, cfg.LIMIT_SOUND = 2, True
    settings_store.apply_prefs()
    assert cfg.THRD_AUTO_SPRING == 4 and cfg.LIMIT_SOUND is False
    assert ThreadSetup().auto_spring == 4, "new thread jobs use the saved spring passes"


def test_bad_saved_values_are_ignored(prefs):
    settings_store._write({"prefs": {"THRD_C391": "abc", "NOT_A_PREF": 1, "DEFAULT_UNIT_MM": True}})
    assert settings_store.load_prefs() == {"DEFAULT_UNIT_MM": True}


def test_settings_screen_edits_and_shows_machine(prefs):
    from ui.screens.settings_screen import SettingsScreen
    scr = SettingsScreen(MockInterface())
    scr.refresh()
    spring = cfg.THRD_AUTO_SPRING
    scr._nudge("THRD_AUTO_SPRING", 1)
    assert cfg.THRD_AUTO_SPRING == min(spring + 1, 4)
    assert scr._rows["THRD_AUTO_SPRING"].text() == str(cfg.THRD_AUTO_SPRING)
    scr._rows["LIMIT_SOUND"].click()
    assert settings_store.load_prefs()["LIMIT_SOUND"] == cfg.LIMIT_SOUND
    assert scr._info["Hardware"].text() == "MockInterface"
    assert scr._info["Z steps / mm"].text() == f"{cfg.Z_STEPS_PER_MM:.2f}"


def test_mode_select_opens_settings(hw, monkeypatch):
    monkeypatch.setattr(cfg, "FULLSCREEN", False)
    from ui.app import MainWindow
    w = MainWindow(hw=hw)
    w.show_mode_select()
    w._mode_sel_screen.mode_selected.emit(w._mode_sel_screen.SETTINGS_ID)
    assert w._stack.currentWidget() is w._settings_screen
    w._settings_screen.exit_requested.emit()
    assert w._stack.currentWidget() is w._mode_sel_screen
    w.close()


def test_wire_check_matches_the_three_wire_formula():
    m = ThreadingMode(MockInterface())
    m.setup.size_idx = [t[0] for t in THREAD_TABLE].index("M10x1.5")
    wire, over = m.wire_check()
    assert wire == pytest.approx(0.866, abs=1e-3)
    assert over == pytest.approx(8.928 + 3 * 0.86603 - 0.86603 * 1.5, abs=1e-3)
