"""
Tests for HalfNutController – electronic feed logic.
"""

import time
import pytest
from core.halfnut import HalfNutController
from core.state_manager import get_state
import config as cfg


class TestHalfNutFeed:
    """Verify that the half-nut feed thread issues the correct steps."""

    def test_no_feed_when_lever_released(self, hw_state):
        hw, state = hw_state
        hw.set_halfnut(False)
        hn = HalfNutController(hw)
        hn.poll()
        time.sleep(0.05)
        assert hw.z_steps_issued == 0, "No Z steps when lever not engaged"

    def test_feed_starts_on_lever_engage(self, hw_state):
        hw, state = hw_state
        state.feed_rate_mm = 254.0   # 10 IPM – reasonable test speed
        hn = HalfNutController(hw)
        hw.set_halfnut(False)
        hn.poll()          # arm: lever seen released first
        hw.set_halfnut(True)
        hn.poll()
        # Allow feed thread to run briefly
        time.sleep(0.15)
        hn.stop_feed()
        time.sleep(0.05)
        assert hw.z_steps_issued > 0, "Z steps should be issued after lever engage"

    def test_feed_stops_when_lever_released(self, hw_state):
        hw, state = hw_state
        state.feed_rate_mm = 254.0
        hn = HalfNutController(hw)
        hw.set_halfnut(False)
        hn.poll()          # arm: lever seen released first
        hw.set_halfnut(True)
        hn.poll()
        time.sleep(0.1)
        hw.set_halfnut(False)
        time.sleep(0.1)
        steps_at_stop = hw.z_steps_issued
        time.sleep(0.15)
        assert hw.z_steps_issued == steps_at_stop, \
            "No additional steps after lever release"

    def test_feed_stops_at_zstop_position(self, hw_state):
        hw, state = hw_state
        state.feed_rate_mm = 1270.0   # 50 IPM – fast so test completes quickly
        # Set Z stop at 50 motor counts ahead
        state.mtr_pos_z = 0
        state.mem_stop_z[0] = 50
        hn = HalfNutController(hw)
        hw.set_halfnut(False)
        hn.poll()          # arm: lever seen released first
        hw.set_halfnut(True)
        hn.poll()
        time.sleep(0.3)
        hn.stop_feed()
        assert state.mtr_pos_z <= 50 + 5, \
            f"Feed should stop near Z-stop=50; got {state.mtr_pos_z}"

    def test_feed_does_not_move_beyond_limit_z_plus(self, hw_state):
        hw, state = hw_state
        state.feed_rate_mm = 1270.0
        state.limit_z_plus = True   # limit pre-triggered
        hn = HalfNutController(hw)
        hw.set_halfnut(False)
        hn.poll()          # arm: lever seen released first
        hw.set_halfnut(True)
        hn.poll()
        time.sleep(0.15)
        hn.stop_feed()
        assert hw.z_steps_issued == 0, \
            "Feed must not move when Z+ limit is active"

    def test_encoder_reset_after_feed(self, hw_state):
        hw, state = hw_state
        state.feed_rate_mm = 1270.0
        # Set a short stop distance
        state.mtr_pos_z = 0
        state.mem_stop_z[0] = 20
        hn = HalfNutController(hw)
        hw.set_halfnut(False)
        hn.poll()          # arm: lever seen released first
        hw.set_halfnut(True)
        hn.poll()
        time.sleep(0.3)
        hn.stop_feed()
        # After feed, encoder should be at its pre-feed value
        assert hw.get_z_encoder() == 0, \
            "Z encoder should be reset to pre-feed value after completion"


