"""
Tests for MotionController – Z and X handwheel logic.

These tests use the MockInterface to inject encoder counts and assert
that the correct number of motor steps are issued.
"""

import pytest
import time
import config as cfg
from core.motion_controller import MotionController
from core.state_manager import get_state


class TestZHandwheel:
    """Z-axis handwheel encoder → servo step conversion."""

    def test_z_no_input_no_steps(self, hw_state):
        hw, state = hw_state
        mc = MotionController(hw)
        # Call internal method directly (no thread needed)
        mc._z_enc_old = hw.get_z_encoder()
        mc._process_z_handwheel()
        assert hw.z_steps_issued == 0

    def test_z_positive_encoder_issues_positive_steps(self, hw_state):
        hw, state = hw_state
        mc = MotionController(hw)
        mc._z_enc_old = 0
        # Simulate 100 encoder counts in + direction
        hw.simulate_z_encoder(100)
        mc._process_z_handwheel()
        assert hw.z_steps_issued > 0, "Positive encoder input should issue positive Z steps"

    def test_z_negative_encoder_issues_negative_steps(self, hw_state):
        hw, state = hw_state
        mc = MotionController(hw)
        mc._z_enc_old = 0
        hw.simulate_z_encoder(-100)
        mc._process_z_handwheel()
        assert hw.z_steps_issued < 0, "Negative encoder input should issue negative Z steps"

    def test_z_small_input_below_threshold_no_step(self, hw_state):
        """Encoder counts below COUNT_ADJ_INV should not trigger a step."""
        hw, state = hw_state
        mc = MotionController(hw)
        mc._z_enc_old = 0
        # AMT103-V at 2000 CPR: Z_COUNT_ADJ_INV ≈ 0.82 → need >= 0.82 enc counts
        # Send 0 (no change) → no step
        mc._process_z_handwheel()
        assert hw.z_steps_issued == 0

    def test_z_position_updates_in_state(self, hw_state):
        hw, state = hw_state
        mc = MotionController(hw)
        mc._z_enc_old = 0
        hw.simulate_z_encoder(cfg.Z_ENC_CNT_PER_REV)  # one full revolution
        mc._process_z_handwheel()
        assert state.mtr_pos_z != 0, "Motor position must update after encoder input"

    @pytest.mark.skip(reason="Z limits temporarily disabled for bench testing "
                             "(Z mirrors X). Re-enable when the Z velocity/limit/"
                             "auto-stop logic in _process_z_handwheel is restored.")
    def test_z_limit_plus_blocks_positive_motion(self, hw_state):
        hw, state = hw_state
        state.limit_z_plus = True
        mc = MotionController(hw)
        mc._z_enc_old = 0
        hw.simulate_z_encoder(200)
        mc._process_z_handwheel()
        # Some steps may already have been calculated before limit check
        # Key assertion: steps should be 0 or very small (limited)
        assert hw.z_steps_issued == 0 or state.mtr_pos_z == 0, \
            "Z+ limit should block positive Z motion"

    @pytest.mark.skip(reason="Z limits temporarily disabled for bench testing "
                             "(Z mirrors X). Re-enable when the Z velocity/limit/"
                             "auto-stop logic in _process_z_handwheel is restored.")
    def test_z_limit_minus_blocks_negative_motion(self, hw_state):
        hw, state = hw_state
        state.limit_z_minus = True
        mc = MotionController(hw)
        mc._z_enc_old = 0
        hw.simulate_z_encoder(-200)
        mc._process_z_handwheel()
        total = sum(hw.z_step_history) if hw.z_step_history else 0
        assert hw.z_steps_issued == 0 or total >= 0, \
            "Z- limit should block negative Z motion"

    @pytest.mark.skip(reason="Z auto-stop temporarily disabled for bench testing "
                             "(Z mirrors X). Re-enable when the Z velocity/limit/"
                             "auto-stop logic in _process_z_handwheel is restored.")
    def test_z_autostop_halts_at_target(self, hw_state):
        hw, state = hw_state
        # Set stop at 100 motor counts from current position
        state.mtr_pos_z = 0
        state.mem_stop_z[0] = 100
        mc = MotionController(hw)
        mc._z_enc_old = 0
        # Push many encoder counts to try to overshoot
        hw.simulate_z_encoder(cfg.Z_ENC_CNT_PER_REV * 3)
        mc._process_z_handwheel()
        assert state.mtr_pos_z <= 100, \
            f"Autostop should prevent motor going beyond 100 counts; got {state.mtr_pos_z}"


