"""
Motion Controller
=================
Real-time Z and X axis handwheel → servo motion.

Ported from:  20_HandWh_Z.ino  and  21_HandWh_X.ino

The key algorithm (unchanged from Arduino version):
  1. Read encoder, compute delta vs previous read → accumulate into buffer.
  2. While |buffer| >= Z_COUNT_ADJ_INV (i.e. ≥ 1 motor count needed),
     compute velocity from buffer size, select step-batch size to fit
     within the available LCD-update window, issue motor steps, and subtract
     from buffer.
  3. Each axis tracks its own encoder independently via a stored "old" count,
     so Z and X can be jogged at the same time.

NOTE (bench testing): Z is temporarily simplified to the same plain
±1-per-count stepping as X, with limit switches omitted, so both axes jog
smoothly together.  The original Z velocity-banding / limit / auto-stop logic
is preserved in a comment block inside _process_z_handwheel() and should be
restored for production.

On the RPi this runs inside a high-priority daemon thread; the HAL issues
actual STEP pulses via pigpio waveforms (hardware-timed).
"""

from __future__ import annotations

import os
import threading
import time
import logging
from typing import TYPE_CHECKING

import config as cfg
from log_setup import KV
from .state_manager import get_state

if TYPE_CHECKING:
    from hal.hardware_interface import HardwareInterface


log = logging.getLogger("core.motion")


def _debug_enabled() -> bool:
    if os.environ.get("LATHE_DEBUG_HAL", "").strip() in ("1", "true", "True"):
        return True
    return bool(getattr(cfg, "DEBUG_HAL", False))


