"""Tests for the automatic-motion interlock, the safe move helpers and the KV trace format."""

import logging

import pytest

import config as cfg
from core.halfnut import HalfNutController
from core.motion_controller import MotionController
from core.spindle import SpindleMonitor
from log_setup import KV, iter_traces, parse_kv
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


def test_handwheel_follows_in_threading_mode_setup(hw_state, monkeypatch):
    hw, state = hw_state
    monkeypatch.setattr(cfg, "JOG_X_SMOOTH_S", 0)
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


def test_kv_round_trip_and_lazy_formatting():
    rec = KV("thread.pass", n=3, label="Pass 2/8", mm=0.1234567, pts=[(0, -5), (1, 2)], ok=True)
    line = f"12:00:00 DEBUG   modes: {rec}"
    assert parse_kv(line) == ("thread.pass", {"n": "3", "label": "Pass_2/8", "mm": "0.123457",
                                              "pts": "[[0,-5],[1,2]]", "ok": "True"})
    assert parse_kv("plain message with no fields")[0] == "plain"

    class Boom:
        def __str__(self):
            raise AssertionError("formatted although DEBUG is off")

    logging.getLogger("kv.lazy").setLevel(logging.INFO)
    logging.getLogger("kv.lazy").debug(KV("x", v=Boom()))


def test_iter_traces_extracts_only_trace_records():
    log_lines = [
        "21:47:54 INFO    log_setup: Logging initialised (level=DEBUG console=True file=x)",
        f"21:47:54 INFO    log_setup: {KV('machine.geometry', z_steps_mm=562.5)}",
        "21:47:55 DEBUG   core.motion: Z step +1 -> mtr_pos_z=12",
        f"21:47:56 WARNING modes: {KV('motion.fault', reason='E-STOP', z=5)}",
    ]
    recs = list(iter_traces(log_lines))
    assert [r["event"] for r in recs] == ["machine.geometry", "motion.fault"]
    assert recs[1] == {"time": "21:47:56", "event": "motion.fault", "reason": "E-STOP", "z": "5"}
    assert [r["event"] for r in iter_traces(log_lines, "motion.")] == ["motion.fault"]
