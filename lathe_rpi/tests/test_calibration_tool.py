"""Tests for the guided calibration tool's parsing and analysis."""

import importlib.util
import os

import pytest

_PATH = os.path.join(os.path.dirname(__file__), "..", "test", "calibration_tool.py")
_spec = importlib.util.spec_from_file_location("calibration_tool", _PATH)
ct = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ct)


class TestParseLength:
    def test_default_unit_and_suffixes(self):
        assert ct.parse_length_mm("0.193", "in") == pytest.approx(0.193 * 25.4)
        assert ct.parse_length_mm("4.9mm", "in") == pytest.approx(4.9)
        assert ct.parse_length_mm("0.2 in", "mm") == pytest.approx(5.08)
        assert ct.parse_length_mm("2.5", "mm") == pytest.approx(2.5)


class TestSummarize:
    def _records(self):
        cfgvals = {"X_PITCH": 2.0, "X_MTR_CNT_PER_REV": 800, "X_HANDWHEEL": 2.54}
        recs = [{"kind": "config", "values": cfgvals}]
        # Machine really moves 2x what the DRO says; encoder gives 125 counts/rev.
        for d, sign in (("+", 1), ("-", -1)):
            recs.append({"kind": "handwheel", "axis": "x", "direction": d,
                         "revs_actual": 1.0, "d_enc": 125 * sign,
                         "d_steps": 1016 * sign, "expected_steps": 1016.0 * sign,
                         "dro_mm": 2.54 * sign, "actual_mm": 5.08 * sign})
            recs.append({"kind": "motor", "axis": "x", "direction": d,
                         "steps": 4000, "actual_mm": 5.0,
                         "steps_per_mm": 800.0})
        recs.append({"kind": "backlash", "axis": "x", "first": "+", "steps": 1000,
                     "residual_mm": 0.05})
        return recs

    def test_suggests_measured_steps_per_mm_and_encoder_counts(self):
        text = "\n".join(ct.summarize(self._records()))
        assert "X_STEPS_PER_MM_CAL = 800.000" in text
        assert "X_ENC_CNT_PER_REV = 125" in text
        assert "DRO/real = 0.500" in text
        assert "Backlash" in text

    def test_no_false_step_loss_warning_when_steps_match_encoder(self):
        text = "\n".join(ct.summarize(self._records()))
        assert "dropping/adding steps" not in text

    def test_axis_without_data_is_skipped(self):
        text = "\n".join(ct.summarize(self._records()))
        assert "Z AXIS" not in text
