"""
Limit guard
===========
Wraps a hardware interface so that STEP commands never drive an axis into a hit
limit switch (or while E-STOP is active).  The automatic modes (threading, profile,
radius) issue large step batches straight to the HAL; this makes sure those, too,
stop at a limit.  Batches are sent in small chunks and the switches are re-checked
between chunks; the remainder is dropped as soon as the direction is blocked.

Moving AWAY from a hit switch is still allowed so the axis can be backed off.
Everything else is forwarded to the wrapped interface unchanged.
"""

from __future__ import annotations

import logging

from core.state_manager import get_state

log = logging.getLogger("core.limit_guard")

CHUNK_STEPS = 25


class LimitGuard:
    def __init__(self, hw, state=None) -> None:
        self._hw = hw
        self._state = state or get_state()
        self.dropped_steps = 0      # steps refused because of a limit / E-STOP (for diagnostics)

    def __getattr__(self, name):
        return getattr(self._hw, name)

    def blocked(self, axis: str, sign: int) -> str | None:
        """Why a step on *axis* in direction *sign* must not be sent (None = fine)."""
        st = self._state
        if st.estop:
            return "E-STOP"
        hit = getattr(st, f"limit_{axis}_{'plus' if sign > 0 else 'minus'}")
        return f"{axis.upper()}{'+' if sign > 0 else '-'} limit" if hit else None

    def _step(self, axis: str, counts: int) -> None:
        send = self._hw.z_step if axis == "z" else self._hw.x_step
        if counts == 0:
            return
        sign = 1 if counts > 0 else -1
        remaining = abs(int(counts))
        while remaining > 0:
            why = self.blocked(axis, sign)
            if why:
                self.dropped_steps += remaining
                log.warning("%s move stopped by %s: %d steps dropped", axis.upper(), why, remaining)
                return
            n = min(CHUNK_STEPS, remaining)
            send(sign * n)
            remaining -= n

    def z_step(self, counts: int) -> None:
        self._step("z", counts)

    def x_step(self, counts: int) -> None:
        self._step("x", counts)
