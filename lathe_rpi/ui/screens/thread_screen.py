"""
Threading Wizard Screen
=======================
Step-by-step thread cutting, mirroring the LCD prompts in 40_Thread.ino, on the
shared wizard layout (ui/wizard.py).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

import config as cfg
from core.state_manager import get_state
from modes.threading_mode import MATERIAL_TABLE
from ui.wizard import StepSpec, WizardScreen, fmt_len

if TYPE_CHECKING:
    from modes.threading_mode import ThreadingMode


class ThreadScreen(WizardScreen):
    TITLE = "\u27e8\u27e9  Thread Cutting"
    HELP_TOPIC = "thread"

    PHASES = [
        ("Setup", (0, 2, 4, 6)),
        ("Touch-off", (8, 11)),
        ("Positions", (20, 22, 24)),
        ("Cut", (30, 31)),
        ("Done", (40,)),
    ]

    STEPS = {
        0:  StepSpec("Choose the thread to cut"),
        2:  StepSpec("Choose the workpiece material"),
        4:  StepSpec("Choose the cutting tool"),
        6:  StepSpec("Turn the OD, then enter the measured diameter"),
        8:  StepSpec("Touch the C391 gauge to the OD", "touch"),
        11: StepSpec("Touch the cutting tip to the OD", "touch"),
        20: StepSpec("Move X out to the retract position", "touch"),
        22: StepSpec("Move Z to the END of the thread", "touch"),
        24: StepSpec("Move Z to the START of the thread", "touch"),
        30: StepSpec("Set the spindle speed, then run the pass", "ready", "RUN PASS"),
        31: StepSpec("Pass done - run the next pass", "ready", "RUN PASS"),
        40: StepSpec("Thread complete - check it with a gauge", "done"),
    }

    VIEW_STEPS = frozenset({30, 31, 40})

    def __init__(self, mode: "ThreadingMode", parent=None) -> None:
        super().__init__(mode, parent)

    def is_running(self) -> bool:
        return get_state().auto_motion and self._mode.step in (30, 31)

    def progress(self) -> Optional[tuple[int, int]]:
        s = self._mode.setup
        return s.pass_num, len(s.schedule)

    def _rpm_line(self) -> str:
        m, s = self._mode, self._mode.setup
        return (f"Spindle {get_state().spindle_rpm:.0f} rpm   \u00b7   "
                f"recommended {s.rpm_actual:.0f}, max {m.max_rpm_for_step_rate():.0f}")

    def hero(self, step: int) -> tuple[str, str]:
        m, s = self._mode, self._mode.setup
        if step == 0:
            return m.current_thread_name, f"Pitch {m.thread_pitch_mm:.3f} mm   \u00b7   OD {fmt_len(m.thread_od_nom_mm)}"
        if step == 2:
            return m.current_material, f"{MATERIAL_TABLE[s.material_idx][1]:g} SFM"
        if step == 4:
            return m.current_tool, "Choose Exit to leave" if m.current_tool == "Exit" else ""
        if step == 6:
            od = m.thread_od_nom_mm
            return fmt_len(od + s.od_meas_offset), f"Nominal {fmt_len(od)}"
        if step in (30, 31):
            left = len(s.schedule) - s.pass_num
            return (f"{m.next_pass_label}   \u00b7   {m.format_duration(m.time_left())}",
                    f"{left} passes to go   \u00b7   {self._rpm_line()}")
        if step == 40:
            wire, over = m.wire_check()
            return "\u2713  DONE", (f"{s.nap} passes + {s.spring_count} spring   \u00b7   check: wire "
                                  f"\u00d8{fmt_len(wire)} \u2192 over wires {fmt_len(over)}")
        return "", ""

    def run_text(self) -> tuple[str, str]:
        m = self._mode
        return (f"{m.next_pass_label}   \u00b7   {m.format_duration(m.time_left())} left",
                f"Spindle {get_state().spindle_rpm:.0f} rpm")

    def summary(self) -> list[tuple[str, str]]:
        m, s = self._mode, self._mode.setup
        zc = cfg.Z_PITCH / cfg.Z_MTR_CNT_PER_REV
        length = abs(s.z_end - s.z_start) * zc if s.z_start != s.z_end else None
        return [
            ("Thread", m.current_thread_name),
            ("Pitch", f"{m.thread_pitch_mm:.3f} mm"),
            ("Material", m.current_material),
            ("Tool", m.current_tool),
            ("Measured OD", fmt_len(m.thread_od_nom_mm + s.od_meas_offset)),
            ("Length", fmt_len(length) if length else "\u2014"),
            ("Passes", f"{s.nap} + {s.auto_spring} spring" if s.nap else "\u2014"),
            ("Rec. RPM", f"{s.rpm_actual:.0f}" if s.rpm_actual else "\u2014"),
            ("Thread depth", fmt_len(s.depth_nominal_mm) if s.nap else "\u2014"),
            ("Over wires", fmt_len(m.wire_check()[1])),
        ]