class TestXHandwheel:
    """X-axis handwheel encoder → servo step conversion."""

    def test_x_positive_encoder_issues_positive_steps(self, hw_state):
        hw, state = hw_state
        mc = MotionController(hw)
        mc._x_enc_old = 0
        hw.simulate_x_encoder(50)
        mc._process_x_handwheel()
        assert hw.x_steps_issued > 0

    def test_x_negative_encoder_issues_negative_steps(self, hw_state):
        hw, state = hw_state
        mc = MotionController(hw)
        mc._x_enc_old = 0
        hw.simulate_x_encoder(-50)
        mc._process_x_handwheel()
        assert hw.x_steps_issued < 0

    def test_x_position_updates(self, hw_state):
        hw, state = hw_state
        mc = MotionController(hw)
        mc._x_enc_old = 0
        hw.simulate_x_encoder(cfg.X_ENC_CNT_PER_REV)
        mc._process_x_handwheel()
        assert state.mtr_pos_x != 0


class TestLimitSwitchPolling:
    """Limit switch state is reflected in MachineState."""

    def test_limit_z_plus_detected(self, hw_state):
        hw, state = hw_state
        hw.trigger_limit("Z", "+", True)
        mc = MotionController(hw)
        mc._check_limits()
        assert state.limit_z_plus is True

    def test_limit_clears_when_released(self, hw_state):
        hw, state = hw_state
        hw.trigger_limit("Z", "+", True)
        mc = MotionController(hw)
        mc._check_limits()
        hw.trigger_limit("Z", "+", False)
        mc._check_limits()
        assert state.limit_z_plus is False


class TestJogRatio:
    """Per-axis handwheel jog ratio multiplies motor steps per encoder count."""

    def _z_steps(self, hw_state, ratio, enc=3):
        hw, state = hw_state
        state.jog_ratio_z = ratio
        hw.z_steps_issued = 0
        mc = MotionController(hw)
        mc._z_enc_old = hw.get_z_encoder()
        for _ in range(enc):
            hw.simulate_z_encoder(1)
            mc._process_z_handwheel()
        return abs(hw.z_steps_issued)

    def test_higher_ratio_gives_proportionally_more_steps(self, hw_state):
        base = self._z_steps(hw_state, 1.0)
        fast = self._z_steps(hw_state, 2.0)
        assert fast >= 2 * base - 1

    def test_ratio_is_clamped_per_axis(self, hw_state):
        hw, state = hw_state
        mc = MotionController(hw)
        state.jog_ratio_z, state.jog_ratio_x = 100.0, 100.0
        assert mc._jog_ratio("z") == cfg.JOG_Z_RATIO_MAX
        assert mc._jog_ratio("x") == cfg.JOG_X_RATIO_MAX
        state.jog_ratio_z, state.jog_ratio_x = 0.0, 0.0
        assert mc._jog_ratio("z") == cfg.JOG_RATIO_MIN

    def test_axes_use_independent_ratios(self, hw_state):
        hw, state = hw_state

        def x_travel(ratio):
            state.mtr_pos_x = 0
            state.jog_ratio_x = ratio
            mc = MotionController(hw)
            mc._x_enc_old = hw.get_x_encoder()
            for _ in range(3):
                hw.simulate_x_encoder(1)
                mc._process_x_handwheel()
            return abs(state.mtr_pos_x)

        state.jog_ratio_z = 1.0
        assert x_travel(3.0) >= 3 * x_travel(1.0) - 3   # X scaled by its own ratio
        assert self._z_steps(hw_state, 1.0) > 0          # Z unaffected by X slider

    def test_backlog_is_capped_so_motor_stops_quickly(self, hw_state):
        hw, state = hw_state
        state.jog_ratio_z = cfg.JOG_Z_RATIO_MAX
        mc = MotionController(hw)
        mc._z_enc_old = 0
        hw.simulate_z_encoder(100_000)  # huge burst of encoder counts
        mc._process_z_handwheel()
        z_adj = cfg.Z_COUNT_ADJ_INV / cfg.JOG_Z_RATIO_MAX
        cap_steps = max(cfg.JOG_MAX_BACKLOG_STEPS, cfg.JOG_MIN_BACKLOG_COUNTS / z_adj)
        assert abs(hw.z_steps_issued) <= cap_steps + 1

    def test_single_count_is_not_truncated_by_backlog_cap(self, hw_state):
        """Z needs ~50 motor steps per encoder count; none may be dropped."""
        hw, state = hw_state
        state.jog_ratio_z = 1.0
        mc = MotionController(hw)
        mc._z_enc_old = 0
        hw.simulate_z_encoder(1)
        mc._process_z_handwheel()
        assert abs(hw.z_steps_issued) == pytest.approx(1 / cfg.Z_COUNT_ADJ_INV, abs=1.5)


