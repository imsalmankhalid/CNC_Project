"""
Limit-switch hard stop
======================
Wraps a HAL so that no motion code (jog, half-nut, threading/profile/radius
modes) can step an axis further into a hit limit switch.

There is one switch per axis and it trips for either direction, so the
direction that was being driven when the switch closed is blocked; the other
direction stays allowed so the operator can back off.  The block clears once
the switch has been released for LIMIT_RELEASE_S.  If a switch is already hit
before the axis has moved, both directions are blocked.
"""

from __future__ import annotations

import logging
import threading
import time

import config as cfg
from .state_manager import get_state

log = logging.getLogger("core.limits")

BOTH = 2
_CHUNK = 16   # steps sent between switch reads in a direct z_step/x_step move


class LimitGuard:
    def __init__(self, hw) -> None:
        self._hw = hw
        self._state = get_state()
        self._lock = threading.Lock()
        self._last_dir = {"z": 0, "x": 0}
        self._released_at = {"z": None, "x": None}

    def __getattr__(self, name):
        return getattr(self._hw, name)

    @property
    def inner(self):
        return self._hw

    # ── Switch polling ───────────────────────────────────────────────────

    def update(self) -> None:
        """Read the switches, latch blocks on a new hit and stop the motors."""
        st, hw = self._state, self._hw
        if not getattr(cfg, "LIMITS_ENABLED", True):
            st.limit_z_plus = st.limit_z_minus = False
            st.limit_x_plus = st.limit_x_minus = False
            st.limit_z = st.limit_x = False
            st.limit_block_z = st.limit_block_x = 0
            return
        with self._lock:
            for ax in ("z", "x"):
                plus = hw.read_limit_switch(ax.upper(), "+")
                minus = hw.read_limit_switch(ax.upper(), "-")
                setattr(st, f"limit_{ax}_plus", plus)
                setattr(st, f"limit_{ax}_minus", minus)
                setattr(st, f"limit_{ax}", plus or minus)
                self._update_block(ax, plus or minus)

    def _update_block(self, ax: str, hit: bool) -> None:
        st = self._state
        attr = f"limit_block_{ax}"
        block = getattr(st, attr)
        if hit:
            self._released_at[ax] = None
            if block == 0:
                block = self._last_dir[ax] or BOTH
                setattr(st, attr, block)
                if getattr(self._hw, f"supports_{ax}_pulse_train", False):
                    getattr(self._hw, f"{ax}_train_abort")()
                log.warning("LIMIT %s hit: motor stopped, %s blocked", ax.upper(),
                            "both directions" if block == BOTH
                            else ("+" if block > 0 else "-") + " direction")
        elif block:
            now = time.monotonic()
            if self._released_at[ax] is None:
                self._released_at[ax] = now
            elif now - self._released_at[ax] >= cfg.LIMIT_RELEASE_S:
                setattr(st, attr, 0)
                self._released_at[ax] = None
                log.warning("LIMIT %s released: motion allowed", ax.upper())

    # ── Guarded motion ───────────────────────────────────────────────────

    def _move(self, ax: str, counts: int, step) -> int:
        """Send *counts* steps in chunks, stopping at a limit. Returns steps sent."""
        if counts == 0:
            return 0
        d = 1 if counts > 0 else -1
        sent = 0
        while sent < abs(counts):
            self.update()
            if self._state.limit_blocks(ax, d):
                break
            self._last_dir[ax] = d
            n = min(_CHUNK, abs(counts) - sent)
            step(d * n)
            sent += n
        return d * sent

    def z_step(self, counts: int) -> int:
        return self._move("z", counts, self._hw.z_step)

    def x_step(self, counts: int) -> int:
        return self._move("x", counts, self._x_raw)

    def _x_raw(self, counts: int) -> None:
        # DRO and limit logic stay logical; only the motor sense is flipped.
        self._hw.x_step(-counts if self._state.x_dir_invert else counts)

    def z_train_queue(self, count: int, period_us: int, forward: bool = True) -> bool:
        d = 1 if forward else -1
        self.update()
        if self._state.limit_blocks("z", d):
            return False
        self._last_dir["z"] = d
        return self._hw.z_train_queue(count, period_us, forward)

    def x_train_queue(self, count: int, period_us: int, forward: bool = True) -> bool:
        d = 1 if forward else -1
        self.update()
        if self._state.limit_blocks("x", d):
            return False
        self._last_dir["x"] = d
        # DRO and limit logic stay logical; only the motor sense is flipped.
        return self._hw.x_train_queue(count, period_us,
                                      forward != bool(self._state.x_dir_invert))
