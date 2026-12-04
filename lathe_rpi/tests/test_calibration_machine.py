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


# The MACHINE-page screen tests (knob/C391 measurement buttons) need the
# auto-calibration UI, which is not ported to this branch yet.  The tests above
# cover the saved pot range and its use by the feed calculator.
