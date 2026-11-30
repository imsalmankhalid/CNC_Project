"""
Motion Controller
=================
Real-time Z and X axis handwheel → servo motion.

Ported from:  20_HandWh_Z.ino  and  21_HandWh_X.ino

Every loop cycle (~0.5 ms), for each axis:
  1. Read the encoder; new wheel counts (scaled by the jog ratio) move the
     axis' target position.  Small reversals wait in a deadband (anti-dither).
  2. A critically damped filter (JOG_*_SMOOTH_S) moves a smooth position
     towards the target within JOG_*_MAX_RATE_SPS / JOG_*_ACCEL_SPS2.
  3. The whole steps the smooth position has passed are sent to the drive.

Z needs ~50 motor steps per wheel count, so sending each count at once gives
a burst-then-stop step stream at the count rate (10-100 Hz) that makes the
servo vibrate; the filter spreads them evenly instead.  Both axes are served
every cycle, so turning one wheel never stalls the other.

Z auto-stop (mem_stop_z) from the Arduino version is not ported yet.
"""

from __future__ import annotations

import math
import os
import sys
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


class _Follower:
    """Handwheel -> motor steps for one axis (positions in motor steps)."""

    SUBSTEP_S = 0.0005

    def __init__(self, axis: str) -> None:
        self.axis = axis
        self.enc_old = 0
        self.enc_buf = 0.0     # wheel counts held back by the reversal deadband
        self.last_dir = 0
        self.emitted = 0       # whole steps sent so far
        self.target = self.pos = self.vel = 0.0
        self.t: float | None = None

    def halt(self) -> None:
        """Drop pending motion: stop where the motor is now."""
        self.target = self.pos = float(self.emitted)
        self.vel = 0.0

    def advance(self, now: float, smooth_s: float, vmax: float, amax: float) -> int:
        """Run the filter up to *now*; return the signed whole steps now due."""
        dt = 0.0 if self.t is None else min(max(now - self.t, 0.0), 0.05)
        self.t = now
        if smooth_s <= 0 or vmax <= 0:
            self.pos, self.vel = self.target, 0.0
        elif dt > 0:
            w = 1.0 / smooth_s
            n = max(1, math.ceil(dt / self.SUBSTEP_S))
            h = dt / n
            for _ in range(n):
                err = self.target - self.pos
                acc = max(-amax, min(amax, w * w * err - 2.0 * w * self.vel))
                v = self.vel + acc * h
                if v * err > 0:   # arrive no faster than amax can stop
                    v = math.copysign(min(abs(v), math.sqrt(2.0 * amax * abs(err))), v)
                v = max(-vmax, min(vmax, v))
                self.pos += v * h
                self.vel = v
                if (self.target - self.pos) * err < 0:
                    self.pos, self.vel = self.target, 0.0
            if abs(self.target - self.pos) < 1e-3 and abs(self.vel) < 1.0:
                self.pos, self.vel = self.target, 0.0
        return int(self.pos - self.emitted)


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

        self._z = _Follower("z")
        self._x = _Follower("x")
        self._clock = time.perf_counter
        self._drives_on = True          # HAL enables both drives at initialise()
        self._drives_ready_at = 0.0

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

    # Encoder bookkeeping, kept as attributes for the tests and calibration tool.
    _z_enc_old = property(lambda s: s._z.enc_old, lambda s, v: setattr(s._z, "enc_old", v))
    _x_enc_old = property(lambda s: s._x.enc_old, lambda s, v: setattr(s._x, "enc_old", v))
    _z_enc_buf = property(lambda s: s._z.enc_buf)
    _x_enc_buf = property(lambda s: s._x.enc_buf)

    # ── Public API ────────────────────────────────────────────────────────────

    def start(self) -> None:
        """Start the background motion control thread."""
        self._resync_encoders()
        # Python hands the GIL over only every 5 ms by default; the UI thread
        # would otherwise hold up the step stream that long.
        sys.setswitchinterval(cfg.MOTION_SWITCH_INTERVAL_S)
        self._running = True
        self._thread = threading.Thread(
            target=self._motion_loop, name="MotionControl", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        """Stop the motion control thread."""
        self._running = False
        if self._thread:
            self._thread.join(timeout=1.0)

    # ── Motion loop ───────────────────────────────────────────────────────────

    def _motion_loop(self) -> None:
        # Real-time priority for this thread only (Linux, needs root).
        try:
            os.sched_setscheduler(
                0, os.SCHED_FIFO,
                os.sched_param(os.sched_get_priority_max(os.SCHED_FIFO)),
            )
        except (AttributeError, OSError):
            pass
        while self._running:
            t_start = self._hw.micros()

            self._check_estop()

            self._handwheel_cycle()

            self._check_limits()

            elapsed = self._hw.micros() - t_start
            remaining = self.POLL_US - elapsed
            if remaining > 0:
                time.sleep(remaining / 1_000_000)

    def _check_estop(self) -> None:
        """E-STOP acts on the drives: ENABLE off while it is set, back on at RESET."""
        st, hw = self._state, self._hw
        if hw.read_estop_input() and not st.estop:
            st.estop = True    # latched: the switch must be released AND reset on screen
            log.warning(KV("safety.estop", on=True, source="switch", z=st.mtr_pos_z, x=st.mtr_pos_x))
        if not cfg.ESTOP_DISABLES_DRIVES:
            return
        if st.estop and self._drives_on:
            hw.enable_z_motor(False)
            hw.enable_x_motor(False)
            if getattr(hw, "supports_z_pulse_train", False):
                hw.z_train_abort()
            self._drives_on = False
            log.warning(KV("safety.drives", enabled=False, z=st.mtr_pos_z, x=st.mtr_pos_x))
        elif not st.estop and not self._drives_on:
            hw.enable_z_motor(True)
            hw.enable_x_motor(True)
            self._drives_on = True
            self._drives_ready_at = self._clock() + cfg.DRIVE_ENABLE_SETTLE_S
            log.warning(KV("safety.drives", enabled=True, z=st.mtr_pos_z, x=st.mtr_pos_x))

    @property
    def drives_ready(self) -> bool:
        return self._drives_on and self._clock() >= self._drives_ready_at

    def _handwheel_cycle(self) -> None:
        st = self._state
        if (not st.estop and not st.auto_motion and not st.motion_hold
                and st.mode in (0, 1, 3, 4) and self.drives_ready):
            self._process_z_handwheel()
            self._process_x_handwheel()
        else:
            self._resync_encoders()   # drop wheel input instead of replaying it later

    def _resync_encoders(self) -> None:
        """Follow the encoders without stepping, so nothing jumps when the hold ends."""
        for f, enc in ((self._z, self._hw.get_z_encoder()), (self._x, self._hw.get_x_encoder())):
            f.enc_old = enc
            f.enc_buf = 0.0
            f.halt()
            f.t = None

    def _jog_ratio(self, axis: str) -> float:
        """Motor steps per nominal step for handwheel jogging (clamped)."""
        if axis == "z":
            ratio, hi = self._state.jog_ratio_z, cfg.JOG_Z_RATIO_MAX
        else:
            ratio, hi = self._state.jog_ratio_x, cfg.JOG_X_RATIO_MAX
        return min(max(ratio, cfg.JOG_RATIO_MIN), hi)

    # ── Z-axis handwheel ─────────────────────────────────────────────────────

    def _process_z_handwheel(self) -> None:
        self._follow(self._z)

    def _process_x_handwheel(self) -> None:
        self._follow(self._x)

    def _backlog_cap_steps(self, ax: str, steps_per_count: float, smooth_s: float, vmax: float) -> float:
        """Most motor steps allowed behind the wheel, so the axis stops promptly."""
        adj = 1.0 / steps_per_count
        counts = max(cfg.JOG_MAX_BACKLOG_STEPS * adj, cfg.JOG_MIN_BACKLOG_COUNTS)
        if ax == "z":
            counts = min(cfg.Z_MAX_ENC_BUF, counts)
        cap = counts * steps_per_count
        if smooth_s > 0 and vmax > 0:
            cap = max(cap, 2.5 * smooth_s * vmax)   # the filter's own lag at full speed
        return cap

    def _follow(self, f: _Follower) -> None:
        st, ax = self._state, f.axis
        AX = ax.upper()
        enc_new = self._hw.get_z_encoder() if ax == "z" else self._hw.get_x_encoder()
        delta = enc_new - f.enc_old
        f.enc_old = enc_new

        # Whole-axis limit switch: track the encoder, never step, drop pending motion.
        if getattr(st, f"limit_{ax}"):
            if delta and self._debug:
                log.debug("%s motion BLOCKED – limit_%s active (enc=%d)", AX, ax, enc_new)
            f.enc_buf = 0.0
            f.halt()
            return

        if delta:
            if self._debug:
                log.debug("%s handwheel: enc %d -> %d (delta %+d), buf %.1f",
                          AX, enc_new - delta, enc_new, delta, f.enc_buf)
            f.enc_buf += -delta if getattr(st, f"invert_{ax}") else delta

        steps_per_count = self._jog_ratio(ax) / getattr(cfg, f"{AX}_COUNT_ADJ_INV")
        if f.enc_buf:
            d = 1 if f.enc_buf > 0 else -1
            # Anti-dither: a small reversal waits until it is a real move.
            if (d == f.last_dir or f.last_dir == 0
                    or abs(f.enc_buf) >= getattr(cfg, f"JOG_{AX}_REVERSAL_DEADBAND_COUNTS")):
                f.target += f.enc_buf * steps_per_count
                f.enc_buf = 0.0
                f.last_dir = d

        smooth = getattr(cfg, f"JOG_{AX}_SMOOTH_S")
        vmax = getattr(cfg, f"JOG_{AX}_MAX_RATE_SPS")
        cap = self._backlog_cap_steps(ax, steps_per_count, smooth, vmax)
        lag = f.target - f.pos
        if abs(lag) > cap:
            f.target = f.pos + math.copysign(cap, lag)

        due = f.advance(self._clock(), smooth, vmax, getattr(cfg, f"JOG_{AX}_ACCEL_SPS2"))
        if not due:
            return
        side = "plus" if due > 0 else "minus"
        if getattr(st, f"limit_{ax}_{side}"):
            if self._debug:
                log.debug("%s%s step BLOCKED by limit_%s_%s (pending %.1f)",
                          AX, "+" if due > 0 else "-", ax, side, f.target - f.pos)
            f.halt()
            return

        (self._hw.z_step if ax == "z" else self._hw.x_step)(due)
        f.emitted += due
        pos = getattr(st, f"mtr_pos_{ax}") + due
        setattr(st, f"mtr_pos_{ax}", pos)
        if self._debug and cfg.DEBUG_STEP_LOG:
            log.debug("%s step %+d -> mtr_pos_%s=%d", AX, due, ax, pos)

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
