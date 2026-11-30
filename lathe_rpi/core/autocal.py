"""
Auto-calibration engine (Qt-free)
=================================
Everything the on-machine calibration screen needs, kept free of Qt so it can
be unit-tested and reused by scripts.

What gets calibrated, per axis (X and Z):

====================  =======================  ================================
Parameter             config name              how it is measured
====================  =======================  ================================
motor steps / mm      ``*_STEPS_PER_MM_CAL``   MOTOR test: the computer sends
                                               N steps, the operator reads the
                                               real travel on a dial indicator.
encoder counts / rev  ``*_ENC_CNT_PER_REV``    HANDWHEEL test: the operator
                                               turns the handwheel a known
                                               number of turns, encoder counts
                                               are read automatically.
travel per handwheel  ``*_HANDWHEEL``          A choice, not a measurement: how
rev (at jog 1x)                                far the slide should move per
                                               handwheel turn.
backlash              (recorded only)          BACKLASH test: out and back,
                                               the dial shows the leftover.
====================  =======================  ================================

The DRO shows ``motor steps / steps_per_mm``, so once ``steps_per_mm`` is right
the DRO equals the real travel; the handwheel test then confirms it (DRO value
vs dial value) and checks that no motor steps are lost while following.

Applied values are written into ``config`` at run time (``config.recompute_derived``
rebuilds the derived constants) and saved to ``cfg.AUTOCAL_FILE`` so they are
re-applied at the next start-up.
"""

from __future__ import annotations

import datetime
import json
import logging
import os
import statistics
import threading
import time
from dataclasses import asdict, dataclass, field, replace
from typing import Optional

import config as cfg
from log_setup import KV

log = logging.getLogger("core.autocal")

MM_PER_IN = 25.4
AXES = ("x", "z")

STEPS_PER_MM_RANGE = (50.0, 3000.0)
ENC_PER_REV_RANGE = (10.0, 20000.0)
HANDWHEEL_MM_RANGE = (0.5, 50.0)

SPREAD_WARN_PCT = 2.0       # trials of the same kind should agree to this
DIRECTION_WARN_PCT = 3.0    # + and - direction should agree to this
CROSSCHECK_WARN_PCT = 3.0   # motor test vs handwheel test
LOST_STEPS_WARN = 0.03      # jog following should issue the steps the encoder asks for
CHANGE_WARN_PCT = 10.0      # large corrections deserve a second look
SIGNIFICANT_PCT = 0.2       # smaller than this is not worth applying

_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _k(axis: str) -> str:
    return axis.upper()


# ── Parameters ───────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class AxisParams:
    steps_per_mm: float     # motor steps per mm of REAL slide travel
    enc_per_rev: float      # encoder counts per handwheel revolution
    handwheel_mm: float     # slide travel per handwheel revolution at jog 1x

    @property
    def steps_per_enc_count(self) -> float:
        """Motor steps issued per encoder count at jog ratio 1."""
        return self.handwheel_mm / self.enc_per_rev * self.steps_per_mm


def current_params(axis: str) -> AxisParams:
    k = _k(axis)
    return AxisParams(
        steps_per_mm=getattr(cfg, f"{k}_MTR_CNT_PER_REV") / getattr(cfg, f"{k}_PITCH"),
        enc_per_rev=float(getattr(cfg, f"{k}_ENC_CNT_PER_REV")),
        handwheel_mm=float(getattr(cfg, f"{k}_HANDWHEEL")),
    )


def validate(axis: str, new: AxisParams, current: Optional[AxisParams] = None
             ) -> tuple[list[str], list[str]]:
    """Return (errors, warnings) for applying *new*.  Errors block the apply."""
    cur = current or current_params(axis)
    errors: list[str] = []
    warnings: list[str] = []
    for name, val, (lo, hi), unit in (
            ("Steps per mm", new.steps_per_mm, STEPS_PER_MM_RANGE, ""),
            ("Encoder counts per rev", new.enc_per_rev, ENC_PER_REV_RANGE, ""),
            ("Handwheel travel per rev", new.handwheel_mm, HANDWHEEL_MM_RANGE, " mm")):
        if not (lo <= val <= hi):
            errors.append(f"{name} {val:.4g}{unit} is outside {lo:g}..{hi:g}{unit}"
                          " - check mm / inch and the dial reading")
    if errors:
        return errors, warnings
    for name, a, b in (("Steps per mm", cur.steps_per_mm, new.steps_per_mm),
                       ("Encoder counts per rev", cur.enc_per_rev, new.enc_per_rev),
                       ("Handwheel travel per rev", cur.handwheel_mm, new.handwheel_mm)):
        pct = abs(b / a - 1.0) * 100.0
        if pct > cfg.AUTOCAL_MAX_CHANGE_PCT:
            errors.append(f"{name} would change {pct:.0f}% (limit {cfg.AUTOCAL_MAX_CHANGE_PCT:.0f}%)"
                          " - check mm / inch and the dial reading")
        elif pct > CHANGE_WARN_PCT:
            warnings.append(f"{name} changes by {pct:.1f}%")
    return errors, warnings


