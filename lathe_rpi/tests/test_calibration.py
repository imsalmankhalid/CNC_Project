"""Tests for the servo calibration model, config persistence and screen."""

import json

import pytest

import config as cfg
from core import calibration as cal


@pytest.fixture(autouse=True)
def isolated_calibration(tmp_path, monkeypatch):
    """Redirect calibration.json to tmp and restore live values afterwards."""
    original = cfg.get_calibration()
    monkeypatch.setattr(cfg, "CALIBRATION_FILE", tmp_path / "calibration.json")
    yield
    cfg.apply_calibration(original, persist=False)


def test_defaults_match_spreadsheet():
    axes = cal.current()
    assert axes["Z"].steps_per_inch == pytest.approx(14287.5)
    assert axes["X"].steps_per_inch == pytest.approx(5715.0)


def test_untouched_model_is_clean():
    m = cal.CalibrationModel()
    assert not m.dirty
    assert m.validate().ok


def test_measured_travel_compounds_on_live_factor():
    m = cal.CalibrationModel()
    m.set_measured("Z", 1.004)             # slide travelled 4 thou too far
    assert m.pending("Z").factor == pytest.approx(1 / 1.004)
    m.apply()
    assert cfg.Z_CAL_FACTOR == pytest.approx(1 / 1.004)
    # a second correction multiplies onto the first
    m.set_measured("Z", 1.002)
    assert m.pending("Z").factor == pytest.approx(1 / 1.004 / 1.002)


def test_apply_updates_derived_constants_and_persists(tmp_path):
    m = cal.CalibrationModel()
    m.set_geometry("X", "lead_mm", 5.0)
    m.apply()
    assert cfg.X_PITCH == pytest.approx(5.0)
    assert cfg.X_STEPS_PER_MM == pytest.approx(900 / 5.0)
    saved = json.loads((tmp_path / "calibration.json").read_text())
    assert saved["X"]["lead_mm"] == 5.0


def test_geometry_change_resets_factor_and_blocks_measurement():
    m = cal.CalibrationModel()
    m.set_measured("Z", 1.004)
    m.apply()
    m.set_geometry("Z", "counts_rev", 800)
    assert not m.measurement_allowed("Z")
    assert m.pending("Z").factor == 1.0
    assert any("resets" in n for n in m.notes())
    m.set_geometry("Z", "counts_rev", 900)    # back to live geometry
    assert m.pending("Z").factor == pytest.approx(1 / 1.004)


def test_measured_is_clamped_to_ten_percent():
    m = cal.CalibrationModel()
    m.set_measured("X", 5.0)
    assert m.pending("X").factor >= cfg.CAL_FACTOR_MIN - 1e-9
    assert m.validate().ok


def test_validation_rejects_bad_geometry():
    m = cal.CalibrationModel()
    m.set_geometry("Z", "mtr_teeth", 10)
    m.set_geometry("Z", "scr_teeth", 200)     # ratio 20
    assert not m.validate().ok
    with pytest.raises(ValueError):
        m.apply()
    assert cfg.Z_MTR_PULLEY == 24             # nothing was applied


def test_large_correction_warns():
    m = cal.CalibrationModel()
    m.set_measured("Z", 1.05)
    v = m.validate()
    assert v.ok and any("large" in w for w in v.warnings)


def test_step_rate_warning_for_fast_z():
    v = cal.validate(cal.current())
    assert any("IPM" in w for w in v.warnings)   # 562.5 steps/mm at 50 IPM > 10 kHz


def test_invalid_file_is_ignored(tmp_path):
    bad = {"Z": {"mtr_teeth": 24, "scr_teeth": 60, "lead_mm": 4, "counts_rev": 900, "factor": 3.0},
           "X": {"mtr_teeth": 24, "scr_teeth": 24, "lead_mm": 4, "counts_rev": 900, "factor": 1.0}}
    (tmp_path / "calibration.json").write_text(json.dumps(bad))
    before = cfg.get_calibration()
    cfg._load_calibration()
    assert cfg.get_calibration() == before


def test_valid_file_is_loaded(tmp_path):
    data = cfg.get_calibration()
    data["Z"]["factor"] = 0.99
    (tmp_path / "calibration.json").write_text(json.dumps(data))
    cfg._load_calibration()
    assert cfg.Z_CAL_FACTOR == 0.99
    assert cfg.Z_STEPS_PER_MM == pytest.approx(562.5 * 0.99)
