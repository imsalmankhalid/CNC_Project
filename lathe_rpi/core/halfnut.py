"""
Electronic Half-Nut Feed
========================
Drives the Z axis (+ or -, chosen on the UI) at a constant mm/min feed rate
(set by the potentiometer) when the half-nut lever switch is engaged, and stops automatically when the
optional Z-stop position is reached.

Ported from:  30_HalfNut.ino  (zMotorFeed)

Key differences from Arduino version
--------------------------------------
* A dedicated thread is launched instead of a blocking while-loop, so the UI
  and spindle monitoring remain responsive during a feed pass.
* Step timing is scheduled against time.perf_counter() (sleep + short spin)
  instead of delayMicroseconds.
* After the feed, encoder write-back still resets virtual position tracking.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from typing import TYPE_CHECKING

import config as cfg
from log_setup import KV
from .state_manager import get_state

if TYPE_CHECKING:
    from hal.hardware_interface import HardwareInterface

log = logging.getLogger("core.halfnut")


class HalfNutController:
    """Manages electronic feed triggered by the half-nut lever."""

    # Hardware pulse-train feed: how far ahead to queue, and segment length (s)
    _LOOKAHEAD_S = 0.008
    _SEGMENT_S = 0.002

    def __init__(self, hw: "HardwareInterface") -> None:
        self._hw = hw
        self._state = get_state()
        self._running = False
        self._feed_thread: threading.Thread | None = None
        self._prev_lever: bool = False
        self._armed: bool = False   # lever must be seen released once first

    # ── Public API ────────────────────────────────────────────────────────────

    @property
    def is_feeding(self) -> bool:
        return self._running

    def poll(self) -> None:
        """
        Call this regularly (e.g. every 10 ms from the main loop).
        Detects lever engagement edge and starts/stops the feed thread.
        """
        current = self._hw.read_halfnut()
        self._state.halfnut_engaged = current

        # Other modes own the Z axis; tracking the lever avoids a feed on return.
        if self._state.mode != 0 or self._state.auto_motion:
            self._prev_lever = current
            return

        if not current:
            self._prev_lever = False
            self._armed = True
            return

        if not self._armed:
            return  # engaged at start-up: wait for a release before arming

        # Rising edge: lever just engaged
        if current and not self._prev_lever:
            time.sleep(0.05)  # 50 ms debounce
            if self._hw.read_halfnut():  # still engaged after debounce
                self._prev_lever = True
                self._start_feed()

    def stop_feed(self) -> None:
        """Forcibly abort an in-progress feed (e.g. operator releases lever)."""
        self._running = False

    # ── Feed thread ───────────────────────────────────────────────────────────

    def _start_feed(self) -> None:
        if self._feed_thread and self._feed_thread.is_alive():
            return  # already running
        self._running = True
        self._feed_thread = threading.Thread(
            target=self._feed_loop, name="HalfNutFeed", daemon=True
        )
        self._feed_thread.start()

    def _feed_loop(self) -> None:
        # The handwheel must not step Z mid-feed: the feed overwrites mtr_pos_z at the end.
        self._state.auto_motion = True
        try:
            self._feed()
        finally:
            st = self._state
            st.job_text, st.job_frac, st.job_eta_s = "", -1.0, -1.0
            self._state.auto_motion = False
            self._running = False

    def _report(self, moved: int, move_dist: int, feed_mm: float, to_stop: bool) -> None:
        """Progress of the running feed for the DRO screen."""
        st = self._state
        if to_stop and move_dist > 0:
            st.job_frac = min(1.0, moved / move_dist)
            st.job_eta_s = (move_dist - moved) / cfg.Z_STEPS_PER_MM / max(feed_mm, 1e-6) * 60.0
        else:
            st.job_frac = st.job_eta_s = -1.0

    def _feed(self) -> None:
        """
        Mirror of Arduino zMotorFeed() while loop.
        Runs until lever released, stop position reached, limit triggered or E-STOP.
        """
        state = self._state
        t0 = time.monotonic()
        feed_mm = state.feed_rate_mm      # mm/min – snapshot at engage time

        # --- Snapshot positions for encoder reset after feed ---
        temp_mtr_z = state.mtr_pos_z
        temp_enc_z = self._hw.get_z_encoder()
        temp_enc_x = self._hw.get_x_encoder()

        # --- Direction (snapshot at engage time) and how far to move ---
        direction = -1 if state.halfnut_dir < 0 else 1
        mem_stop = state.mem_stop_z[state.active_mem_z]
        ahead = (mem_stop - temp_mtr_z) * direction   # counts to the stop, if ahead
        if mem_stop < 999_999 and ahead > 0:
            move_dist = ahead
        else:
            move_dist = cfg.Z_MAX_MTR_CNT
        self._to_stop = mem_stop < 999_999 and ahead > 0
        state.cut_start_z = temp_mtr_z
        state.job_result = ""
        state.job_text = "FEED \u2192 Z-STOP" if self._to_stop else "HALF-NUT FEED"
        self._report(0, move_dist, feed_mm, self._to_stop)

        if getattr(self._hw, "supports_z_pulse_train", False):
            actual_moved = self._run_pulse_train(
                feed_mm, temp_mtr_z, move_dist, direction)
        else:
            actual_moved = self._run_software(
                feed_mm, temp_mtr_z, move_dist, direction,
                mem_stop if ahead > 0 else 999_999)

        # --- Encoder reset (same as Arduino post-feed housekeeping) ---
        self._hw.set_z_encoder(temp_enc_z)
        self._hw.set_x_encoder(temp_enc_x)
        with state.atomic():
            state.mtr_pos_z = temp_mtr_z + direction * actual_moved

        dt = time.monotonic() - t0
        if state.estop:
            stop = "estop"
        elif self._limit_hit(direction > 0):
            stop = "limit"
        elif actual_moved >= move_dist:
            stop = "target"
        elif not self._hw.read_halfnut():
            stop = "lever"
        else:
            stop = "abort"
        state.job_result = stop
        log.info(KV("halfnut.feed", feed_set=feed_mm, target=move_dist, moved=actual_moved,
                     s=dt, stop=stop,
                     feed=actual_moved / cfg.Z_STEPS_PER_MM / dt * 60.0 if dt else 0.0))

    def _limit_hit(self, forward: bool) -> bool:
        """A limit in the direction of travel, or a whole-axis flag with no direction info."""
        st = self._state
        if st.limit_z_plus if forward else st.limit_z_minus:
            return True
        return st.limit_z and not (st.limit_z_plus or st.limit_z_minus)

    # ── Step generators ───────────────────────────────────────────────────────

    def _run_pulse_train(self, feed_mm: float, base_z: int, move_dist: int,
                         direction: int = 1) -> int:
        """
        Hardware-timed feed: short segments of evenly spaced STEP pulses are
        queued a few ms ahead and clocked by the HAL, so the step rate is not
        disturbed by Python/GIL stalls (which made the motor buzz at high feed).
        Returns the number of steps actually sent.
        """
        hw, state = self._hw, self._state
        z_pitch, mtr_cnt = cfg.Z_PITCH, cfg.Z_MTR_CNT_PER_REV
        forward = direction > 0
        start_mm = min(feed_mm, cfg.HALFNUT_START_FEED_MM)
        accel = max(cfg.HALFNUT_ACCEL_MM_MIN_PER_S, 1e-6)

        queued = 0          # steps handed to the HAL
        ramp_t = 0.0        # ramp time covered by queued segments (s)
        sched_end = time.perf_counter()   # when queued pulses finish
        last_period_s = 1.0
        aborted = False

        def sent_estimate(now: float) -> int:
            ahead = max(0.0, sched_end - now)
            return max(0, queued - math.ceil(ahead / last_period_s))

        while self._running:
            if not hw.read_halfnut():
                break
            if state.estop or self._limit_hit(forward):
                hw.z_train_abort()
                aborted = True
                break

            now = time.perf_counter()
            while (queued < move_dist and sched_end - now < self._LOOKAHEAD_S
                   and hw.z_train_room() > 0):
                v = min(feed_mm, start_mm + accel * ramp_t)
                period_us = max(1, round(60e6 * z_pitch / (v * mtr_cnt)))
                count = max(1, round(self._SEGMENT_S * 1e6 / period_us))
                count = min(count, move_dist - queued)
                if not hw.z_train_queue(count, period_us, forward):
                    break
                seg_s = count * period_us * 1e-6
                sched_end = max(sched_end, now) + seg_s
                last_period_s = period_us * 1e-6
                ramp_t += seg_s
                queued += count

            state.mtr_pos_z = base_z + direction * sent_estimate(now)
            self._report(sent_estimate(now), move_dist, feed_mm, getattr(self, "_to_stop", False))

            if queued >= move_dist and not hw.z_train_busy():
                break
            time.sleep(0.001)

        if aborted:
            return sent_estimate(time.perf_counter())

        # Let already-queued pulses finish (a few ms) so the count is exact.
        deadline = time.perf_counter() + 1.0
        while hw.z_train_busy() and time.perf_counter() < deadline:
            time.sleep(0.001)
        if hw.z_train_busy():
            hw.z_train_abort()
            return sent_estimate(time.perf_counter())
        return queued

    def _run_software(self, feed_mm: float, base_z: int, move_dist: int,
                      direction: int, mem_stop: int) -> int:
        """Python-timed feed for HALs without hardware pulse trains."""
        state = self._state
        z_pitch, mtr_cnt = cfg.Z_PITCH, cfg.Z_MTR_CNT_PER_REV

        # 1 step at a time for even spacing (smooth, quiet); batching only if
        # the required rate would exceed HALFNUT_MAX_STEP_RATE.
        target_sps = feed_mm / z_pitch * mtr_cnt / 60.0
        step_size = max(1, math.ceil(target_sps / cfg.HALFNUT_MAX_STEP_RATE))
        start_mm = min(feed_mm, cfg.HALFNUT_START_FEED_MM)
        accel = max(cfg.HALFNUT_ACCEL_MM_MIN_PER_S, 1e-6)
        t_start = time.perf_counter()

        def period_for(v_mm: float) -> float:
            return 60.0 * z_pitch * step_size / (v_mm * mtr_cnt)

        # Pre-step remainder (so we land exactly on the stop count)
        pre_step = 0
        if step_size > 1 and mem_stop < 999_999 and (mem_stop - base_z) * direction > 0:
            pre_step = round(
                ((abs(base_z - mem_stop) / step_size)
                 - int(abs(base_z - mem_stop) / step_size))
                * step_size
            )

        actual_moved = 0
        next_t = t_start + period_for(start_mm)

        while self._running:
            if not self._hw.read_halfnut():
                break
            if state.estop or self._limit_hit(direction > 0):
                break

            # Wait for the next scheduled step time (sleep, then spin the tail)
            now = time.perf_counter()
            if next_t - now > 0.002:
                time.sleep(next_t - now - 0.001)
            while time.perf_counter() < next_t:
                pass
            # Ramp the speed up to the target (steady rate once reached)
            v_now = min(feed_mm, start_mm + accel * (time.perf_counter() - t_start))
            period_s = period_for(v_now)
            next_t += period_s
            if time.perf_counter() - next_t > 10 * period_s:
                next_t = time.perf_counter()  # fell far behind: resync, don't burst

            if pre_step > 0:
                self._hw.z_step(direction * pre_step)
                actual_moved += pre_step
                pre_step = 0
            else:
                self._hw.z_step(direction * step_size)
                actual_moved += step_size

            # Keep the DRO moving during the feed
            state.mtr_pos_z = base_z + direction * actual_moved
            self._report(actual_moved, move_dist, feed_mm, getattr(self, "_to_stop", False))

            if actual_moved >= move_dist:
                break

        return actual_moved