# ── Persistence ──────────────────────────────────────────────────────────────

def _path() -> str:
    path = cfg.AUTOCAL_FILE
    return path if os.path.isabs(path) else os.path.join(_BASE_DIR, path)


def _read() -> dict:
    try:
        with open(_path(), "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        log.warning("Could not read %s (%s); ignoring it", _path(), exc)
        return {}


def _write(data: dict) -> None:
    path = _path()
    tmp = path + ".tmp"
    data["saved"] = datetime.datetime.now().isoformat(timespec="seconds")
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        os.replace(tmp, path)   # atomic: no half-written file on power loss
    except OSError as exc:
        log.warning("Could not save calibration: %s", exc)
        return
    from core import settings_backup
    settings_backup.snapshot("calibration saved")


CAL_KEYS = [f"{a}_{n}" for a in "XZ" for n in ("STEPS_PER_MM_CAL", "ENC_CNT_PER_REV", "HANDWHEEL")] \
    + ["POT_ADC_MIN", "POT_ADC_MAX"]
_CAL_DEFAULTS = {k: getattr(cfg, k) for k in CAL_KEYS}   # config.py values, before autocal.json


def reset_to_defaults() -> None:
    """Put the calibration back to config.py (before re-applying a restored file)."""
    for k, v in _CAL_DEFAULTS.items():
        setattr(cfg, k, v)
    cfg.recompute_derived()


def _log_history(entry: dict) -> None:
    path = os.path.join(os.path.dirname(_path()), "autocal_history.jsonl")
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, sort_keys=True) + "\n")
    except OSError as exc:
        log.warning("Could not append calibration history: %s", exc)


def _set_cfg(axis: str, p: AxisParams) -> None:
    k = _k(axis)
    setattr(cfg, f"{k}_STEPS_PER_MM_CAL", round(p.steps_per_mm, 4))
    setattr(cfg, f"{k}_ENC_CNT_PER_REV", p.enc_per_rev)
    setattr(cfg, f"{k}_HANDWHEEL", p.handwheel_mm)
    cfg.recompute_derived()
    log.info(KV("calib.apply", axis=axis, z_steps_mm=cfg.Z_STEPS_PER_MM, x_steps_mm=cfg.X_STEPS_PER_MM))


def apply_params(axis: str, p: AxisParams, *, persist: bool = True,
                 trials: Optional[dict] = None) -> None:
    """Make *p* the live calibration for *axis* (and save it unless persist=False)."""
    errors, _ = validate(axis, p)
    if errors:
        raise ValueError("; ".join(errors))
    before = current_params(axis)
    _set_cfg(axis, p)
    log.info("autocal applied axis=%s before=%s after=%s", axis, before, p)
    if persist:
        data = _read()
        data.setdefault("version", 1)
        data.setdefault("axes", {})[axis] = asdict(p)
        _write(data)
        _log_history({"time": datetime.datetime.now().isoformat(timespec="seconds"),
                      "axis": axis, "before": asdict(before), "after": asdict(p),
                      "trials": trials or {}})


def load_and_apply() -> list[str]:
    """Apply the saved calibration to ``config`` (call once at start-up).

    Returns the axes that were applied.  Bad / out-of-range files are ignored.
    """
    applied = []
    for axis, vals in (_read().get("axes") or {}).items():
        if axis not in AXES:
            continue
        try:
            p = AxisParams(float(vals["steps_per_mm"]), float(vals["enc_per_rev"]),
                           float(vals["handwheel_mm"]))
        except (KeyError, TypeError, ValueError):
            log.warning("autocal: ignoring malformed entry for axis %s", axis)
            continue
        errors, _ = validate(axis, p, current=p)   # range check only
        if errors:
            log.warning("autocal: ignoring saved %s calibration (%s)", axis, "; ".join(errors))
            continue
        _set_cfg(axis, p)
        applied.append(axis)
    pot = _read().get("pot") or {}
    try:
        _check_pot(int(pot["lo"]), int(pot["hi"]))
        cfg.POT_ADC_MIN, cfg.POT_ADC_MAX = int(pot["lo"]), int(pot["hi"])
        applied.append("pot")
    except (KeyError, TypeError, ValueError):
        pass
    return applied


