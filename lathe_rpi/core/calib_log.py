"""
Calibration trace
=================
Records everything needed to calibrate the handwheel -> motor -> DRO chain, as
single greppable "CALIB ..." lines.  They go to the normal log and to a
dedicated, never-flooded file (CALIB_TRACE_FILE, default logs/calib_trace.log).

Lines written
-------------
CALIB config   once at start-up: every constant that affects calibration.
CALIB seg      one per handwheel movement (ends after CALIB_IDLE_S without
               encoder change): encoder counts, motor steps, what the UI
               shows, the jog ratio, and the revolutions implied by the
               configured encoder counts per rev.
CALIB zero     each time ZERO X / ZERO Z is pressed: DRO and positions at
               that moment.
VIB seg        one per Z hardware-jog movement: hand speed vs commanded step
               rate, rate at the final stop, pulse-queue underruns (motor
               starved mid-move) and the longest motion-loop stall.

Typical use: press ZERO, turn the handwheel exactly 1 rev, wait ~1 s, read the
dial indicator and note it with the time.  Match it to the CALIB seg line.
"""

from __future__ import annotations

import logging
import os
import time
from logging.handlers import RotatingFileHandler

import config as cfg
from .state_manager import MachineState

log = logging.getLogger("calib")
_MM_PER_IN = 25.4
_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_active: "CalibRecorder | None" = None
_file_handler_added = False


def _ensure_file_handler() -> None:
    global _file_handler_added
    if _file_handler_added or not getattr(cfg, "CALIB_TRACE", True):
        return
    _file_handler_added = True
    path = cfg.CALIB_TRACE_FILE
    path = path if os.path.isabs(path) else os.path.join(_BASE, path)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        handler = RotatingFileHandler(path, maxBytes=2_000_000, backupCount=3,
                                      encoding="utf-8")
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(message)s", "%Y-%m-%d %H:%M:%S"))
        log.addHandler(handler)
        log.setLevel(logging.INFO)
    except OSError:
        pass


def _axis_consts(axis: str) -> dict:
    k = axis.upper()
    return {
        "enc_per_rev": getattr(cfg, f"{k}_ENC_CNT_PER_REV"),
        "pitch_mm": getattr(cfg, f"{k}_PITCH"),
        "mtr_cnt_per_rev": getattr(cfg, f"{k}_MTR_CNT_PER_REV"),
        "handwheel_mm": getattr(cfg, f"{k}_HANDWHEEL"),
        "steps_per_enc": 1.0 / getattr(cfg, f"{k}_COUNT_ADJ_INV"),
    }


def _display(state: MachineState, axis: str) -> tuple[float, str]:
    if axis == "x":
        return state.x_display(), state.unit_label()
    return state.z_display(), state.unit_label()


def _dro_mm(state: MachineState, axis: str) -> float:
    return state.x_display_mm() if axis == "x" else state.z_display_mm()


def log_config() -> None:
    parts = []
    for key in ("X_ENC_CNT_PER_REV", "X_HANDWHEEL", "X_PITCH", "X_MTR_CNT_PER_REV",
                "X_STEPS_PER_MM_CAL", "X_COUNT_ADJ_INV",
                "Z_ENC_CNT_PER_REV", "Z_HANDWHEEL", "Z_PITCH", "Z_MTR_CNT_PER_REV",
                "Z_STEPS_PER_MM_CAL", "Z_COUNT_ADJ_INV",
                "JOG_RATIO_MIN", "JOG_RATIO_MAX", "JOG_MAX_BACKLOG_REVS", "JOG_SMOOTH_S",
                "MAX_STEP_RATE_SPS", "STEP_ACCEL_SPS2", "FEED_RATE_MAX_MM",
                "STEP_PULSE_US", "STEP_GAP_US"):
        parts.append(f"{key}={getattr(cfg, key, None)}")
    log.info("CALIB config %s", " ".join(parts))


def log_zero(state: MachineState, axis: str) -> None:
    """Call when ZERO X / ZERO Z is pressed (before the offset is changed)."""
    if _active:
        _active.flush()
    disp, unit = _display(state, axis)
    pos = state.mtr_pos_x if axis == "x" else state.mtr_pos_z
    log.info("CALIB zero axis=%s dro_before=%+.4f%s dro_mm=%+.4f motor_pos=%d "
             "jog_x=%.2f jog_z=%.2f", axis.upper(), disp, unit,
             _dro_mm(state, axis), pos, state.jog_ratio_x, state.jog_ratio_z)


