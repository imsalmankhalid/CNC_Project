"""
GO TO moves (DRO screen)
========================
Safe automatic Z moves started from the DRO screen: to the Z-stop of the active
memory slot, or back to where the last half-nut feed started.  The move runs in
its own thread with a speed ramp, and stops at once on STOP, E-STOP or a limit
switch in the direction of travel (checked every few ms).  While it runs the
handwheels and the half-nut are locked out (state.auto_motion), and the DRO
screen shows the progress (state.job_*).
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

log = logging.getLogger("core.goto")

NOT_SET = 999_999
TARGETS = {"zstop": "Z \u2192 Z-STOP", "cut_start": "Z \u2192 START OF CUT"}


class PositionMover:
    CHUNK_S = 0.002     # steps per safety check ~ this long at the current speed

    def __init__(self, hw: "HardwareInterface") -> None:
        self._hw = hw
        self._state = get_state()
        self._thread: threading.Thread | None = None
        self._abort = False

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def target(self, key: str) -> int | None:
        """Z motor count of a GO TO target, or None when it is not set."""
        st = self._state
        if key == "zstop":
            stop = st.mem_stop_z[st.active_mem_z]
            return None if stop >= NOT_SET else stop
        if key == "cut_start":
            return st.cut_start_z
        raise KeyError(key)

    def blocked(self) -> str:
        """Why no move may start now ("" = free to move)."""
        st = self._state
        if st.estop:
            return "E-STOP is on"
        if self.running or st.auto_motion:
            return "a move is already running"
        if st.motion_hold:
            return "calibration is driving the motors"
        if st.mode != 0:
            return "only from the DRO screen"
        if st.halfnut_engaged:
            return "release the half-nut lever"
        return ""

    def start(self, key: str) -> str:
        """Start the GO TO move *key*; returns "" or the reason it was refused."""
        reason = self.blocked()
        target = self.target(key)
        if not reason and target is None:
            reason = "target not set"
        if not reason and target == self._state.mtr_pos_z:
            reason = "already there"
        if reason:
            log.info(KV("goto.refused", to=key, reason=reason.replace(" ", "_")))
            return reason
        self._abort = False
        self._state.auto_motion = True        # claim the axis before the thread starts
        self._thread = threading.Thread(target=self._run, args=(key, target),
                                        name="GoTo", daemon=True)
        self._thread.start()
        return ""

    def stop(self) -> None:
        self._abort = True

    def wait(self, timeout: float = 10.0) -> None:
        if self._thread:
            self._thread.join(timeout)

    # ── the move ──────────────────────────────────────────────────────────────

    def _run(self, key: str, target: int) -> None:
        st = self._state
        start = st.mtr_pos_z
        st.job_text, st.job_result = TARGETS[key], ""
        st.job_frac, st.job_eta_s = 0.0, -1.0
        result = "target"
        t0 = time.monotonic()
        try:
            result = self._move_z(target - start)
        except Exception:
            result = "error"
            log.exception("GO TO failed")
        finally:
            st.job_result = result
            st.job_text, st.job_frac, st.job_eta_s = "", -1.0, -1.0
            st.auto_motion = False
            log.info(KV("goto.done", to=key, start=start, target=target, z=st.mtr_pos_z,
                        result=result, s=round(time.monotonic() - t0, 2)))

    def _stop_reason(self, sign: int) -> str:
        st = self._state
        if self._abort:
            return "abort"
        if st.estop:
            return "estop"
        directional = st.limit_z_plus if sign > 0 else st.limit_z_minus
        if directional or (st.limit_z and not (st.limit_z_plus or st.limit_z_minus)):
            return "limit"
        return ""

    def _move_z(self, counts: int) -> str:
        st, hw = self._state, self._hw
        spm = cfg.Z_STEPS_PER_MM
        sign, total = (1 if counts > 0 else -1), abs(int(counts))
        v_max = cfg.GOTO_RATE_MM_MIN / 60.0
        v0 = min(cfg.GOTO_START_MM_MIN / 60.0, v_max)
        acc = max(cfg.GOTO_ACCEL_MM_S2, 1e-6)
        done = 0
        next_t = time.perf_counter()
        while done < total:
            reason = self._stop_reason(sign)
            if reason:
                return reason
            d_done, d_left = done / spm, (total - done) / spm
            v = min(v_max, math.sqrt(v0 * v0 + 2 * acc * d_done), math.sqrt(v0 * v0 + 2 * acc * d_left))
            n = max(1, min(total - done, round(v * spm * self.CHUNK_S)))
            wait = next_t - time.perf_counter()
            if wait > 0:
                time.sleep(wait)
            hw.z_step(sign * n)
            with st.atomic():
                st.mtr_pos_z += sign * n
            done += n
            next_t = max(next_t, time.perf_counter() - self.CHUNK_S) + n / (v * spm)
            st.job_frac = done / total
            st.job_eta_s = (total - done) / spm / max((v + v0) / 2, 1e-6)
        return "target"