POT_MIN_SPAN = 300     # a smaller knob range means a wiring or ADC problem


def _check_pot(lo: int, hi: int) -> None:
    if not (0 <= lo < hi <= 1023):
        raise ValueError(f"knob range {lo}..{hi} must be inside 0..1023 with min < max")
    if hi - lo < POT_MIN_SPAN:
        raise ValueError(f"knob range {lo}..{hi} is too small (need {POT_MIN_SPAN}+); check the pot wiring")


def save_pot_range(lo: int, hi: int) -> None:
    """Feed knob ADC readings at the minimum and maximum feed: apply now and save."""
    lo, hi = int(lo), int(hi)
    _check_pot(lo, hi)
    cfg.POT_ADC_MIN, cfg.POT_ADC_MAX = lo, hi
    data = _read()
    data.setdefault("version", 1)
    data["pot"] = {"lo": lo, "hi": hi}
    _write(data)
    log.info(KV("calib.apply", pot_lo=lo, pot_hi=hi))


def saved_backlash_mm(axis: str) -> Optional[float]:
    v = (_read().get("backlash_mm") or {}).get(axis)
    return float(v) if isinstance(v, (int, float)) else None


def save_backlash_mm(axis: str, mm: float) -> None:
    data = _read()
    data.setdefault("version", 1)
    data.setdefault("backlash_mm", {})[axis] = round(float(mm), 4)
    _write(data)


# ── Measurements ─────────────────────────────────────────────────────────────

@dataclass
class MotorTrial:
    direction: int          # +1 / -1
    steps: int              # steps commanded
    actual_mm: float        # real travel read from the dial

    @property
    def steps_per_mm(self) -> float:
        return abs(self.steps) / self.actual_mm


@dataclass
class HandwheelTrial:
    direction: int
    d_enc: int              # encoder counts while the handwheel was turned
    d_steps: int            # motor steps issued while following
    turns: float            # handwheel turns actually made
    actual_mm: float        # real travel read from the dial
    dro_mm: float           # what the DRO showed for the same move
    expected_steps: float = 0.0   # steps the encoder counts should have produced

    @property
    def enc_per_rev(self) -> float:
        return abs(self.d_enc) / self.turns

    @property
    def steps_per_mm(self) -> float:
        return abs(self.d_steps) / self.actual_mm

    @property
    def real_mm_per_rev(self) -> float:
        return self.actual_mm / self.turns

    @property
    def dro_error_pct(self) -> float:
        return (abs(self.dro_mm) - self.actual_mm) / self.actual_mm * 100.0


@dataclass
class BacklashTrial:
    steps: int
    residual_mm: float


@dataclass
class TrialSet:
    motor: list[MotorTrial] = field(default_factory=list)
    handwheel: list[HandwheelTrial] = field(default_factory=list)
    backlash: list[BacklashTrial] = field(default_factory=list)

    def add_motor(self, direction: int, steps: int, actual_mm: float) -> MotorTrial:
        _need_positive(actual_mm, "Dial reading")
        if steps == 0:
            raise ValueError("No steps were sent")
        t = MotorTrial(direction, steps, actual_mm)
        self.motor.append(t)
        return t

    def add_handwheel(self, direction: int, d_enc: int, d_steps: int, turns: float,
                      actual_mm: float, dro_mm: float, expected_steps: float = 0.0
                      ) -> HandwheelTrial:
        _need_positive(actual_mm, "Dial reading")
        _need_positive(turns, "Turns")
        if d_enc == 0:
            raise ValueError("The encoder did not move")
        t = HandwheelTrial(direction, d_enc, d_steps, turns, actual_mm, dro_mm, expected_steps)
        self.handwheel.append(t)
        return t

    def add_backlash(self, steps: int, residual_mm: float) -> BacklashTrial:
        if residual_mm < 0:
            raise ValueError("Backlash cannot be negative")
        t = BacklashTrial(steps, residual_mm)
        self.backlash.append(t)
        return t

    def clear(self) -> None:
        self.motor.clear()
        self.handwheel.clear()
        self.backlash.clear()

    @property
    def empty(self) -> bool:
        return not (self.motor or self.handwheel or self.backlash)

    def as_dict(self) -> dict:
        return {"motor": [asdict(t) for t in self.motor],
                "handwheel": [asdict(t) for t in self.handwheel],
                "backlash": [asdict(t) for t in self.backlash]}


