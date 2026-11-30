"""
conftest.py – shared pytest fixtures for all test modules.

These fixtures provide a fresh MockInterface and reset MachineState
before every test to ensure complete isolation.
"""

import sys
import os

# Ensure the project root is on sys.path so tests can import modules directly
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import logging

import pytest
import config as cfg
from hal.mock_interface import MockInterface
from core.state_manager import reset_state
from log_setup import parse_kv, setup_logging
# HTML report (logs/test_report.html): the hooks live in tests/html_report.py.
from tests.html_report import (  # noqa: F401
    pytest_addoption, pytest_configure, pytest_runtest_logreport, pytest_sessionstart,
    pytest_terminal_summary,
)

# setup_logging() replaces root handlers; run it before pytest's capture handlers exist.
setup_logging()


@pytest.fixture
def hw():
    """A freshly initialised MockInterface with a clean slate."""
    interface = MockInterface()
    interface.initialise()
    return interface


@pytest.fixture
def state():
    """A freshly reset MachineState singleton."""
    return reset_state()


@pytest.fixture
def hw_state(hw, state):
    """Convenience fixture returning (hw, state) together."""
    return hw, state


@pytest.fixture
def trace(caplog):
    """trace("thread.pass") -> list of {key: str} for each KV debug record of that event."""
    caplog.set_level(logging.DEBUG)

    def records(event):
        parsed = (parse_kv(r.getMessage()) for r in caplog.records)
        return [kv for ev, kv in parsed if ev == event]

    return records


@pytest.fixture(autouse=True)
def isolated_user_settings(tmp_path, monkeypatch):
    """Keep tests from reading/writing the real user_settings.json."""
    monkeypatch.setattr(cfg, "USER_SETTINGS_FILE", str(tmp_path / "user_settings.json"))


@pytest.fixture(autouse=True)
def quiet_event_beeps(monkeypatch):
    """No pass/job beeps while testing (tests/test_sounds.py turns them on)."""
    monkeypatch.setattr(cfg, "SOUND_EVENTS", False)


@pytest.fixture(autouse=True)
def isolated_backups(tmp_path, monkeypatch):
    """Settings versions go to a per-test folder."""
    monkeypatch.setattr(cfg, "SETTINGS_BACKUP_DIR", str(tmp_path / "backups"))


_CAL_KEYS = [f"{a}_{n}" for a in "XZ"
             for n in ("STEPS_PER_MM_CAL", "ENC_CNT_PER_REV", "HANDWHEEL")] + ["POT_ADC_MIN", "POT_ADC_MAX"]


@pytest.fixture(autouse=True)
def isolated_autocal(tmp_path, monkeypatch):
    """Own autocal.json per test, and undo any run-time calibration afterwards."""
    monkeypatch.setattr(cfg, "AUTOCAL_FILE", str(tmp_path / "autocal.json"))
    saved = {k: getattr(cfg, k) for k in _CAL_KEYS}
    yield
    for k, v in saved.items():
        setattr(cfg, k, v)
    cfg.recompute_derived()
