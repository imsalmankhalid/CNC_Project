"""
Profile Mode Screen
===================
Multi-point profile / taper turning on the shared wizard layout (ui/wizard.py).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from ui.wizard import StepSpec, WizardScreen, fmt_len

if TYPE_CHECKING:
    from modes.profile_mode import ProfileMode


class ProfileScreen(WizardScreen):
    TITLE = "\u25b3  Profile / Taper"
    HELP_TOPIC = "profile"

    PHASES = [
        ("Touch-off", (0, 4)),
        ("Points", (7, 10)),
        ("Passes", (20,)),
        ("Cut", (30,)),
        ("Done", (40,)),
    ]

    STEPS = {
        0:  StepSpec("Touch the tool to the stock OD", "touch"),
        4:  StepSpec("Move X out to the retract position", "touch"),
        7:  StepSpec("How many profile points?"),
        10: StepSpec("Move the tool to the next profile point", "touch", "RECORD POINT"),
        20: StepSpec("Set the depth of cut, then start", "choice", "START CUT"),
        30: StepSpec("Profile running", "run"),
        40: StepSpec("Profile complete", "done"),
    }

    VIEW_STEPS = frozenset({20, 30, 40})

    def __init__(self, mode: "ProfileMode", parent=None) -> None:
        super().__init__(mode, parent)

    def hint(self, step: int) -> str:
        if step == 10:
            return f"{self._mode.point_label}   \u00b7   move with the handwheels"
        return super().hint(step)

    def progress(self) -> Optional[tuple[int, int]]:
        s = self._mode.setup
        return max(s.pass_current - 1, 0), s.pass_total

    def hero(self, step: int) -> tuple[str, str]:
        m, s = self._mode, self._mode.setup
        if step == 7:
            return f"{s.num_points} points", "2 to 10 points, in order along Z"
        if step == 20:
            return (f"DOC {fmt_len(m.doc_mm)}",
                    f"{s.pass_total} passes   \u00b7   about {m.format_duration(m.time_left())}")
        if step == 40:
            return "\u2713  DONE", f"{s.pass_total} passes"
        return "", ""

    def run_text(self) -> tuple[str, str]:
        m, s = self._mode, self._mode.setup
        return (f"Pass {s.pass_current} / {s.pass_total}",
                f"{m.format_duration(m.time_left())} left")

    def summary(self) -> list[tuple[str, str]]:
        m, s = self._mode, self._mode.setup
        return [
            ("Points", f"{s.num_points}"),
            ("Depth of cut", fmt_len(m.doc_mm)),
            ("Passes", f"{s.pass_total}" if s.pass_total else "\u2014"),
            ("Estimate", m.format_duration(m.time_left()) if s.pass_total else "\u2014"),
        ]
