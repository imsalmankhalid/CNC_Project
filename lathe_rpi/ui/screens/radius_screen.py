"""
Radius / Sphere Screen
======================
Internal and external arc turning on the shared wizard layout (ui/wizard.py).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

import config as cfg
from core.state_manager import get_state
from ui.wizard import StepSpec, WizardScreen, fmt_len

if TYPE_CHECKING:
    from modes.radius_mode import RadiusMode


class RadiusScreen(WizardScreen):
    TITLE = "\u25d4  Radius / Sphere"
    HELP_TOPIC = "radius"

    PHASES = [
        ("Setup", (0, 2, 4)),
        ("Touch-off", (7, 10)),
        ("Arc", (13, 16)),
        ("Cut", (20, 30)),
        ("Done", (40, 50)),
    ]

    STEPS = {
        0:  StepSpec("Choose the arc type"),
        2:  StepSpec("Choose the insert type"),
        4:  StepSpec("Confirm the insert size"),
        7:  StepSpec("Touch the tool to a known OD", "touch"),
        10: StepSpec("Move X out to the retract position", "touch"),
        13: StepSpec("Enter the arc radius"),
        16: StepSpec("Move the tool so the DRO reads the arc centre", "touch"),
        20: StepSpec("Set the depth of cut, then start", "choice", "START CUT"),
        30: StepSpec("Arc running", "run"),
        40: StepSpec("Arc complete", "done"),
        50: StepSpec("Arc STOPPED - check the machine", "stop"),
    }

    VIEW_STEPS = frozenset({20, 30, 40, 50})

    def __init__(self, mode: "RadiusMode", parent=None) -> None:
        super().__init__(mode, parent)

    def progress(self) -> Optional[tuple[int, int]]:
        s = self._mode.setup
        return max(s.pass_current - 1, 0), s.pass_total

    def hint(self, step: int) -> str:
        if step == 16:
            if self._mode.setup.arc_type == 1:
                return "Ball on the bar end: Z = end face \u2212 R, X = 0 (on the axis)"
            return "Cove: Z = middle of the cove, X = at or above the stock surface"
        return super().hint(step)

    def _doc_mm(self) -> float:
        return self._mode.setup.cut_depth_cnt * cfg.X_PITCH / cfg.X_MTR_CNT_PER_REV

    def hero(self, step: int) -> tuple[str, str]:
        m, s = self._mode, self._mode.setup
        if step == 0:
            return m.arc_type_label, "External = ball / convex,  Internal = cove / concave"
        if step == 2:
            return m.insert_type_label, "Round insert or small-radius diamond"
        if step == 4:
            size = s.insert_rad_mm * 2 if s.insert_type == 0 else s.insert_rad_mm
            return f"{size:.3f} mm", "Insert diameter" if s.insert_type == 0 else "Corner radius"
        if step == 13:
            return f"R {fmt_len(s.arc_radius_mm)}", "Hold + / \u2212 to change quickly"
        if step == 20:
            return (f"DOC {fmt_len(self._doc_mm())}",
                    f"{s.pass_total} passes   \u00b7   about {m.format_duration(m.time_left())}   "
                    f"\u00b7   tool path R {fmt_len(m.path_radius_mm())}")
        if step == 40:
            return "\u2713  DONE", f"{s.pass_total} passes"
        if step == 50:
            return "\u2715  STOPPED", ""
        return "", ""

    def run_text(self) -> tuple[str, str]:
        m, s = self._mode, self._mode.setup
        return (f"Pass {s.pass_current} / {s.pass_total}",
                f"{m.format_duration(m.time_left())} left")

    def summary(self) -> list[tuple[str, str]]:
        m, s = self._mode, self._mode.setup
        have_arc = s.pass_total > 0
        return [
            ("Arc", m.arc_type_label),
            ("Insert", m.insert_type_label),
            ("Radius", fmt_len(s.arc_radius_mm)),
            ("Depth of cut", fmt_len(self._doc_mm())),
            ("Passes", f"{s.pass_total}" if have_arc else "\u2014"),
            ("Tool path R", fmt_len(m.path_radius_mm()) if have_arc else "\u2014"),
            ("Estimate", m.format_duration(m.time_left()) if have_arc else "\u2014"),
        ]
