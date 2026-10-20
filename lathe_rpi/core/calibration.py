"""
Servo calibration model
=======================
Draft / validate / apply logic behind the calibration screen (no Qt here, so it
is unit-testable).  Mirrors CNC_Lathe_Servo_Calibration.xlsx:

    steps/mm = counts_rev * factor / (lead_mm * motor_teeth / screw_teeth)
    new factor = old factor * commanded travel / measured travel
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Dict, List

import config as cfg

MM_PER_INCH = 25.4

TEETH_MIN, TEETH_MAX = 10, 200
RATIO_MIN, RATIO_MAX = 0.25, 6.0        # screw teeth / motor teeth
LEAD_MIN, LEAD_MAX = 0.5, 25.0          # mm per screw revolution
COUNTS_MIN, COUNTS_MAX = 200, 25600     # ClearPath pulses per motor revolution
TRAVEL_MIN, TRAVEL_MAX = 0.25, 12.0     # commanded test travel (in)
TRAVEL_GOOD = 1.0                       # shorter tests amplify gauge error
ACCURACY_IN = 0.001                     # target from the spreadsheet (± in)
FACTOR_SUSPECT = 0.02                   # beyond ±2 % suspect the geometry instead
MIN_STEPS_PER_MM = 1.0 / (ACCURACY_IN * MM_PER_INCH)   # one step must fit inside the target

AXES = ("Z", "X")
GEOMETRY_FIELDS = ("mtr_teeth", "scr_teeth", "lead_mm", "counts_rev")


@dataclass(frozen=True)
class AxisCal:
    mtr_teeth: int
    scr_teeth: int
    lead_mm: float
    counts_rev: int
    factor: float = 1.0

    @property
    def mm_per_motor_rev(self) -> float:
        return self.lead_mm * self.mtr_teeth / self.scr_teeth

    @property
    def steps_per_mm(self) -> float:
        return self.counts_rev * self.factor / self.mm_per_motor_rev

    @property
    def steps_per_inch(self) -> float:
        return self.steps_per_mm * MM_PER_INCH

    @property
    def geometry(self) -> tuple:
        return (self.mtr_teeth, self.scr_teeth, self.lead_mm, self.counts_rev)


def current() -> Dict[str, AxisCal]:
    """Calibration values that are live in config right now."""
    return {ax: AxisCal(**values) for ax, values in cfg.get_calibration().items()}


def corrected_factor(current_factor: float, commanded: float, measured: float) -> float:
    if commanded <= 0 or measured <= 0:
        raise ValueError("travel values must be positive")
    return current_factor * commanded / measured


@dataclass
class Validation:
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def validate(axes: Dict[str, AxisCal]) -> Validation:
    v = Validation()
    for ax, a in axes.items():
        for name, teeth in (("motor pulley", a.mtr_teeth), ("screw pulley", a.scr_teeth)):
            if not TEETH_MIN <= teeth <= TEETH_MAX:
                v.errors.append(f"{ax}: {name} {teeth} teeth outside {TEETH_MIN}-{TEETH_MAX}")
        if not LEAD_MIN <= a.lead_mm <= LEAD_MAX:
            v.errors.append(f"{ax}: lead {a.lead_mm:g} mm outside {LEAD_MIN}-{LEAD_MAX}")
        if not COUNTS_MIN <= a.counts_rev <= COUNTS_MAX:
            v.errors.append(f"{ax}: pulses/rev {a.counts_rev} outside {COUNTS_MIN}-{COUNTS_MAX}")
        ratio = a.scr_teeth / a.mtr_teeth
        if not RATIO_MIN <= ratio <= RATIO_MAX:
            v.errors.append(f"{ax}: pulley ratio {ratio:.2f} outside {RATIO_MIN}-{RATIO_MAX}")
        if not cfg.CAL_FACTOR_MIN - 1e-9 <= a.factor <= cfg.CAL_FACTOR_MAX + 1e-9:
            v.errors.append(
                f"{ax}: correction {a.factor:.4f} outside "
                f"{cfg.CAL_FACTOR_MIN}-{cfg.CAL_FACTOR_MAX} - check geometry"
            )
        elif abs(a.factor - 1.0) > FACTOR_SUSPECT:
            v.warnings.append(f"{ax}: correction {a.factor - 1:+.1%} is large - re-check geometry")
        if v.errors:
            continue   # derived checks below need sane inputs

        if a.steps_per_mm < MIN_STEPS_PER_MM:
            v.warnings.append(
                f"{ax}: {a.steps_per_mm:.0f} steps/mm is too coarse for "
                f"+/-{ACCURACY_IN} in (need {MIN_STEPS_PER_MM:.0f})"
            )
        if ax == "Z":   # only Z is fed by the half-nut at the potentiometer rate
            peak_hz = a.steps_per_mm * cfg.FEED_RATE_MAX_MM / 60.0
            if peak_hz > cfg.MAX_STEP_RATE_HZ:
                max_ipm = cfg.MAX_STEP_RATE_HZ * 60.0 / a.steps_per_mm / MM_PER_INCH
                v.warnings.append(
                    f"Z: step output tops out near {max_ipm:.0f} IPM "
                    f"({peak_hz:.0f} Hz needed at max feed)"
                )
    return v


class CalibrationModel:
    """Editable draft of the calibration, always compared against what is live."""

    def __init__(self) -> None:
        self.reload()

    def reload(self) -> None:
        self.applied: Dict[str, AxisCal] = current()
        self.draft: Dict[str, AxisCal] = dict(self.applied)
        self.commanded: Dict[str, float] = {ax: 1.0 for ax in AXES}
        self.measured: Dict[str, float] = dict(self.commanded)

    # ── Editing ───────────────────────────────────────────────────────────────

    def set_geometry(self, ax: str, name: str, value) -> None:
        if name not in GEOMETRY_FIELDS:
            raise KeyError(name)
        if name in ("mtr_teeth", "scr_teeth", "counts_rev"):
            value = int(round(value))
        self.draft[ax] = replace(self.draft[ax], **{name: value})

    def set_commanded(self, ax: str, value: float) -> None:
        self.commanded[ax] = min(max(value, TRAVEL_MIN), TRAVEL_MAX)
        self.measured[ax] = self.commanded[ax]

    def measured_range(self, ax: str) -> tuple:
        c = self.commanded[ax]
        return c / cfg.CAL_FACTOR_MAX, c / cfg.CAL_FACTOR_MIN

    def set_measured(self, ax: str, value: float) -> None:
        lo, hi = self.measured_range(ax)
        self.measured[ax] = min(max(value, lo), hi)

    # ── Derived views ─────────────────────────────────────────────────────────

    def geometry_changed(self, ax: str) -> bool:
        return self.draft[ax].geometry != self.applied[ax].geometry

    def measurement_allowed(self, ax: str) -> bool:
        # A test move was made under the live geometry; it says nothing about new pulleys.
        return not self.geometry_changed(ax)

    def pending(self, ax: str) -> AxisCal:
        """Draft geometry plus the factor that will actually be saved."""
        draft = self.draft[ax]
        if self.geometry_changed(ax):
            return replace(draft, factor=1.0)   # old correction no longer applies
        factor = corrected_factor(self.applied[ax].factor, self.commanded[ax], self.measured[ax])
        return replace(draft, factor=factor)

    def pending_axes(self) -> Dict[str, AxisCal]:
        return {ax: self.pending(ax) for ax in AXES}

    def error_in(self, ax: str) -> float:
        """Measured minus commanded travel (in), as in the spreadsheet."""
        return self.measured[ax] - self.commanded[ax]

    @property
    def dirty(self) -> bool:
        for ax in AXES:
            new, old = self.pending(ax), self.applied[ax]
            if new.geometry != old.geometry or abs(new.factor - old.factor) > 1e-9:
                return True
        return False

    def notes(self) -> List[str]:
        notes = []
        for ax in AXES:
            if self.geometry_changed(ax) and self.applied[ax].factor != 1.0:
                notes.append(f"{ax}: geometry changed - measured correction resets to 1.0000")
            if self.measurement_allowed(ax) and self.commanded[ax] < TRAVEL_GOOD:
                notes.append(f"{ax}: test travel under {TRAVEL_GOOD:g} in reduces accuracy")
        return notes

    def validate(self) -> Validation:
        v = validate(self.pending_axes())
        v.warnings.extend(self.notes())
        return v

    # ── Persistence ───────────────────────────────────────────────────────────

    def apply(self) -> None:
        """Validate, make live and persist.  Raises ValueError / OSError."""
        v = self.validate()
        if not v.ok:
            raise ValueError("; ".join(v.errors))
        values = {ax: {
            "mtr_teeth": a.mtr_teeth, "scr_teeth": a.scr_teeth, "lead_mm": a.lead_mm,
            "counts_rev": a.counts_rev, "factor": a.factor,
        } for ax, a in self.pending_axes().items()}
        try:
            cfg.apply_calibration(values)
        finally:
            self.reload()