def _need_positive(v: float, what: str) -> None:
    if not v > 0:
        raise ValueError(f"{what} must be greater than zero")


def _mean(xs) -> Optional[float]:
    return statistics.fmean(xs) if xs else None


def spread_pct(xs) -> float:
    """(max - min) / mean in percent; 0 for fewer than two values."""
    xs = list(xs)
    m = _mean(xs)
    return (max(xs) - min(xs)) / m * 100.0 if len(xs) > 1 and m else 0.0


def _pct(a: float, b: float) -> float:
    return abs(a / b - 1.0) * 100.0


# ── Proposal (the "auto" in auto-calibrate) ──────────────────────────────────

@dataclass
class Proposal:
    axis: str
    current: AxisParams
    steps_per_mm: Optional[float] = None
    steps_per_mm_source: str = ""
    enc_per_rev: Optional[float] = None
    backlash_mm: Optional[float] = None
    warnings: list[str] = field(default_factory=list)

    def params(self, use_steps: bool = True, use_enc: bool = True) -> AxisParams:
        """The current parameters with the proposed values substituted."""
        p = self.current
        if use_steps and self.steps_per_mm:
            p = replace(p, steps_per_mm=self.steps_per_mm)
        if use_enc and self.enc_per_rev:
            p = replace(p, enc_per_rev=self.enc_per_rev)
        return p

    @property
    def has_change(self) -> bool:
        c = self.current
        return bool(
            (self.steps_per_mm and _pct(self.steps_per_mm, c.steps_per_mm) >= SIGNIFICANT_PCT)
            or (self.enc_per_rev and _pct(self.enc_per_rev, c.enc_per_rev) >= SIGNIFICANT_PCT))


def build_proposal(axis: str, trials: TrialSet, current: Optional[AxisParams] = None
                   ) -> Proposal:
    """Turn the measurements into proposed parameter values plus plain-language warnings."""
    cur = current or current_params(axis)
    prop = Proposal(axis=axis, current=cur)
    w = prop.warnings

    motor = [t.steps_per_mm for t in trials.motor]
    hw_spmm = [t.steps_per_mm for t in trials.handwheel if t.d_steps]

    if motor:
        prop.steps_per_mm, prop.steps_per_mm_source = _mean(motor), "motor test"
        if spread_pct(motor) > SPREAD_WARN_PCT:
            w.append(f"Motor trials differ by {spread_pct(motor):.1f}% - repeat them "
                     "(re-zero the dial, take up the slack first)")
        plus = [t.steps_per_mm for t in trials.motor if t.direction > 0]
        minus = [t.steps_per_mm for t in trials.motor if t.direction < 0]
        if plus and minus and _pct(_mean(plus), _mean(minus)) > DIRECTION_WARN_PCT:
            w.append("+ and - directions disagree: slack or slipping in one direction")
        if hw_spmm and _pct(_mean(hw_spmm), prop.steps_per_mm) > CROSSCHECK_WARN_PCT:
            w.append(f"Handwheel test implies {_mean(hw_spmm):.1f} steps/mm but the motor "
                     f"test gave {prop.steps_per_mm:.1f}: steps are being lost or added "
                     "while following the handwheel")
    elif hw_spmm:
        prop.steps_per_mm, prop.steps_per_mm_source = _mean(hw_spmm), "handwheel test"
        w.append("Steps/mm comes from the handwheel test only - run the motor test to confirm")

    enc = [t.enc_per_rev for t in trials.handwheel]
    if enc:
        prop.enc_per_rev = float(round(_mean(enc)))
        if spread_pct(enc) > 3 * SPREAD_WARN_PCT:
            w.append(f"Encoder counts per turn vary by {spread_pct(enc):.1f}% - "
                     "turn exactly back to the mark each time")

    lost = [abs(t.d_steps) / t.expected_steps for t in trials.handwheel if t.expected_steps]
    if lost and abs(_mean(lost) - 1.0) > LOST_STEPS_WARN:
        w.append(f"Following issued {_mean(lost):.2f}x the expected steps: turn the "
                 "handwheel more slowly, or lower the jog ratio")

    if trials.backlash:
        mm = _mean([t.residual_mm for t in trials.backlash])
        prop.backlash_mm = mm
    return prop


# ── Safety gate shared by every test ─────────────────────────────────────────