class TestJogRatioPersistence:
    def test_saved_ratios_are_restored_per_axis_and_clamped(self):
        from core.settings_store import load_jog_ratio, save_jog_ratio
        assert load_jog_ratio("x") == cfg.JOG_X_RATIO_DEFAULT  # nothing saved yet
        assert load_jog_ratio("z") == cfg.JOG_Z_RATIO_DEFAULT
        save_jog_ratio("x", 7.5)
        save_jog_ratio("z", 2.5)
        assert load_jog_ratio("x") == 7.5
        assert load_jog_ratio("z") == 2.5
        save_jog_ratio("z", 999)
        assert load_jog_ratio("z") == cfg.JOG_Z_RATIO_MAX

    def test_legacy_single_ratio_key_loads_as_x(self):
        import json
        from core.settings_store import load_jog_ratio
        with open(cfg.USER_SETTINGS_FILE, "w") as fh:
            json.dump({"jog_ratio": 4.0}, fh)
        assert load_jog_ratio("x") == 4.0
        assert load_jog_ratio("z") == cfg.JOG_Z_RATIO_DEFAULT

    def test_corrupt_file_falls_back_to_default(self):
        from core.settings_store import load_jog_ratio
        with open(cfg.USER_SETTINGS_FILE, "w") as fh:
            fh.write("{not json")
        assert load_jog_ratio("x") == cfg.JOG_X_RATIO_DEFAULT


class TestCalibration:
    """One handwheel revolution must give the configured (Z_/X_HANDWHEEL) travel."""

    def test_z_one_rev_matches_config(self, hw_state):
        hw, state = hw_state
        state.jog_ratio_z = 1.0
        mc = MotionController(hw)
        mc._z_enc_old = 0
        for _ in range(cfg.Z_ENC_CNT_PER_REV):   # turn the wheel one count at a time
            hw.simulate_z_encoder(1)
            mc._process_z_handwheel()
        assert abs(state.z_display_mm()) == pytest.approx(cfg.Z_HANDWHEEL, rel=0.01)

    def test_x_one_rev_matches_config(self, hw_state):
        hw, state = hw_state
        state.jog_ratio_x = 1.0
        mc = MotionController(hw)
        mc._x_enc_old = 0
        for _ in range(cfg.X_ENC_CNT_PER_REV):
            hw.simulate_x_encoder(1)
            mc._process_x_handwheel()
        assert abs(state.x_display_mm()) == pytest.approx(cfg.X_HANDWHEEL, rel=0.01)