class TestHalfNutFeedRate:
    def test_feed_speed_follows_feed_rate(self, hw_state):
        """Steps/sec must track feed_rate_mm (pot), not run flat out."""
        hw, state = hw_state
        state.feed_rate_mm = 254.0          # 10 IPM
        expected_sps = state.feed_rate_mm / cfg.Z_PITCH * cfg.Z_MTR_CNT_PER_REV / 60.0
        hn = HalfNutController(hw)
        hw.set_halfnut(False)
        hn.poll()          # arm: lever seen released first
        hw.set_halfnut(True)
        hn.poll()
        time.sleep(0.6)
        hn.stop_feed()
        time.sleep(0.05)
        assert 0.7 * expected_sps * 0.6 < hw.z_steps_issued < 1.3 * expected_sps * 0.6

    def test_dro_position_updates_during_feed(self, hw_state):
        hw, state = hw_state
        state.feed_rate_mm = 254.0
        hn = HalfNutController(hw)
        hw.set_halfnut(False)
        hn.poll()          # arm: lever seen released first
        hw.set_halfnut(True)
        hn.poll()
        time.sleep(0.2)
        mid = state.mtr_pos_z
        hn.stop_feed()
        assert mid > 0

    def test_steps_are_single_and_ramped_at_high_feed(self, hw_state):
        """A fast feed must not burst steps or jump straight to full speed."""
        hw, state = hw_state
        feed = 500.0   # keeps the required rate under HALFNUT_MAX_STEP_RATE
        state.feed_rate_mm = feed
        hn = HalfNutController(hw)
        hw.set_halfnut(False)
        hn.poll()
        hw.set_halfnut(True)
        hn.poll()
        time.sleep(0.1)
        hn.stop_feed()
        time.sleep(0.05)
        assert set(hw.z_step_history) == {1}, "steps must be sent one at a time"
        full_speed_sps = feed / cfg.Z_PITCH * cfg.Z_MTR_CNT_PER_REV / 60.0
        assert hw.z_steps_issued < 0.5 * full_speed_sps * 0.1, "feed must ramp up"


class _TrainHal:
    """MockInterface wrapper that emulates a hardware-timed pulse-train queue."""

    def __init__(self, hw):
        self._hw = hw
        self.supports_z_pulse_train = True
        self.segments = []          # (count, period_us, start, end)
        self.aborted = False
        self.dirs = []

    def __getattr__(self, name):
        return getattr(self._hw, name)

    def _tail(self):
        return max([s[3] for s in self.segments] + [time.perf_counter()])

    def z_train_queue(self, count, period_us, forward=True):
        self.dirs.append(forward)
        if self.z_train_room() <= 0:
            return False
        start = self._tail()
        self.segments.append((count, period_us, start, start + count * period_us * 1e-6))
        return True

    def z_train_room(self):
        now = time.perf_counter()
        return 10 - sum(1 for s in self.segments if s[3] > now)

    def z_train_busy(self):
        return any(s[3] > time.perf_counter() for s in self.segments)

    def z_train_abort(self):
        self.aborted = True

    @property
    def total_steps(self):
        return sum(s[0] for s in self.segments)


class TestHalfNutPulseTrain:
    def _setup(self, hw_state, feed):
        hw, state = hw_state
        state.feed_rate_mm = feed
        thal = _TrainHal(hw)
        hn = HalfNutController(thal)
        hw.set_halfnut(False)
        hn.poll()
        hw.set_halfnut(True)
        hn.poll()
        return hw, state, thal, hn

    def test_ramps_up_and_never_exceeds_target_rate(self, hw_state):
        hw, state, thal, hn = self._setup(hw_state, 1270.0)
        time.sleep(0.8)
        hw.set_halfnut(False)
        time.sleep(0.2)
        periods = [s[1] for s in thal.segments]
        target_us = 60e6 * cfg.Z_PITCH / (1270.0 * cfg.Z_MTR_CNT_PER_REV)
        assert periods[0] > 5 * target_us, "must start slow"
        assert all(b <= a + 1 for a, b in zip(periods, periods[1:])), "monotonic ramp"
        assert min(periods) >= round(target_us) - 1
        assert not thal.aborted

    def test_queue_stays_short_and_stop_is_exact(self, hw_state):
        hw, state, thal, hn = self._setup(hw_state, 254.0)
        time.sleep(0.4)
        hw.set_halfnut(False)
        time.sleep(0.3)
        assert thal.total_steps > 0
        assert state.mtr_pos_z == thal.total_steps, "DRO must equal steps queued"
        lookahead = max(s[3] for s in thal.segments) - thal.segments[-1][2]
        assert lookahead < 0.05

    def test_stops_exactly_at_z_stop(self, hw_state):
        hw, state = hw_state
        state.mem_stop_z[0] = 120
        hw2, state2, thal, hn = self._setup(hw_state, 1270.0)
        time.sleep(0.6)
        assert thal.total_steps == 120
        assert state.mtr_pos_z == 120

    def test_limit_aborts_queue(self, hw_state):
        hw, state, thal, hn = self._setup(hw_state, 254.0)
        time.sleep(0.1)
        state.limit_z_plus = True
        time.sleep(0.1)
        assert thal.aborted


