"""Robustness of the saved-file code (corrupt files, disk errors) and the HAL contract."""

import json
import os

import pytest

import config as cfg
from core import autocal, settings_store
from hal.hardware_interface import HardwareInterface
from hal.mock_interface import MockInterface


def test_corrupt_settings_file_means_defaults(caplog):
    with open(cfg.USER_SETTINGS_FILE, "w") as fh:
        fh.write("{not json")
    assert settings_store.load_jog_ratio("z") == cfg.JOG_Z_RATIO_DEFAULT
    assert any("Could not read user settings" in r.getMessage() for r in caplog.records)


def test_bad_jog_ratio_value_falls_back_to_default():
    with open(cfg.USER_SETTINGS_FILE, "w") as fh:
        json.dump({"jog_ratio_x": "fast", "jog_ratio": 3}, fh)
    assert settings_store.load_jog_ratio("x") == cfg.JOG_X_RATIO_DEFAULT


def test_unwritable_settings_file_does_not_crash(monkeypatch, tmp_path, caplog):
    monkeypatch.setattr(cfg, "USER_SETTINGS_FILE", str(tmp_path / "missing_dir" / "s.json"))
    settings_store.save_jog_ratio("x", 2.0)          # must only warn
    assert any("Could not save user settings" in r.getMessage() for r in caplog.records)


def test_corrupt_or_bad_calibration_file_is_ignored(caplog):
    with open(cfg.AUTOCAL_FILE, "w") as fh:
        fh.write("[]garbage")
    assert autocal.load_and_apply() == []
    with open(cfg.AUTOCAL_FILE, "w") as fh:
        json.dump({"axes": {"z": {"steps_per_mm": "x"}, "x": {"steps_per_mm": 1e9, "enc_per_rev": 125,
                                                               "handwheel_mm": 2.54}, "q": {}},
                   "pot": {"lo": 900, "hi": 100}, "backlash_mm": {"z": "big"}}, fh)
    before = (cfg.Z_STEPS_PER_MM, cfg.X_STEPS_PER_MM, cfg.POT_ADC_MIN)
    assert autocal.load_and_apply() == []
    assert (cfg.Z_STEPS_PER_MM, cfg.X_STEPS_PER_MM, cfg.POT_ADC_MIN) == before
    assert autocal.saved_backlash_mm("z") is None
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "malformed" in text and "ignoring saved x" in text


def test_calibration_disk_error_only_warns(monkeypatch, tmp_path, caplog):
    monkeypatch.setattr(cfg, "AUTOCAL_FILE", str(tmp_path / "missing_dir" / "autocal.json"))
    autocal.apply_params("x", autocal.current_params("x"))
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "Could not save calibration" in text and "Could not append calibration history" in text


def test_pulse_train_is_optional_in_the_hal_contract():
    hw = MockInterface()
    assert HardwareInterface.supports_z_pulse_train is False
    for call in (lambda: HardwareInterface.z_train_queue(hw, 1, 100),
                 lambda: HardwareInterface.z_train_room(hw),
                 lambda: HardwareInterface.z_train_busy(hw),
                 lambda: HardwareInterface.z_train_abort(hw)):
        with pytest.raises(NotImplementedError):
            call()
