"""
Simulated hardware with real-world costs and imperfections.

MockInterface is ideal: steps are instant and the spindle is whatever a test
writes.  SimInterface keeps that API but adds what the real machine does, so
tests and the desktop demo exercise timing and error paths realistically:

* every step takes ``step_us`` (Pi 5 software stepping blocks the caller)
* backlash: after a direction change the first N counts move nothing
* limit switches trip at physical positions (counts), not when a test says so
* spindle thread fires the registered index callback with RPM noise,
  timing jitter and optionally dropped pulses

Physical position (what the carriage really did) is in ``physical[axis]``.
"""

from __future__ import annotations

import random
import threading
import time
from typing import Dict, Optional, Tuple

import config as cfg
from .mock_interface import MockInterface


class SimInterface(MockInterface):

    def __init__(self, step_us: Optional[float] = None,
                 backlash: Optional[Dict[str, int]] = None,
                 limits: Optional[Dict[Tuple[str, str], int]] = None,
                 seed: int = 1) -> None:
        super().__init__()
        self.step_us = 1e6 / cfg.MAX_STEP_RATE_HZ if step_us is None else step_us
        self.backlash = {"Z": 0, "X": 0, **(backlash or {})}
        self.limit_positions = limits or {}       # {("Z", "-"): -5000} trips at/after that count
        self.physical = {"Z": 0.0, "X": 0.0}
        self._slack = {"Z": 0, "X": 0}            # counts of backlash still to take up
        self._last_dir = {"Z": 0, "X": 0}
        self._rng = random.Random(seed)
        self._spindle_stop = threading.Event()
        self._spindle_thread: Optional[threading.Thread] = None
        self.rev_times: list[float] = []          # true time of every spindle revolution (perf_counter)

    # ── Servos ──────────────────────────────────────────────────────────────

    def z_step(self, counts: int) -> None:
        super().z_step(counts)
        self._motion("Z", counts)

    def x_step(self, counts: int) -> None:
        super().x_step(counts)
        self._motion("X", counts)

    def _motion(self, axis: str, counts: int) -> None:
        if not counts:
            return
        sign = 1 if counts > 0 else -1
        if self._last_dir[axis] and sign != self._last_dir[axis]:
            self._slack[axis] = self.backlash[axis]
        self._last_dir[axis] = sign
        taken = min(abs(counts), self._slack[axis])
        self._slack[axis] -= taken
        self.physical[axis] += sign * (abs(counts) - taken)
        self._busy(abs(counts) * self.step_us)

    @staticmethod
    def _busy(us: float) -> None:
        """Block like the Pi HAL does: sleep the bulk, then spin for accuracy.

        The spin yields the GIL each turn, as the real HAL's per-pulse sleep()s do;
        holding it would delay other Python threads (spindle timestamps) by ~5 ms.
        """
        end = time.perf_counter() + us / 1e6
        if us > 1500:
            time.sleep((us - 1000) / 1e6)
        while time.perf_counter() < end:
            time.sleep(0)

    def read_limit_switch(self, axis: str, direction: str) -> bool:
        trip = self.limit_positions.get((axis, direction))
        if trip is not None:
            pos = self.physical[axis]
            if (direction == "+" and pos >= trip) or (direction == "-" and pos <= trip):
                return True
        return super().read_limit_switch(axis, direction)

    # ── Spindle ─────────────────────────────────────────────────────────────

    def start_spindle(self, rpm: float, jitter_us: float = 0.0, rpm_noise: float = 0.0,
                      drop_every: int = 0) -> None:
        """Fire index pulses: +/- jitter_us timing noise, +/- rpm_noise fractional speed
        wander per revolution, and every `drop_every`-th pulse lost (0 = never)."""
        self.stop_spindle()
        self._spindle_stop.clear()

        def run() -> None:
            n, speed = 0, rpm
            nominal = time.perf_counter()
            while not self._spindle_stop.is_set():
                speed = rpm * (1.0 + self._rng.uniform(-rpm_noise, rpm_noise))
                nominal += 60.0 / speed
                fire_at = nominal + self._rng.uniform(-jitter_us, jitter_us) / 1e6
                # Coarse wait (Event.wait is ~15 ms granular on Windows), then spin for accuracy.
                coarse = fire_at - time.perf_counter() - 0.020
                if coarse > 0 and self._spindle_stop.wait(coarse):
                    return
                while time.perf_counter() < fire_at:
                    time.sleep(0)
                self.rev_times.append(nominal)
                n += 1
                if drop_every and n % drop_every == 0:
                    continue
                self.fire_spindle_pulse()

        self._spindle_thread = threading.Thread(target=run, name="SimSpindle", daemon=True)
        self._spindle_thread.start()

    def stop_spindle(self) -> None:
        self._spindle_stop.set()
        if self._spindle_thread:
            self._spindle_thread.join(1.0)
            self._spindle_thread = None

    def shutdown(self) -> None:
        self.stop_spindle()