class TestHalfNutDirection:
    def _engage(self, hw, hn):
        hw.set_halfnut(False)
        hn.poll()
        hw.set_halfnut(True)
        hn.poll()

    def test_reverse_feed_moves_negative_software(self, hw_state):
        hw, state = hw_state
        state.feed_rate_mm = 254.0
        state.halfnut_dir = -1
        hn = HalfNutController(hw)
        self._engage(hw, hn)
        time.sleep(0.2)
        hn.stop_feed()
        time.sleep(0.05)
        assert hw.z_steps_issued < 0
        assert state.mtr_pos_z == hw.z_steps_issued

    def test_reverse_feed_stops_at_z_stop_behind(self, hw_state):
        hw, state = hw_state
        state.mtr_pos_z = 0
        state.mem_stop_z[0] = -40
        state.feed_rate_mm = 1270.0
        state.halfnut_dir = -1
        hn = HalfNutController(hw)
        self._engage(hw, hn)
        time.sleep(0.5)
        assert state.mtr_pos_z == -40

    def test_reverse_uses_minus_limit_only(self, hw_state):
        hw, state = hw_state
        state.feed_rate_mm = 254.0
        state.halfnut_dir = -1
        state.limit_z_plus = True      # irrelevant when feeding Z-
        hn = HalfNutController(hw)
        self._engage(hw, hn)
        time.sleep(0.15)
        hn.stop_feed()
        assert hw.z_steps_issued < 0
        state.limit_z_minus = True
        time.sleep(0.1)

    def test_pulse_train_reverse_sets_direction(self, hw_state):
        hw, state = hw_state
        state.feed_rate_mm = 254.0
        state.halfnut_dir = -1
        thal = _TrainHal(hw)
        hn = HalfNutController(thal)
        self._engage(hw, hn)
        time.sleep(0.3)
        hw.set_halfnut(False)
        time.sleep(0.2)
        assert thal.dirs and not any(thal.dirs)
        assert state.mtr_pos_z == -thal.total_steps


class TestHalfNutTraceAndInterlocks:
    """Stop reasons in the trace and the handwheel lock-out while a feed runs."""

    def test_trace_reports_stop_reason_and_feed(self, hw_state, trace):
        hw, state = hw_state
        state.feed_rate_mm = 1270.0
        state.mem_stop_z[0] = 200
        hn = HalfNutController(hw)
        hw.set_halfnut(False)
        hn.poll()                       # arm: lever seen released first
        hw.set_halfnut(True)
        hn.poll()
        hn._feed_thread.join(5.0)
        (rec,) = trace("halfnut.feed")
        assert rec["stop"] == "target"
        assert int(rec["moved"]) == int(rec["target"]) == 200 == state.mtr_pos_z
        assert 0 < float(rec["feed"]) <= 1.1 * float(rec["feed_set"]), "feed faster than set"

    @pytest.mark.parametrize("trip,reason", [("estop", "estop"), ("limit_z", "limit")])
    def test_estop_and_axis_limit_stop_feed(self, hw_state, trace, trip, reason):
        hw, state = hw_state
        state.feed_rate_mm = 254.0
        hn = HalfNutController(hw)
        hw.set_halfnut(False)
        hn.poll()
        hw.set_halfnut(True)
        hn.poll()
        time.sleep(0.05)
        assert state.auto_motion, "handwheel must be locked out while feeding"
        setattr(state, trip, True)
        hn._feed_thread.join(5.0)
        assert not hn.is_feeding and not state.auto_motion
        assert trace("halfnut.feed")[0]["stop"] == reason