class TestAntiDither:
    def test_encoder_flicker_does_not_move_motor_back_and_forth(self, hw_state):
        hw, state = hw_state
        state.jog_ratio_z = 1.0
        mc = MotionController(hw)
        mc._z_enc_old = 0
        hw.simulate_z_encoder(5)           # real movement
        mc._process_z_handwheel()
        issued = hw.z_steps_issued
        for _ in range(10):                # touch: +-1 count flicker
            hw.simulate_z_encoder(-1)
            mc._process_z_handwheel()
            hw.simulate_z_encoder(1)
            mc._process_z_handwheel()
        assert hw.z_steps_issued == issued

    def test_real_reversal_still_follows(self, hw_state):
        hw, state = hw_state
        state.jog_ratio_z = 1.0
        mc = MotionController(hw)
        mc._z_enc_old = 0
        hw.simulate_z_encoder(5)
        mc._process_z_handwheel()
        for _ in range(5):
            hw.simulate_z_encoder(-1)
            mc._process_z_handwheel()
        assert state.mtr_pos_z == pytest.approx(0, abs=cfg.Z_COUNT_ADJ_INV ** -1 * 2)


class TestZJogPacing:
    def test_z_steps_ramp_from_slow_and_never_exceed_max_rate(self, hw_state, monkeypatch):
        hw, state = hw_state
        monkeypatch.setattr(cfg, "JOG_Z_MAX_RATE_SPS", 8000)
        monkeypatch.setattr(cfg, "JOG_Z_START_RATE_SPS", 1000)
        monkeypatch.setattr(cfg, "JOG_Z_ACCEL_SPS2", 40000)
        monkeypatch.setattr(cfg, "JOG_PACE_RESTART_S", 0.03)
        state.jog_ratio_z = 1.0
        times = []
        orig = hw.z_step
        hw.z_step = lambda n: (times.append(time.perf_counter()), orig(n))[1]
        mc = MotionController(hw)
        mc._z_enc_old = 0
        hw.simulate_z_encoder(20)   # ~30 steps from rest
        mc._process_z_handwheel()
        gaps = [b - a for a, b in zip(times, times[1:])]
        assert len(times) > 20
        assert gaps[0] >= 0.8 / cfg.JOG_Z_START_RATE_SPS      # starts slow
        assert min(gaps) >= 0.7 / cfg.JOG_Z_MAX_RATE_SPS      # never above max
        assert sum(gaps[:5]) > 1.3 * sum(gaps[-5:])           # speeds up


class TestCalibTrace:
    def test_segment_and_zero_lines_are_logged(self, hw_state, monkeypatch, caplog):
        import logging
        from core.calib_log import CalibRecorder, log_zero
        hw, state = hw_state
        monkeypatch.setattr(cfg, "CALIB_TRACE", True)
        monkeypatch.setattr(cfg, "CALIB_IDLE_S", 0.05)
        monkeypatch.setattr(cfg, "CALIB_TRACE_FILE", "/tmp/_calib_test_trace.log")
        rec = CalibRecorder(hw, state)
        mc = MotionController(hw)
        mc._x_enc_old = 0
        with caplog.at_level(logging.INFO, logger="calib"):
            rec.tick()
            for _ in range(20):
                hw.simulate_x_encoder(1)
                mc._process_x_handwheel()
                rec.tick()
            time.sleep(0.1)
            rec.tick()
            log_zero(state, "x")
        text = "\n".join(r.getMessage() for r in caplog.records)
        assert "CALIB seg axis=X dir=+ d_enc=+20" in text
        assert "CALIB zero axis=X" in text


class _TrainHw:
    """MockInterface + emulated hardware-timed Z pulse queue (records segments)."""

    def __init__(self, hw):
        self._hw = hw
        self.supports_z_pulse_train = True
        self.segs = []        # (count, period_us, forward, start, end)
        self.aborted = 0

    def __getattr__(self, name):
        return getattr(self._hw, name)

    def _tail(self):
        return max([s[4] for s in self.segs] + [time.perf_counter()])

    def z_train_queue(self, count, period_us, forward=True):
        start = self._tail()
        self.segs.append((count, period_us, forward, start, start + count * period_us * 1e-6))
        return True

    def z_train_room(self):
        now = time.perf_counter()
        return 10 - sum(1 for s in self.segs if s[4] > now)

    def z_train_busy(self):
        return any(s[4] > time.perf_counter() for s in self.segs)

    def z_train_abort(self):
        self.aborted += 1


