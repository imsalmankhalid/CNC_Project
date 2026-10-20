"""Tests for the automatic-motion interlock and the safe move helpers."""

import pytest

import config as cfg
from core.halfnut import HalfNutController
from core.motion_controller import MotionController
from core.spindle import SpindleMonitor
from modes.base_mode import BaseMode, MotionFault


class _Mode(BaseMode):
    def enter(self): pass
    def exit(self): pass
    def tick(self): pass


def test_handwheel_ignored_and_not_replayed_during_auto_motion(hw_state):
    hw, state = hw_state
    mc = MotionController(hw)
    state.auto_motion = True
    hw.simulate_z_encoder(cfg.Z_ENC_CNT_PER_REV)
    mc._handwheel_cycle()
    assert hw.z_steps_issued == 0
    state.auto_motion = False
    mc._handwheel_cycle()
    assert hw.z_steps_issued == 0, "rotation during auto motion must be discarded"


def test_handwheel_follows_in_threading_mode_setup(hw_state):
    hw, state = hw_state
    mc = MotionController(hw)
    state.mode = 1
    hw.simulate_x_encoder(cfg.X_ENC_CNT_PER_REV)
    mc._handwheel_cycle()
    assert hw.x_steps_issued != 0


def test_halfnut_ignored_outside_standard_mode(hw_state):
    hw, state = hw_state
    hn = HalfNutController(hw)
    state.mode = 3
    hw.set_halfnut(True)
    hn.poll()
    assert not hn.is_feeding
    state.mode = 0
    hn.poll()   # lever already held: no rising edge, no feed
    assert not hn.is_feeding


def test_spindle_pulse_publishes_index_time(hw_state):
    hw, state = hw_state
    sm = SpindleMonitor(hw)
    sm.start()
    hw.fire_spindle_pulse()
    assert state.spindle_index_time_us > 0


@pytest.mark.parametrize("trip", ["estop", "limit_z"])
def test_move_stops_on_estop_or_limit(hw_state, trip):
    hw, state = hw_state
    mode = _Mode(hw)
    calls = []

    def z_step(n):
        calls.append(n)
        if len(calls) == 2:
            setattr(state, trip, True)

    hw.z_step = z_step
    with mode._auto_motion():
        assert state.auto_motion
        mode._move("Z", 10 * BaseMode.MOVE_CHUNK)
    assert len(calls) == 2
    assert state.mtr_pos_z == 2 * BaseMode.MOVE_CHUNK
    assert mode.fault
    assert not state.auto_motion


def test_move_raises_outside_context(hw_state):
    hw, state = hw_state
    mode = _Mode(hw)
    state.limit_x = True
    with pytest.raises(MotionFault):
        mode._move("X", 5)