class MotionController:
    """
    Drives Z and X servos from handwheel encoder inputs.

    Parameters
    ----------
    hw : HardwareInterface
        Hardware back-end (real or mock).
    poll_interval_us : int
        How often the motion loop wakes up (µs).  Default 500µs gives
        ample headroom for the pigpio wave generation overhead.
    """

    POLL_US = 500  # motion loop wake interval (µs)

    def __init__(self, hw: "HardwareInterface") -> None:
        self._hw = hw
        self._state = get_state()
        self._running = False
        self._thread: threading.Thread | None = None

        # Z encoder buffer state
        self._z_enc_old: int = 0
        self._z_enc_buf: float = 0.0
        self._z_last_dir: int = 0   # last direction the motor moved (anti-dither)
        self._z_rate: float = 0.0   # current paced jog step rate (steps/s)
        self._z_last_t: float = 0.0   # when the last paced step was issued

        # X encoder buffer state
        self._x_enc_old: int = 0
        self._x_enc_buf: float = 0.0
        self._x_last_dir: int = 0

        # Last logged limit-switch snapshot (for change-only debug logging)
        self._limits_log: tuple | None = None

        self._debug = _debug_enabled()
        if self._debug:
            try:
                from log_setup import setup_logging
                setup_logging()
            except Exception:
                if not logging.getLogger().handlers:
                    logging.basicConfig(level=logging.DEBUG)
            log.setLevel(logging.DEBUG)

    # ── Public API ────────────────────────────────────────────────────────────

    def start(self) -> None:
        """Start the background motion control thread."""
        self._z_enc_old = self._hw.get_z_encoder()
        self._x_enc_old = self._hw.get_x_encoder()
        self._running = True
        self._thread = threading.Thread(
            target=self._motion_loop, name="MotionControl", daemon=True
        )
        self._thread.start()
        # Try to elevate thread priority (requires root on Linux)
        try:
            os.sched_setscheduler(
                0,
                os.SCHED_FIFO,
                os.sched_param(os.sched_get_priority_max(os.SCHED_FIFO)),
            )
        except (AttributeError, PermissionError):
            pass  # Not on Linux or insufficient privileges – acceptable in testing

    def stop(self) -> None:
        """Stop the motion control thread."""
        self._running = False
        if self._thread:
            self._thread.join(timeout=1.0)

    # ── Motion loop ───────────────────────────────────────────────────────────

    def _motion_loop(self) -> None:
        while self._running:
            t_start = self._hw.micros()

            self._handwheel_cycle()

            self._check_limits()

            elapsed = self._hw.micros() - t_start
            remaining = self.POLL_US - elapsed
            if remaining > 0:
                time.sleep(remaining / 1_000_000)

    def _handwheel_cycle(self) -> None:
        st = self._state
        if (not st.estop and not st.auto_motion and not st.motion_hold
                and st.mode in (0, 1, 3, 4)):
            self._process_z_handwheel()
            self._process_x_handwheel()
        else:
            self._resync_encoders()   # drop wheel input instead of replaying it later

    def _resync_encoders(self) -> None:
        """Follow the encoders without stepping, so nothing jumps when the hold ends."""
        self._z_enc_old = self._hw.get_z_encoder()
        self._x_enc_old = self._hw.get_x_encoder()
        self._z_enc_buf = 0.0
        self._x_enc_buf = 0.0

    def _pace_z_step(self) -> None:
        """Wait so Z jog steps follow a ramp (start slow, accelerate to max)."""
        max_r = cfg.JOG_Z_MAX_RATE_SPS
        if not max_r:
            return
        now = time.perf_counter()
        dt = now - self._z_last_t
        if dt > cfg.JOG_PACE_RESTART_S or self._z_rate <= 0:
            self._z_rate = min(cfg.JOG_Z_START_RATE_SPS, max_r)
        else:
            # v += a * (time of the previous step interval = 1/v)
            self._z_rate = min(max_r, self._z_rate + cfg.JOG_Z_ACCEL_SPS2 / self._z_rate)
        target = self._z_last_t + 1.0 / self._z_rate
        if dt <= cfg.JOG_PACE_RESTART_S:
            delay = target - now
            if delay > 0.0015:
                time.sleep(delay - 0.001)
            while time.perf_counter() < target:
                pass
        self._z_last_t = time.perf_counter()

    def _jog_ratio(self, axis: str) -> float:
        """Motor steps per nominal step for handwheel jogging (clamped)."""
        if axis == "z":
            ratio, hi = self._state.jog_ratio_z, cfg.JOG_Z_RATIO_MAX
        else:
            ratio, hi = self._state.jog_ratio_x, cfg.JOG_X_RATIO_MAX
        return min(max(ratio, cfg.JOG_RATIO_MIN), hi)

    # ── Z-axis handwheel ─────────────────────────────────────────────────────

    def _process_z_handwheel(self) -> None:
        enc_new = self._hw.get_z_encoder()
        if enc_new == self._z_enc_old:
            return

        # Whole-axis limit switch (GPIO 16): while hit, the Z motor must not
        # move.  Track the encoder but emit no steps and keep the buffer empty,
        # so jogging resumes cleanly once the switch releases.
        if self._state.limit_z:
            if self._debug:
                log.debug("Z motion BLOCKED – limit_z active (enc=%d)", enc_new)
            self._z_enc_old = enc_new
            self._z_enc_buf = 0.0
            return

        if self._debug:
            log.debug("Z handwheel: enc %d -> %d (delta %+d), buf %.1f",
                      self._z_enc_old, enc_new, enc_new - self._z_enc_old,
                      self._z_enc_buf)

        zs = -1.0 if self._state.invert_z else 1.0   # handwheel direction
        self._z_enc_buf += zs * (float(enc_new) - float(self._z_enc_old))

        # Encoder counts per motor step, scaled by the operator's jog ratio.
        z_adj = cfg.Z_COUNT_ADJ_INV / self._jog_ratio("z")

        # ------------------------------------------------------------------
        # TEMPORARY (bench testing): Z uses the SAME simple ±1-per-count
        # stepping as the X axis so both axes jog smoothly together.  A simple
        # whole-axis limit block (above) IS active, but the richer Arduino-style
        # Z behaviour is preserved below and should be restored for production:
        #
        #   1. Velocity banding — pick a step BATCH size from the handwheel
        #      speed (calc_vel) so a fast spin emits many steps per cycle
        #      (fast rapid jog), while a slow spin emits single steps:
        #
        #        calc_vel = (abs(self._z_enc_buf) * cfg.Z_MAX_VEL) / cfg.Z_MAX_ENC_BUF
        #        delay_1stp = (cfg.Z_PITCH / (calc_vel * cfg.Z_MTR_CNT_PER_REV)) \
        #                     * 60.0 * 1_000_000.0
        #        delay_1stp = min(delay_1stp, 24000)
        #        if   calc_vel <= cfg.Z_VEL_LIMIT_A: step_size = max(1, round(8750 / delay_1stp + 0.5))
        #        elif calc_vel <= cfg.Z_VEL_LIMIT_B: step_size = max(1, round(4800 / delay_1stp + 0.5))
        #        elif calc_vel <= cfg.Z_VEL_LIMIT_C: step_size = max(1, round(4800 / delay_1stp + 0.5))
        #        elif calc_vel <= cfg.Z_VEL_LIMIT_D: step_size = max(1, round(3900 / delay_1stp + 0.5))
        #        else:                               step_size = max(1, round(700  / delay_1stp + 0.5))
        #        if self._z_enc_buf < 0: step_size = -step_size
        #
        #   2. Limit switches — stop before driving into an end stop:
        #        if step_size > 0 and self._state.limit_z_plus:  break
        #        if step_size < 0 and self._state.limit_z_minus: break
        #
        #   3. Z auto-stop (mem_stop_z) — clamp step_size so the axis lands
        #      exactly on the stored Z-stop position and does not overshoot.
        #
        # To re-enable, replace the simple loop below with the logic above
        # (also see git history for the full original implementation).
        # ------------------------------------------------------------------

        while abs(self._z_enc_buf) >= z_adj:
            # Limit the queued backlog so the motor stops promptly after the
            # handwheel stops (instead of running down a long step queue).
            z_cap = min(cfg.Z_MAX_ENC_BUF, max(
                cfg.JOG_MAX_BACKLOG_STEPS * z_adj, cfg.JOG_MIN_BACKLOG_COUNTS))
            if abs(self._z_enc_buf) > z_cap:
                self._z_enc_buf = z_cap if self._z_enc_buf > 0 else -z_cap

            # Simple proportional step, identical to the X axis
            step_size = 1 if self._z_enc_buf > 0 else -1

            # Anti-dither: ignore a small reversal; the buffer keeps the
            # remainder so real movement is never lost.
            if (step_size != self._z_last_dir and self._z_last_dir != 0
                    and abs(self._z_enc_buf) < cfg.JOG_Z_REVERSAL_DEADBAND_COUNTS):
                break

            # Per-direction limit checks — stop before driving into an end stop
            if step_size > 0 and self._state.limit_z_plus:
                if self._debug:
                    log.debug("Z+ step BLOCKED by limit_z_plus (buf %.1f)",
                              self._z_enc_buf)
                break
            if step_size < 0 and self._state.limit_z_minus:
                if self._debug:
                    log.debug("Z- step BLOCKED by limit_z_minus (buf %.1f)",
                              self._z_enc_buf)
                break

            self._pace_z_step()
            self._hw.z_step(step_size)
            self._state.mtr_pos_z += step_size
            self._z_last_dir = step_size

            if self._debug and cfg.DEBUG_STEP_LOG:
                log.debug("Z step %+d -> mtr_pos_z=%d",
                          step_size, self._state.mtr_pos_z)

            # Update buffer
            enc_new2 = self._hw.get_z_encoder()
            self._z_enc_buf = (
                self._z_enc_buf
                + zs * (float(enc_new2) - float(enc_new))
                - float(step_size) * z_adj
            )
            enc_new = enc_new2

        self._z_enc_old = enc_new

    # ── X-axis handwheel ─────────────────────────────────────────────────────

    def _process_x_handwheel(self) -> None:
        enc_new = self._hw.get_x_encoder()
        if enc_new == self._x_enc_old:
            return

        # Whole-axis limit switch (GPIO 8): while hit, the X motor must not
        # move.  Track the encoder but emit no steps and keep the buffer empty.
        if self._state.limit_x:
            if self._debug:
                log.debug("X motion BLOCKED – limit_x active (enc=%d)", enc_new)
            self._x_enc_old = enc_new
            self._x_enc_buf = 0.0
            return

        if self._debug:
            log.debug("X handwheel: enc %d -> %d (delta %+d), buf %.1f",
                      self._x_enc_old, enc_new, enc_new - self._x_enc_old,
                      self._x_enc_buf)

        xs = -1.0 if self._state.invert_x else 1.0   # handwheel direction
        self._x_enc_buf += xs * (float(enc_new) - float(self._x_enc_old))

        x_adj = cfg.X_COUNT_ADJ_INV / self._jog_ratio("x")

        while abs(self._x_enc_buf) >= x_adj:
            # Limit the queued backlog so the motor stops promptly.
            x_cap = max(cfg.JOG_MAX_BACKLOG_STEPS * x_adj, cfg.JOG_MIN_BACKLOG_COUNTS)
            if abs(self._x_enc_buf) > x_cap:
                self._x_enc_buf = x_cap if self._x_enc_buf > 0 else -x_cap

            # Simple proportional step for X (X is accuracy-focused, not velocity)
            step_size = 1 if self._x_enc_buf > 0 else -1

            if (step_size != self._x_last_dir and self._x_last_dir != 0
                    and abs(self._x_enc_buf) < cfg.JOG_X_REVERSAL_DEADBAND_COUNTS):
                break

            if step_size > 0 and self._state.limit_x_plus:
                if self._debug:
                    log.debug("X+ step BLOCKED by limit_x_plus (buf %.1f)",
                              self._x_enc_buf)
                break
            if step_size < 0 and self._state.limit_x_minus:
                if self._debug:
                    log.debug("X- step BLOCKED by limit_x_minus (buf %.1f)",
                              self._x_enc_buf)
                break

            self._hw.x_step(step_size)
            self._state.mtr_pos_x += step_size
            self._x_last_dir = step_size

            if self._debug and cfg.DEBUG_STEP_LOG:
                log.debug("X step %+d -> mtr_pos_x=%d",
                          step_size, self._state.mtr_pos_x)

            enc_new2 = self._hw.get_x_encoder()
            self._x_enc_buf = (
                self._x_enc_buf
                + xs * (float(enc_new2) - float(enc_new))
                - float(step_size) * x_adj
            )
            enc_new = enc_new2

        self._x_enc_old = enc_new

    # ── Limit switch polling ─────────────────────────────────────────────────

    def _check_limits(self) -> None:
        st = self._state
        # Bench-test escape hatch: with no limit switches wired, a floating / NC
        # limit pin reads as triggered and silently blocks motion.  Disabling
        # limits forces them all inactive.
        if not getattr(cfg, "LIMITS_ENABLED", True):
            st.limit_z_plus = st.limit_z_minus = False
            st.limit_x_plus = st.limit_x_minus = False
            st.limit_z = st.limit_x = False
            return

        st.limit_z_plus  = self._hw.read_limit_switch("Z", "+")
        st.limit_z_minus = self._hw.read_limit_switch("Z", "-")
        st.limit_x_plus  = self._hw.read_limit_switch("X", "+")
        st.limit_x_minus = self._hw.read_limit_switch("X", "-")

        # Whole-axis limit: a single switch per axis (Z→GPIO16, X→GPIO8) trips
        # either direction.  Motion on that axis is blocked while True.
        st.limit_z = st.limit_z_plus or st.limit_z_minus
        #st.limit_x = st.limit_x_plus or st.limit_x_minus 

        switches = (st.limit_z_plus, st.limit_z_minus, st.limit_x_plus, st.limit_x_minus)
        if switches != getattr(self, "_limit_switches", (False,) * 4):
            self._limit_switches = switches
            log.warning(KV("safety.limit", z_plus=switches[0], z_minus=switches[1], x_plus=switches[2],
                           x_minus=switches[3], z=st.mtr_pos_z, x=st.mtr_pos_x, mode=st.mode))

        if self._debug:
            snapshot = (st.limit_z, st.limit_x)
            if snapshot != self._limits_log:
                self._limits_log = snapshot
                log.debug("limits: Z=%s X=%s", st.limit_z, st.limit_x)