class CalibRecorder:
    """Watches an axis' encoder and logs one summary per movement."""

    def __init__(self, hw, state: MachineState) -> None:
        global _active
        self._hw, self._state = hw, state
        self._seg: dict[str, dict | None] = {"x": None, "z": None}
        self._last: dict[str, int | None] = {"x": None, "z": None}
        self.enabled = bool(getattr(cfg, "CALIB_TRACE", True))
        if self.enabled:
            _ensure_file_handler()
            log.setLevel(logging.INFO)
            _active = self

    def tick(self) -> None:
        if not self.enabled:
            return
        now = time.monotonic()
        for axis in ("x", "z"):
            enc = (self._hw.get_x_encoder() if axis == "x"
                   else self._hw.get_z_encoder())
            last = self._last[axis]
            self._last[axis] = enc
            seg = self._seg[axis]
            if last is not None and enc != last:
                if seg is None:
                    pos = (self._state.mtr_pos_x if axis == "x"
                           else self._state.mtr_pos_z)
                    seg = self._seg[axis] = {
                        "enc0": last, "pos0": pos, "t0": now,
                        "dro0": _dro_mm(self._state, axis)}
                seg["t_change"] = now
            elif seg is not None and now - seg["t_change"] >= cfg.CALIB_IDLE_S:
                self._finish(axis)

    def flush(self) -> None:
        for axis in ("x", "z"):
            if self._seg[axis] is not None:
                self._finish(axis)

    def _finish(self, axis: str) -> None:
        seg, self._seg[axis] = self._seg[axis], None
        st = self._state
        enc1 = self._last[axis]
        pos1 = st.mtr_pos_x if axis == "x" else st.mtr_pos_z
        d_enc, d_steps = enc1 - seg["enc0"], pos1 - seg["pos0"]
        c = _axis_consts(axis)
        disp, unit = _display(st, axis)
        jog = st.jog_ratio_x if axis == "x" else st.jog_ratio_z
        direction = "+" if d_steps > 0 else "-" if d_steps < 0 else "0"
        mm_moved = d_steps * c["pitch_mm"] / c["mtr_cnt_per_rev"]
        log.info(
            "CALIB seg axis=%s dir=%s d_enc=%+d revs_by_enc=%.3f d_steps=%+d "
            "steps_per_enc=%.3f dro_shown=%+.4f%s dro_moved_mm=%+.4f "
            "dro_moved_in=%+.4f jog=%.2f dur=%.1fs enc_per_rev_cfg=%s",
            axis.upper(), direction, d_enc,
            d_enc / c["enc_per_rev"] if c["enc_per_rev"] else 0.0, d_steps,
            d_steps / d_enc if d_enc else 0.0, disp, unit, mm_moved,
            mm_moved / _MM_PER_IN, jog, seg["t_change"] - seg["t0"],
            c["enc_per_rev"])


class ZJogTrace:
    """Per-movement statistics of the hardware jog follower ("VIB seg"), per axis."""

    _WIN_S = 0.05   # window for measuring hand speed

    def __init__(self, axis: str = "z") -> None:
        self._axis = axis.upper()
        self.enabled = bool(getattr(cfg, "CALIB_TRACE", True))
        if self.enabled:
            _ensure_file_handler()
            log.setLevel(logging.INFO)
        self._s: dict | None = None
        self._t_call: float | None = None
        self._enc_last: int | None = None

    def tick(self, now: float, enc: int, owed: float, spc: float) -> None:
        """Call on every follower pass (spc = motor steps per encoder count)."""
        if not self.enabled:
            return
        s, last = self._s, self._enc_last
        self._enc_last = enc
        if s is not None:
            s["loop_max"] = max(s["loop_max"], now - self._t_call)
        self._t_call = now
        if last is not None and enc != last:
            if s is None:
                s = self._s = {"t0": now, "enc0": last, "steps": 0, "hand_max": 0.0,
                               "rate_max": 0.0, "sat_s": 0.0, "owed_max": 0.0,
                               "dropped": 0.0, "under_n": 0, "under_max": 0.0,
                               "stops": [], "rev": 0, "loop_max": 0.0,
                               "w_t": now, "w_enc": last}
            s["t_chg"] = now
        if s is None:
            return
        s["owed_max"] = max(s["owed_max"], abs(owed))
        if now - s["w_t"] >= self._WIN_S:
            hand = abs(enc - s["w_enc"]) * spc / (now - s["w_t"])
            s["hand_max"] = max(s["hand_max"], hand)
            s["w_t"], s["w_enc"] = now, enc
        if now - s["t_chg"] >= cfg.CALIB_IDLE_S and abs(owed) < 1:
            self._finish(enc)

    def queued(self, count: int, rate: float, underrun_s: float, reversed_: bool) -> None:
        s = self._s
        if s is None:
            return
        s["steps"] += count
        s["rate_max"] = max(s["rate_max"], rate)
        if rate >= cfg.MAX_STEP_RATE_SPS - 1:
            s["sat_s"] += count / rate
        if underrun_s > 0.002:
            s["under_n"] += 1
            s["under_max"] = max(s["under_max"], underrun_s)
        s["rev"] += int(reversed_)

    def dropped(self, steps: float) -> None:
        if self._s is not None:
            self._s["dropped"] += abs(steps)

    def stopped(self, rate: float) -> None:
        """The pulse train ran out with nothing owed; *rate* = its last step rate."""
        if self._s is not None and rate > 0:
            self._s["stops"].append(rate)

    def _finish(self, enc: int) -> None:
        s, self._s = self._s, None
        stops = s["stops"]
        log.info(
            "VIB seg axis=%s d_enc=%+d steps=%d dur=%.2fs hand_peak_sps=%.0f "
            "rate_peak_sps=%.0f at_max_s=%.2f owed_max=%.0f dropped=%.0f "
            "stops=%d hard_stops=%d last_stop_sps=%.0f underruns=%d "
            "underrun_max_ms=%.1f loop_max_ms=%.1f reversals=%d",
            self._axis, enc - s["enc0"], s["steps"], s["t_chg"] - s["t0"], s["hand_max"],
            s["rate_max"], s["sat_s"], s["owed_max"], s["dropped"], len(stops),
            sum(1 for r in stops if r > 1000), stops[-1] if stops else 0.0,
            s["under_n"], s["under_max"] * 1e3, s["loop_max"] * 1e3, s["rev"])