def block_reason(state) -> Optional[str]:
    """Why a calibration test must not start now (None = fine)."""
    if state.estop:
        return "E-STOP is active - reset it first"
    if state.limit_x or state.limit_z:
        return "A limit switch is hit - back off first"
    if state.halfnut_engaged:
        return "Release the half-nut lever first"
    if state.spindle_rpm > 5:
        return "Stop the spindle first"
    return None


# ── Test move: exact step count, ramped, abortable ───────────────────────────

class MoveRunner:
    """Send an exact number of STEP pulses on one axis from a worker thread.

    While running, ``state.motion_hold`` is set so the handwheel follower stays
    out of the way.  Stops at once on abort, E-STOP, a limit in the direction
    of travel, or the half-nut lever.  ``state.mtr_pos_*`` is kept in step so the
    DRO shows exactly what was commanded.
    """

    def __init__(self, hw, state, axis: str) -> None:
        self._hw, self._state, self.axis = hw, state, axis
        self._abort = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.steps_done = 0
        self.steps_total = 0
        self.error: Optional[str] = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, steps: int, rate_sps: float, ramp_steps: int = 300,
              threaded: bool = True) -> None:
        if self.running:
            raise RuntimeError("a test move is already running")
        reason = block_reason(self._state)
        self.steps_done, self.steps_total, self.error = 0, abs(int(steps)), None
        self._abort.clear()
        if reason:
            self.error = reason
            return
        if self.steps_total == 0:
            return
        self._state.motion_hold = True
        if threaded:
            self._thread = threading.Thread(
                target=self._run, args=(int(steps), float(rate_sps), ramp_steps),
                name=f"AutoCal-{self.axis}", daemon=True)
            self._thread.start()
        else:
            self._run(int(steps), float(rate_sps), ramp_steps)

    def abort(self) -> None:
        self._abort.set()

    def join(self, timeout: float = 5.0) -> None:
        if self._thread:
            self._thread.join(timeout)

    def _stop_reason(self, sign: int) -> Optional[str]:
        st = self._state
        if self._abort.is_set():
            return "Stopped"
        if st.estop:
            return "E-STOP"
        if st.halfnut_engaged:
            return "Half-nut engaged"
        if self.axis == "z":
            hit = st.limit_z or (st.limit_z_plus if sign > 0 else st.limit_z_minus)
        else:
            hit = st.limit_x or (st.limit_x_plus if sign > 0 else st.limit_x_minus)
        return "Limit switch hit" if hit else None

    def _run(self, steps: int, rate_sps: float, ramp_steps: int) -> None:
        sign = 1 if steps > 0 else -1
        n = abs(steps)
        step = self._hw.x_step if self.axis == "x" else self._hw.z_step
        pos_attr = f"mtr_pos_{self.axis}"
        slow = max(200.0, rate_sps / 5.0)
        t_next = time.perf_counter()
        try:
            for i in range(n):
                why = self._stop_reason(sign)
                if why:
                    self.error = why
                    break
                step(sign)
                setattr(self._state, pos_attr, getattr(self._state, pos_attr) + sign)
                self.steps_done = i + 1
                edge = min(i, n - 1 - i)
                rate = (rate_sps if ramp_steps <= 0 or edge >= ramp_steps
                        else slow + (rate_sps - slow) * edge / ramp_steps)
                t_next += 1.0 / rate
                delay = t_next - time.perf_counter()
                if delay > 0.0015:
                    time.sleep(delay - 0.001)
                while time.perf_counter() < t_next:
                    pass
        finally:
            self._state.motion_hold = False


# ── Handwheel capture ────────────────────────────────────────────────────────

class HandwheelCapture:
    """Counts encoder movement and the motor steps issued since ``arm()``."""

    def __init__(self, hw, state, axis: str) -> None:
        self._hw, self._state, self.axis = hw, state, axis
        self.armed = False
        self.frozen: Optional[tuple[int, int]] = None
        self._enc0 = self._pos0 = 0

    def _enc(self) -> int:
        return self._hw.get_x_encoder() if self.axis == "x" else self._hw.get_z_encoder()

    def _pos(self) -> int:
        return getattr(self._state, f"mtr_pos_{self.axis}")

    def arm(self) -> None:
        self._enc0, self._pos0 = self._enc(), self._pos()
        self.armed, self.frozen = True, None

    def live(self) -> tuple[int, int]:
        """(encoder counts, motor steps) since arm; the frozen values once frozen."""
        if self.frozen is not None:
            return self.frozen
        if not self.armed:
            return 0, 0
        return self._enc() - self._enc0, self._pos() - self._pos0

    def freeze(self) -> tuple[int, int]:
        self.frozen = self.live()
        self.armed = False
        return self.frozen
