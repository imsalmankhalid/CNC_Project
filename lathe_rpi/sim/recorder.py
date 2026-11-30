"""Simulated motors and spindle that record the real tool path, plus a trace capture."""

from __future__ import annotations

import logging
import time

from hal.sim_interface import SimInterface
from log_setup import TRACE_PREFIXES, parse_kv


class RecordingSim(SimInterface):
    """SimInterface that keeps (time, Z, X) after every motor move.

    Positions are the *physical* carriage positions in motor counts (backlash
    included), i.e. where the tool really was - not what the software thinks.
    """

    def __init__(self, **kw) -> None:
        super().__init__(**kw)
        self.samples: list[tuple[float, float, float]] = []

    def _motion(self, axis: str, counts: int) -> None:
        super()._motion(axis, counts)
        if counts:
            self.samples.append((time.perf_counter(), self.physical["Z"], self.physical["X"]))


class TraceCapture(logging.Handler):
    """Collects trace records (event, fields) with a perf_counter time stamp."""

    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.records: list[tuple[float, str, dict]] = []

    def emit(self, record: logging.LogRecord) -> None:
        try:
            event, kv = parse_kv(record.getMessage())
        except Exception:
            return
        if event.startswith(TRACE_PREFIXES):
            self.records.append((time.perf_counter(), event, kv))
