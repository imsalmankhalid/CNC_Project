"""
Base Mode
=========
Abstract base class for all lathe operating modes.  Each mode owns its
state machine and communicates with the UI through MachineState and Qt signals.
"""

from __future__ import annotations
import abc
import logging
import time
from contextlib import contextmanager
from typing import TYPE_CHECKING

from core.state_manager import get_state
from log_setup import KV

if TYPE_CHECKING:
    from hal.hardware_interface import HardwareInterface

log = logging.getLogger("modes")


class MotionFault(Exception):
    """Automatic motion stopped (abort, E-stop or limit switch)."""


class BaseMode(abc.ABC):
    """Abstract lathe mode."""

    # Counts per HAL call between safety checks (~5 ms at the Pi 5 step rate).
    MOVE_CHUNK = 50

    def __init__(self, hw: "HardwareInterface") -> None:
        self._hw = hw
        self._state = get_state()
        self._active = False
        self._abort = False
        self.fault: str = ""   # reason the last automatic move stopped, for the UI

    # ── Automatic motion helpers ─────────────────────────────────────────────────────────

    def _check_safe(self, axis: str) -> None:
        st = self._state
        if self._abort:
            raise MotionFault("aborted")
        if st.estop:
            raise MotionFault("E-STOP")
        if st.limit_z if axis == "Z" else st.limit_x:
            raise MotionFault(f"{axis} limit switch")

    def _step(self, axis: str, counts: int) -> None:
        """Issue one HAL step batch and track the position."""
        st = self._state
        if axis == "Z":
            self._hw.z_step(counts)
            with st.atomic():
                st.mtr_pos_z += counts
        else:
            self._hw.x_step(counts)
            with st.atomic():
                st.mtr_pos_x += counts

    def _move(self, axis: str, counts: int) -> None:
        """Relative move in chunks, checking abort/E-stop/limits between chunks."""
        sign = 1 if counts > 0 else -1
        remaining = abs(int(counts))
        while remaining:
            self._check_safe(axis)
            n = min(remaining, self.MOVE_CHUNK)
            self._step(axis, sign * n)
            remaining -= n

    def _move_to(self, axis: str, target: float) -> None:
        current = self._state.mtr_pos_z if axis == "Z" else self._state.mtr_pos_x
        self._move(axis, int(round(target)) - current)

    @staticmethod
    def _pace(t0: float, dist_mm: float, feed_mm_min: float) -> None:
        """Sleep until dist_mm is due at the feed rate; HAL and loop time are absorbed, not added."""
        wait = t0 + dist_mm / feed_mm_min * 60.0 - time.monotonic()
        if wait > 0:
            time.sleep(wait)

    @contextmanager
    def _auto_motion(self):
        """Lock out handwheel/half-nut and turn a MotionFault into self.fault."""
        self.fault = ""
        self._state.auto_motion = True
        try:
            yield
        except MotionFault as exc:
            self.fault = str(exc)
            st = self._state
            log.warning(KV("motion.fault", mode=type(self).__name__, reason=exc, z=st.mtr_pos_z,
                           x=st.mtr_pos_x, estop=st.estop, lim_z=st.limit_z, lim_x=st.limit_x))
        finally:
            self._state.auto_motion = False

    @property
    def active(self) -> bool:
        return self._active

    @abc.abstractmethod
    def enter(self) -> None:
        """Called when the mode becomes active."""

    @abc.abstractmethod
    def exit(self) -> None:
        """Called when the mode is deactivated."""

    @abc.abstractmethod
    def tick(self) -> None:
        """
        Called by the main loop at a moderate rate (~20 Hz).
        Used for state-machine progression in wizard-style modes.
        """
