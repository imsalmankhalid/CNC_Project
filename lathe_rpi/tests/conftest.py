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
from hal.mock_interface import MockInterface
from core.state_manager import reset_state
from log_setup import parse_kv, setup_logging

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
