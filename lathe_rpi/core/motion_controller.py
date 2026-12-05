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

import math
import os
import threading
import time
import logging
from typing import TYPE_CHECKING

import config as cfg
from .calib_log import CalibRecorder, ZJogTrace, log_config
from .limit_guard import LimitGuard
from .state_manager import get_state

if TYPE_CHECKING:
    from hal.hardware_interface import HardwareInterface


log = logging.getLogger("core.motion")


def _debug_enabled() -> bool:
    if os.environ.get("LATHE_DEBUG_HAL", "").strip() in ("1", "true", "True"):
        return True
    return bool(getattr(cfg, "DEBUG_HAL", False))


class _HwJog:
    """Per-axis state of the hardware-timed jog follower."""

    def __init__(self, trace) -> None:
        self.target = 0.0       # motor steps the handwheel asks for
        self.cmd = 0            # motor steps queued so far
        self.rate = 0.0         # current step rate (steps/s)
        self.dir = 0            # direction of the running pulse train
        self.sched_end = 0.0    # when queued pulses finish
        self.vib = trace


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
        self._hw = hw if isinstance(hw, LimitGuard) else LimitGuard(hw)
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
        # Hardware-timed follower state, one per axis (identical for X and Z)
        self._hj = {"x": _HwJog(ZJogTrace("x")), "z": _HwJog(ZJogTrace("z"))}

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
            try:
                self._motion_pass()
            except Exception:
                # A dead motion thread freezes limits and jog; log and keep going.
                log.exception("motion loop error")
                time.sleep(0.1)

    def _motion_pass(self) -> None:
        t_start = self._hw.micros()

        self._check_limits()
        if not self._state.estop and self._state.mode in (0, 3, 4):
            self._process_z_handwheel()
            self._process_x_handwheel()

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
        self._jog("x")

    def _process_z_handwheel(self) -> None:
        self._jog("z")

    def _jog(self, ax: str) -> None:
        """Hardware-timed follower where the HAL supports it, else whole steps."""
        if getattr(self._hw, f"supports_{ax}_pulse_train", False):
            self._jog_hardware(ax)
        else:
            self._jog_axis(ax)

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
            if st.limit_blocks(ax, s) or not step(s):
                if self._debug:
                    log.debug("%s%s step BLOCKED by limit (buf %.1f)",
                              name, "+" if s > 0 else "-", buf)
                buf = 0.0                         # no catch-up once released
                break

            setattr(st, pos_attr, getattr(st, pos_attr) + s)
            if self._debug and cfg.DEBUG_STEP_LOG:
                log.debug("%s step %+d -> %s=%d", name, s, pos_attr,
                          getattr(st, pos_attr))

            enc2 = get_enc()
            buf += float(enc2) - float(enc_new) - float(s) * adj
            enc_new = enc2

        setattr(self, buf_attr, buf)
        setattr(self, old_attr, enc_new)

    # Hardware-timed jog, identical for X and Z.  Firing each encoder count's
    # steps as a burst makes the drive start/stop every count (vibration, worst
    # on Z with ~20 steps/count).  Instead the step RATE follows the handwheel.
    _SEG_S = 0.010        # queued segment length (lgpio pauses on shorter ones)
    _LOOKAHEAD_S = 0.050  # pulses queued ahead: rides out Python/GIL stalls
    _MIN_RATE_SPS = 200   # slowest rate while creeping to a stop

    def _jog_hardware(self, ax: str) -> None:
        hw, st = self._hw, self._state
        j = self._hj[ax]
        name = ax.upper()
        q_queue = getattr(hw, f"{ax}_train_queue")
        q_room = getattr(hw, f"{ax}_train_room")
        q_busy = getattr(hw, f"{ax}_train_busy")
        q_abort = getattr(hw, f"{ax}_train_abort")
        pos_attr, old_attr = f"mtr_pos_{ax}", f"_{ax}_enc_old"

        now = time.perf_counter()
        enc = (hw.get_x_encoder if ax == "x" else hw.get_z_encoder)()
        d_enc = enc - getattr(self, old_attr)
        setattr(self, old_attr, enc)

        if ax == "z" and st.halfnut_feeding:   # the half-nut feed owns Z
            j.target = float(j.cmd)
            j.rate, j.dir = 0.0, 0
            return
        if j.dir and st.limit_blocks(ax, j.dir):
            q_abort()
            # Pulses still queued were discarded: take them off the DRO.
            unsent = round(max(0.0, j.sched_end - now) * j.rate)
            j.cmd -= j.dir * unsent
            setattr(st, pos_attr, getattr(st, pos_attr) - j.dir * unsent)
            j.target = float(j.cmd)
            j.rate, j.dir = 0.0, 0
            j.sched_end = now
            return

        spc = self._jog_ratio(ax) / getattr(cfg, f"{name}_COUNT_ADJ_INV")  # steps/count
        j.target += d_enc * spc
        owed = j.target - j.cmd
        cap = cfg.JOG_MAX_BACKLOG_REVS * getattr(cfg, f"{name}_ENC_CNT_PER_REV") * spc
        if abs(owed) > cap:               # turning faster than the motor can go
            j.vib.dropped(abs(owed) - cap)
            j.target = j.cmd + (cap if owed > 0 else -cap)
            owed = j.target - j.cmd
        j.vib.tick(now, enc, owed, spc)

        busy = q_busy()
        if abs(owed) < 1:
            if not busy and now >= j.sched_end:
                if j.dir:
                    j.vib.stopped(j.rate)
                j.rate, j.dir = 0.0, 0
            return
        if j.sched_end - now > self._LOOKAHEAD_S:
            return                        # enough pulses already queued

        direction = 1 if owed > 0 else -1
        reversed_ = bool(j.dir and direction != j.dir)
        if reversed_:
            if busy:
                return                    # reverse only once the train is idle
            j.vib.stopped(j.rate)
            j.rate = 0.0
        if st.limit_blocks(ax, direction):
            j.target = float(j.cmd)
            return

        # Rate follows how much is owed (smooth catch-up), accel/speed limited,
        # and slow enough to run this segment and still stop within *owed*.
        a, seg = cfg.STEP_ACCEL_SPS2, self._SEG_S
        v_stop = a * (math.sqrt(seg * seg + 2.0 * abs(owed) / a) - seg)
        want = min(abs(owed) / cfg.JOG_SMOOTH_S, v_stop, cfg.MAX_STEP_RATE_SPS)
        max_up = j.rate + a * seg
        max_dn = j.rate - a * seg
        rate = max(self._MIN_RATE_SPS, min(max_up, max(max_dn, want)))
        rate = min(rate, cfg.MAX_STEP_RATE_SPS)
        count = min(int(abs(owed)), max(1, round(rate * seg)))
        period_us = max(2 * int(cfg.STEP_PULSE_US), round(1e6 / rate))
        if q_room() <= 0 or not q_queue(count, period_us, direction > 0):
            return
        starved = now - j.sched_end if j.dir and not reversed_ else 0.0
        j.vib.queued(count, rate, starved, reversed_)
        j.sched_end = max(j.sched_end, now) + count * period_us * 1e-6
        j.cmd += direction * count
        setattr(st, pos_attr, getattr(st, pos_attr) + direction * count)
        j.rate, j.dir = rate, direction

    # ── Limit switch polling ─────────────────────────────────────────────────

    def _check_limits(self) -> None:
        st = self._state
        # Bench-test escape hatch: LIMITS_ENABLED=False forces all limits inactive.
        self._hw.update()

        if self._debug:
            snapshot = (st.limit_z, st.limit_x)
            if snapshot != self._limits_log:
                self._limits_log = snapshot
                log.debug("limits: Z=%s X=%s", st.limit_z, st.limit_x)
