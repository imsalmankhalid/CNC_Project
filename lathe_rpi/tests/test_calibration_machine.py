"""Calibration MACHINE page: feed knob range and C391 gauge offset, saved for the next start."""

import json
import os
import sys

if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt5.QtWidgets import QApplication

import config as cfg
from core import autocal, settings_store
from core.feed_calculator import FeedCalculator
from ui.screens.autocal_screen import AutoCalScreen

app = QApplication.instance() or QApplication([])


@pytest.fixture
def c391(monkeypatch):
    monkeypatch.setattr(cfg, "THRD_C391", cfg.THRD_C391)


def test_pot_range_is_validated_saved_and_reloaded():
    with pytest.raises(ValueError):
        autocal.save_pot_range(400, 500)            # too small a span
    autocal.save_pot_range(60, 950)
    assert (cfg.POT_ADC_MIN, cfg.POT_ADC_MAX) == (60, 950)
    assert json.load(open(cfg.AUTOCAL_FILE))["pot"] == {"lo": 60, "hi": 950}
    cfg.POT_ADC_MIN, cfg.POT_ADC_MAX = 18, 1007
    assert "pot" in autocal.load_and_apply()
    assert (cfg.POT_ADC_MIN, cfg.POT_ADC_MAX) == (60, 950)


def test_feed_uses_the_calibrated_knob_range(hw_state, monkeypatch):
    hw, state = hw_state
    monkeypatch.setattr(cfg, "POT_ADC_MIN", 100)
    monkeypatch.setattr(cfg, "POT_ADC_MAX", 900)
    fc = FeedCalculator(hw)
    fc._calc(100)
    assert state.feed_rate_mm == pytest.approx(cfg.FEED_RATE_MIN_MM)
    fc._calc(900)
    assert state.feed_rate_mm == pytest.approx(cfg.FEED_RATE_MAX_MM)


def test_machine_page_measures_knob_and_c391(hw_state, c391):
    hw, state = hw_state
    scr = AutoCalScreen(hw)
    scr.enter()
    scr._show_page(4)
    scr._tick()                                      # live refresh on this page must not raise
    hw.set_pot_value(40)
    scr._btn_pot_lo.click()
    hw.set_pot_value(990)
    scr._btn_pot_hi.click()
    scr._btn_pot_save.click()
    assert (cfg.POT_ADC_MIN, cfg.POT_ADC_MAX) == (40, 990)

    state.mtr_pos_x = 10_000
    scr._btn_c391_g.click()
    state.mtr_pos_x = 10_000 - round(14.2 * cfg.X_STEPS_PER_MM)
    scr._btn_c391_t.click()
    scr._btn_c391_save.click()
    assert cfg.THRD_C391 == pytest.approx(14.2, abs=0.01)
    assert settings_store.load_prefs()["THRD_C391"] == pytest.approx(14.2, abs=0.01)
    scr.leave()


def test_c391_out_of_range_is_refused(hw_state, c391):
    hw, state = hw_state
    scr = AutoCalScreen(hw)
    scr.enter()
    state.mtr_pos_x = 1000
    scr._btn_c391_g.click()
    scr._btn_c391_t.click()                          # same position: 0 mm
    before = cfg.THRD_C391
    scr._btn_c391_save.click()
    assert cfg.THRD_C391 == before and "THRD_C391" not in settings_store.load_prefs()
    scr.leave()