class TestSmoothZJog:
    def _run(self, hw, mc, counts, per_s):
        """Turn the Z handwheel *counts* counts at *per_s* counts/second."""
        t_end = time.perf_counter() + abs(counts) / per_s + 0.6
        sent, sign = 0, 1 if counts > 0 else -1
        t0 = time.perf_counter()
        while time.perf_counter() < t_end:
            due = min(abs(counts), int((time.perf_counter() - t0) * per_s))
            while sent < due:
                hw.simulate_z_encoder(sign)
                sent += 1
            mc._process_z_handwheel()
            time.sleep(0.0005)

    def test_follows_handwheel_with_even_continuous_steps(self, hw_state):
        hw, state = hw_state
        state.jog_ratio_z = 1.0
        thw = _TrainHw(hw)
        mc = MotionController(thw)
        mc._z_enc_old = hw.get_z_encoder()
        self._run(hw, mc, 40, per_s=40)            # slow, steady turn
        expected = 40 / cfg.Z_COUNT_ADJ_INV
        assert state.mtr_pos_z == pytest.approx(expected, abs=2)
        assert sum(c for c, *_ in thw.segs) == state.mtr_pos_z
        # no big bursts: every segment is spread out (<= ~1 segment length)
        assert all(c * p * 1e-6 <= 2.5 * cfg.JOG_Z_SEGMENT_S for c, p, *_ in thw.segs)
        # rate never exceeds the configured maximum
        assert min(p for _, p, *_ in thw.segs) >= 1e6 / cfg.JOG_Z_SMOOTH_MAX_SPS - 1

    def test_direction_changes_only_when_queue_idle(self, hw_state):
        hw, state = hw_state
        state.jog_ratio_z = 1.0
        thw = _TrainHw(hw)
        mc = MotionController(thw)
        mc._z_enc_old = hw.get_z_encoder()
        self._run(hw, mc, 10, per_s=100)
        self._run(hw, mc, -10, per_s=100)
        segs = thw.segs
        for a, b in zip(segs, segs[1:]):
            if a[2] != b[2]:
                assert b[3] >= a[4] - 1e-4, "reversed while pulses were still running"
        assert state.mtr_pos_z == pytest.approx(0, abs=2)

    def test_backlog_cap_and_halfnut_ownership(self, hw_state):
        hw, state = hw_state
        state.jog_ratio_z = 1.0
        thw = _TrainHw(hw)
        mc = MotionController(thw)
        mc._z_enc_old = hw.get_z_encoder()
        hw.simulate_z_encoder(1000)                # far faster than the motor
        for _ in range(400):
            mc._process_z_handwheel()
            time.sleep(0.0005)
        time.sleep(0.2)
        for _ in range(50):
            mc._process_z_handwheel()
        assert state.mtr_pos_z <= cfg.JOG_Z_MAX_BACKLOG_STEPS + 1
        before = len(thw.segs)
        state.halfnut_feeding = True
        hw.simulate_z_encoder(50)
        for _ in range(50):
            mc._process_z_handwheel()
        assert len(thw.segs) == before, "jog must not queue pulses during a half-nut feed"


class TestZDriveLimits:
    """Software must never ask the Z ClearPath for more than it can follow."""

    def test_jog_and_feed_stay_within_drive_limits(self):
        feed_sps = cfg.FEED_RATE_MAX_MM / cfg.Z_PITCH * cfg.Z_MTR_CNT_PER_REV / 60.0
        assert feed_sps <= cfg.Z_DRIVE_MAX_SPS
        assert cfg.JOG_Z_SMOOTH_MAX_SPS <= cfg.Z_DRIVE_MAX_SPS
        assert cfg.JOG_Z_SMOOTH_ACCEL <= cfg.Z_DRIVE_MAX_ACCEL_SPS2
