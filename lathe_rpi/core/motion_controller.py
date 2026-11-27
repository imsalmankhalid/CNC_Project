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
from .calib_log import CalibRecorder, log_config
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

        # Per-axis encoder state (identical for X and Z)
        self._x_enc_old: int = 0
        self._x_enc_buf: float = 0.0
        self._z_enc_old: int = 0
        self._z_enc_buf: float = 0.0
        self._calib = CalibRecorder(hw, self._state)

        # Z hardware-timed follower state (Pi 5 pulse train)
        self._zs_target: float = 0.0      # motor steps the handwheel asks for
        self._zs_cmd: int = 0             # motor steps queued so far
        self._zs_rate: float = 0.0        # current step rate (steps/s)
        self._zs_dir: int = 0             # direction of the running pulse train
        self._zs_sched_end: float = 0.0   # when queued pulses finish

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
        log_config()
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

            if not self._state.estop and self._state.mode in (0, 3, 4):
                self._process_z_handwheel()
                self._process_x_handwheel()

            self._check_limits()
            self._calib.tick()

            elapsed = self._hw.micros() - t_start
            remaining = self.POLL_US - elapsed
            if remaining > 0:
                time.sleep(remaining / 1_000_000)

    def _jog_ratio(self, axis: str) -> float:
        """Jog gear ratio for 'x' or 'z' (clamped to the configured range)."""
        ratio = self._state.jog_ratio_z if axis == "z" else self._state.jog_ratio_x
        return min(max(ratio, cfg.JOG_RATIO_MIN), cfg.JOG_RATIO_MAX)

    # ── Handwheel jog (X and Z share one routine) ────────────────────────────

    def _process_x_handwheel(self) -> None:
        self._jog_axis("x")

    def _process_z_handwheel(self) -> None:
        if getattr(self._hw, "supports_z_pulse_train", False):
            self._jog_z_hardware()
        else:
            self._jog_axis("z")

    def _jog_axis(self, ax: str) -> None:
        """
        Follow the handwheel with whole motor steps: the encoder counts are
        converted to motor steps (calibrated ratio x jog ratio) and the
        fractional remainder is kept in a buffer.  Identical for X and Z.
        """
        hw, st = self._hw, self._state
        get_enc = hw.get_x_encoder if ax == "x" else hw.get_z_encoder
        step = hw.x_step if ax == "x" else hw.z_step
        old_attr, buf_attr = f"_{ax}_enc_old", f"_{ax}_enc_buf"
        pos_attr = f"mtr_pos_{ax}"
        name = ax.upper()

        enc_new = get_enc()
        enc_old = getattr(self, old_attr)
        if enc_new == enc_old:
            return

        # Whole-axis limit switch: while hit, the motor must not move.  Track
        # the encoder but emit no steps, so jogging resumes cleanly afterwards.
        if getattr(st, f"limit_{ax}"):
            if self._debug:
                log.debug("%s motion BLOCKED – limit active (enc=%d)", name, enc_new)
            setattr(self, old_attr, enc_new)
            setattr(self, buf_attr, 0.0)
            return

        buf = getattr(self, buf_attr)
        if self._debug:
            log.debug("%s handwheel: enc %d -> %d (delta %+d), buf %.1f",
                      name, enc_old, enc_new, enc_new - enc_old, buf)
        buf += float(enc_new) - float(enc_old)

        # Encoder counts per motor step, scaled by the operator's jog ratio.
        adj = getattr(cfg, f"{name}_COUNT_ADJ_INV") / self._jog_ratio(ax)
        cap = cfg.JOG_MAX_BACKLOG_REVS * getattr(cfg, f"{name}_ENC_CNT_PER_REV")

        while abs(buf) >= adj:
            buf = max(-cap, min(cap, buf))        # motor never owes > cap counts
            s = 1 if buf > 0 else -1
            if (s > 0 and getattr(st, f"limit_{ax}_plus")) or (
                    s < 0 and getattr(st, f"limit_{ax}_minus")):
                if self._debug:
                    log.debug("%s%s step BLOCKED by limit (buf %.1f)",
                              name, "+" if s > 0 else "-", buf)
                break

            step(s)
            setattr(st, pos_attr, getattr(st, pos_attr) + s)
            if self._debug and cfg.DEBUG_STEP_LOG:
                log.debug("%s step %+d -> %s=%d", name, s, pos_attr,
                          getattr(st, pos_attr))

            enc2 = get_enc()
            buf += float(enc2) - float(enc_new) - float(s) * adj
            enc_new = enc2

        setattr(self, buf_attr, buf)
        setattr(self, old_attr, enc_new)

    # Z hardware-timed jog.  Z needs ~50 motor steps per encoder count, so
    # firing them as a burst per count made the drive start/stop ~35x per
    # second (vibration).  Instead the step RATE follows the handwheel smoothly.
    _SEG_S = 0.010        # queued segment length (lgpio pauses on shorter ones)
    _LOOKAHEAD_S = 0.025  # pulses queued ahead of time
    _MIN_RATE_SPS = 200   # slowest rate while creeping to a stop

    def _jog_z_hardware(self) -> None:
        hw, st = self._hw, self._state
        now = time.perf_counter()
        enc = hw.get_z_encoder()
        d_enc = enc - self._z_enc_old
        self._z_enc_old = enc

        if st.halfnut_feeding:            # the half-nut feed owns the motor
            self._zs_target = float(self._zs_cmd)
            self._zs_rate, self._zs_dir = 0.0, 0
            return
        if st.limit_z:
            if self._zs_dir and hw.z_train_busy():
                hw.z_train_abort()
            self._zs_target = float(self._zs_cmd)
            self._zs_rate, self._zs_dir = 0.0, 0
            self._zs_sched_end = now
            return

        spc = self._jog_ratio("z") / cfg.Z_COUNT_ADJ_INV      # steps per count
        self._zs_target += d_enc * spc
        owed = self._zs_target - self._zs_cmd
        cap = cfg.JOG_MAX_BACKLOG_REVS * cfg.Z_ENC_CNT_PER_REV * spc
        if abs(owed) > cap:               # turning faster than the motor can go
            self._zs_target = self._zs_cmd + (cap if owed > 0 else -cap)
            owed = self._zs_target - self._zs_cmd

        busy = hw.z_train_busy()
        if abs(owed) < 1:
            if not busy and now >= self._zs_sched_end:
                self._zs_rate, self._zs_dir = 0.0, 0
            return
        if self._zs_sched_end - now > self._LOOKAHEAD_S:
            return                        # enough pulses already queued

        direction = 1 if owed > 0 else -1
        if self._zs_dir and direction != self._zs_dir:
            if busy:
                return                    # reverse only once the train is idle
            self._zs_rate = 0.0
        if (direction > 0 and st.limit_z_plus) or (direction < 0 and st.limit_z_minus):
            self._zs_target = float(self._zs_cmd)
            return

        # Rate follows how much is owed (smooth catch-up), accel/speed limited.
        want = min(abs(owed) / cfg.JOG_SMOOTH_S, cfg.MAX_STEP_RATE_SPS)
        max_up = self._zs_rate + cfg.STEP_ACCEL_SPS2 * self._SEG_S
        max_dn = self._zs_rate - cfg.STEP_ACCEL_SPS2 * self._SEG_S
        rate = max(self._MIN_RATE_SPS, min(max_up, max(max_dn, want)))
        rate = min(rate, cfg.MAX_STEP_RATE_SPS)
        count = min(int(abs(owed)), max(1, round(rate * self._SEG_S)))
        period_us = max(2 * int(cfg.STEP_PULSE_US), round(1e6 / rate))
        if hw.z_train_room() <= 0 or not hw.z_train_queue(count, period_us,
                                                         direction > 0):
            return
        self._zs_sched_end = max(self._zs_sched_end, now) + count * period_us * 1e-6
        self._zs_cmd += direction * count
        st.mtr_pos_z += direction * count
        self._zs_rate, self._zs_dir = rate, direction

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

        if self._debug:
            snapshot = (st.limit_z, st.limit_x)
            if snapshot != self._limits_log:
                self._limits_log = snapshot
                log.debug("limits: Z=%s X=%s", st.limit_z, st.limit_x)
