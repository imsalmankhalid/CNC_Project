"""
Auto-Calibration Screen
=======================
Guided, touch-driven calibration of the X and Z axes against a dial indicator.

    1 MOTOR      the machine moves the slide a known number of steps; you read the
                 real travel on the dial  ->  motor steps per mm
    2 HANDWHEEL  you turn the handwheel a known number of turns; encoder counts
                 are captured automatically  ->  encoder counts per turn, and the
                 DRO value is compared with the dial value
    3 BACKLASH   the slide goes out and back; the dial shows what is left over
    4 REVIEW     proposed values are worked out from the trials; adjust, then APPLY

Sliders, +/- buttons and a keypad (tap a value) are used for every input.  All the
maths lives in core/autocal.py; this file is only the touch UI.

Layout target: 800 x 480.
"""

from __future__ import annotations

import time
from typing import Optional

from PyQt5.QtCore import Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (
    QButtonGroup, QDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QScroller, QSlider, QStackedWidget, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

import config as cfg
from core import autocal, settings_backup, settings_store
from core.autocal import (
    AXES, AxisParams, HandwheelCapture, MM_PER_IN, MoveRunner, TrialSet,
)
from core.state_manager import get_state
from ui.jog_slider import JogSlider
from ui.theme import CLR_ACCENT, CLR_AMBER, CLR_GREEN, CLR_RED, CLR_TEXT

_BTN = "min-height: 38px; font-size: 14px; padding: 0 8px;"
_SMALL_BTN = "min-height: 34px; min-width: 38px; max-width: 46px; font-size: 14px; padding: 0;"
_TEXT = f"color: {CLR_TEXT}; background: transparent;"
_APPLY_CONFIRM_S = 4.0


# ── Reusable inputs ──────────────────────────────────────────────────────────

class KeypadDialog(QDialog):
    """Numeric keypad for typing a value on the touch panel."""

    def __init__(self, title: str, value: float, lo: float, hi: float,
                 decimals: int, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self._lo, self._hi, self._dec = lo, hi, decimals
        self.value: Optional[float] = None
        self._text = ""

        lay = QVBoxLayout(self)
        lay.setSpacing(6)
        head = QLabel(f"{title}   (now {value:.{decimals}f},  allowed {lo:.{decimals}f} .. {hi:.{decimals}f})")
        head.setStyleSheet(f"color: {CLR_TEXT}; font-size: 13px;")
        lay.addWidget(head)
        self._display = QLabel("")
        self._display.setMinimumHeight(40)
        self._display.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self._set_display_style(CLR_ACCENT)
        lay.addWidget(self._display)

        grid = QGridLayout()
        grid.setSpacing(5)
        keys = ["7", "8", "9", "4", "5", "6", "1", "2", "3", ".", "0", "\u232b"]
        for i, key in enumerate(keys):
            b = QPushButton(key)
            b.setStyleSheet("min-height: 44px; min-width: 64px; font-size: 20px;")
            b.clicked.connect(lambda _=False, k=key: self.press(k))
            grid.addWidget(b, i // 3, i % 3)
        lay.addLayout(grid)

        row = QHBoxLayout()
        cancel = QPushButton("CANCEL")
        cancel.setStyleSheet(_BTN)
        cancel.clicked.connect(self.reject)
        ok = QPushButton("OK")
        ok.setStyleSheet(_BTN)
        ok.clicked.connect(self.accept_value)
        row.addWidget(cancel)
        row.addWidget(ok)
        lay.addLayout(row)

    def _set_display_style(self, colour: str) -> None:
        self._display.setStyleSheet(
            f"color: {colour}; font-size: 24px; font-family: Consolas, monospace; "
            f"font-weight: bold; border: 1px solid {CLR_ACCENT}; border-radius: 4px; padding: 2px 8px;")

    def press(self, key: str) -> None:
        if key == "\u232b":
            self._text = self._text[:-1]
        elif key == "." and ("." in self._text):
            return
        elif len(self._text) < 12:
            self._text += key
        self._display.setText(self._text)
        self._set_display_style(CLR_ACCENT)

    def accept_value(self) -> bool:
        try:
            v = float(self._text)
        except ValueError:
            v = None
        if v is None or not (self._lo <= v <= self._hi):
            self._set_display_style(CLR_RED)
            return False
        self.value = v
        self.accept()
        return True


class ValueEditor(QWidget):
    """label | slider | -- - [value] + ++ : slider for a coarse pick, buttons to
    fine-tune (hold to repeat), tap the value to type it on a keypad."""

    changed = pyqtSignal(float)

    def __init__(self, label: str, lo: float, hi: float, step: float, decimals: int = 2,
                 suffix: str = "", coarse: int = 10, slider: bool = True, parent=None) -> None:
        super().__init__(parent)
        self._label_text = label
        self._coarse = coarse
        self._value = lo
        self._guard = False
        self._slider: Optional[QSlider] = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(2)
        lay = QHBoxLayout()
        lay.setSpacing(4)
        outer.addLayout(lay)
        self._label = QLabel(label)
        self._label.setStyleSheet(f"color: {CLR_TEXT}; font-size: 13px; background: transparent;")
        self._label.setMinimumWidth(0)
        if label:
            lay.addWidget(self._label)
            lay.addStretch(1)
        if slider:
            self._slider = JogSlider()
            self._slider.valueChanged.connect(self._on_slider)
            outer.addWidget(self._slider)

        self._btn_dec2 = self._make_btn("\u2212\u2212", -coarse)
        self._btn_dec = self._make_btn("\u2212", -1)
        self._btn_val = QPushButton("")
        self._btn_val.setStyleSheet(
            f"color: {CLR_ACCENT}; font-family: Consolas, monospace; font-size: 15px; "
            "min-height: 34px; min-width: 84px; padding: 0 4px;")
        self._btn_val.clicked.connect(self._open_keypad)
        self._btn_inc = self._make_btn("+", 1)
        self._btn_inc2 = self._make_btn("++", coarse)
        for w in (self._btn_dec2, self._btn_dec, self._btn_val, self._btn_inc, self._btn_inc2):
            lay.addWidget(w)
        self.configure(lo, hi, step, decimals, suffix, value=lo)

    def _make_btn(self, text: str, mult: int) -> QPushButton:
        b = QPushButton(text)
        b.setStyleSheet(_SMALL_BTN)
        b.setAutoRepeat(True)
        b.setAutoRepeatDelay(400)
        b.setAutoRepeatInterval(90)
        b.clicked.connect(lambda _=False, m=mult: self._nudge(m))
        return b

    # -- configuration -------------------------------------------------------

    def configure(self, lo: float, hi: float, step: float, decimals: int, suffix: str,
                  value: Optional[float] = None) -> None:
        self._lo, self._hi = lo, max(hi, lo + step)
        self._step, self._dec, self._suffix = step, decimals, suffix
        if self._slider is not None:
            self._guard = True
            self._slider.setRange(0, max(1, round((self._hi - self._lo) / step)))
            self._guard = False
        self.set_value(self._value if value is None else value)

    def set_label(self, text: str) -> None:
        self._label.setText(text)

    # -- value ---------------------------------------------------------------

    def value(self) -> float:
        return self._value

    def set_value(self, v: float, emit: bool = False) -> None:
        v = round(min(max(v, self._lo), self._hi), self._dec)
        changed = v != self._value
        self._value = v
        self._btn_val.setText(f"{v:.{self._dec}f}{self._suffix}")
        if self._slider is not None:
            self._guard = True
            self._slider.setValue(round((v - self._lo) / self._step))
            self._guard = False
        self._btn_dec.setEnabled(self.isEnabled() and v > self._lo)
        self._btn_dec2.setEnabled(self.isEnabled() and v > self._lo)
        self._btn_inc.setEnabled(self.isEnabled() and v < self._hi)
        self._btn_inc2.setEnabled(self.isEnabled() and v < self._hi)
        if emit and changed:
            self.changed.emit(v)

    def setEnabled(self, enabled: bool) -> None:   # noqa: N802 (Qt naming)
        super().setEnabled(enabled)
        self.set_value(self._value)

    def _nudge(self, mult: int) -> None:
        self.set_value(self._value + mult * self._step, emit=True)

    def _on_slider(self, pos: int) -> None:
        if not self._guard:
            self.set_value(self._lo + pos * self._step, emit=True)

    def _open_keypad(self) -> None:
        dlg = KeypadDialog(self._label_text.strip() or "Value", self._value,
                           self._lo, self._hi, self._dec, self)
        if dlg.exec_() == QDialog.Accepted and dlg.value is not None:
            self.set_value(dlg.value, emit=True)


def _card(title: str) -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName("card")
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(10, 6, 10, 6)
    lay.setSpacing(4)
    head = QLabel(title)
    head.setStyleSheet(f"color: {CLR_ACCENT}; font-size: 15px; font-weight: bold; background: transparent;")
    lay.addWidget(head)
    return frame, lay


def _label(text: str = "", size: int = 13, wrap: bool = True, bold: bool = False) -> QLabel:
    lbl = QLabel(text)
    lbl.setWordWrap(wrap)
    lbl.setStyleSheet(f"{_TEXT} font-size: {size}px;{' font-weight: bold;' if bold else ''}")
    return lbl


def _button(text: str, checkable: bool = False) -> QPushButton:
    b = QPushButton(text)
    b.setStyleSheet(_BTN)
    b.setCheckable(checkable)
    return b


def _colour(lbl: QLabel, colour: str, size: int = 13) -> None:
    lbl.setStyleSheet(f"color: {colour}; background: transparent; font-size: {size}px;")


# ── The screen ───────────────────────────────────────────────────────────────

class AutoCalScreen(QWidget):
    exit_requested = pyqtSignal()

    RAMP_STEPS = 300          # test-move ramp length (tests set 0 for speed)
    SETTLE_MS = 800           # let the motor catch up before the handwheel capture freezes
    BACKLASH_PAUSE_S = 0.3    # pause between the "out" and the "back" move

    PAGES = ("1  MOTOR", "2  HANDWHEEL", "3  BACKLASH", "4  REVIEW", "5  MACHINE", "6  BACKUPS")

    def __init__(self, hw, parent=None) -> None:
        super().__init__(parent)
        self._hw = hw
        self._st = get_state()
        self._axis = "z"
        self._inch = not self._st.unit_mm
        self._trials = {a: TrialSet() for a in AXES}
        self._before: dict[str, AxisParams] = {}
        self._entered = False
        self._saved_jog: Optional[tuple[float, float]] = None

        self._runner: Optional[MoveRunner] = None
        self._kind = ""                       # "takeup" | "motor" | "backlash"
        self._queue: list[int] = []
        self._next_at = 0.0
        self._last_dir = {a: 0 for a in AXES}  # direction the screw was last driven
        self._motor = {"dir": 1, "steps": 0, "ran": False}
        self._bl = {"dir": 1, "steps": 0, "ran": False}
        self._capture = HandwheelCapture(hw, self._st, self._axis)
        self._hw_frozen = False
        self._apply_armed_at = 0.0
        self._prop: Optional[autocal.Proposal] = None

        self._takeup_dir = 1

        self._build_ui()
        self._apply_units()
        self._tabs[0].setChecked(True)
        self._set_axis("z")

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(50)

    # ── Life-cycle ────────────────────────────────────────────────────────────

    def enter(self) -> None:
        """Call when the screen is shown: snapshot values, jog 1x, DRO mode."""
        if self._entered:
            return
        self._entered = True
        self._before = {a: autocal.current_params(a) for a in AXES}
        self._saved_jog = (self._st.jog_ratio_x, self._st.jog_ratio_z)
        self._st.jog_ratio_x = self._st.jog_ratio_z = 1.0   # steps/count is then exactly as calibrated
        self._st.mode = 0
        if self._inch == self._st.unit_mm:       # DRO unit changed since last time
            self._inch = not self._st.unit_mm
            self._apply_units()
        self._refresh_all()
        self._say("Pick X or Z, then work through the numbered pages.  "
                  "A dial indicator on the slide is needed.")

    def leave(self) -> None:
        """Call when the screen is left: stop motors, restore the jog ratios."""
        if self._runner is not None:
            self._runner.abort()
            self._runner.join(2.0)
        self._queue.clear()
        self._kind = ""
        self._st.motion_hold = False
        if self._saved_jog is not None:
            self._st.jog_ratio_x, self._st.jog_ratio_z = self._saved_jog
            self._saved_jog = None
        self._entered = False

    def showEvent(self, event) -> None:   # noqa: N802 (Qt naming)
        self.enter()
        super().showEvent(event)

    def hideEvent(self, event) -> None:   # noqa: N802 (Qt naming)
        self.leave()
        super().hideEvent(event)

    def _on_exit(self) -> None:
        self.leave()
        self.exit_requested.emit()

    # ── Units ─────────────────────────────────────────────────────────────────

    def _d(self, mm: float) -> float:
        return mm / MM_PER_IN if self._inch else mm

    def _mm(self, v: float) -> float:
        return v * MM_PER_IN if self._inch else v

    @property
    def _unit(self) -> str:
        return "in" if self._inch else "mm"

    @property
    def _dec(self) -> int:
        return 4 if self._inch else 3

    def _fmt(self, mm: float, sign: bool = False) -> str:
        return f"{self._d(mm):{'+' if sign else ''}.{self._dec}f} {self._unit}"

    # ── UI construction ───────────────────────────────────────────────────────

    HELP_TOPICS = ("cal_motor", "cal_handwheel", "cal_backlash", "cal_review", "cal_machine", "cal_backup")

    def help_topic(self) -> str:
        return self.HELP_TOPICS[min(self._pages.currentIndex(), len(self.HELP_TOPICS) - 1)]

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 6, 8, 6)
        root.setSpacing(5)

        # Header: title, axis, units, DRO
        head = QHBoxLayout()
        head.setSpacing(6)
        title = QLabel("AUTO CALIBRATION")
        title.setStyleSheet(f"color: {CLR_ACCENT}; font-size: 18px; font-weight: bold;")
        head.addWidget(title)
        head.addSpacing(10)
        self._axis_group = QButtonGroup(self)
        self._axis_group.setExclusive(True)
        self._axis_btns = {}
        for a in ("x", "z"):
            b = _button(f"{a.upper()} AXIS", checkable=True)
            b.setMinimumWidth(92)
            self._axis_group.addButton(b)
            self._axis_btns[a] = b
            b.clicked.connect(lambda _=False, ax=a: self._set_axis(ax))
            head.addWidget(b)
        self._btn_units = _button("UNITS")
        self._btn_units.clicked.connect(self._toggle_units)
        head.addWidget(self._btn_units)
        head.addStretch(1)
        self._dro_lbl = QLabel("")
        self._dro_lbl.setStyleSheet(f"color: {CLR_ACCENT}; font-family: Consolas, monospace; font-size: 15px; font-weight: bold;")
        head.addWidget(self._dro_lbl)
        from ui.help import help_button
        head.addWidget(help_button(self.help_topic, w=40, h=40))
        root.addLayout(head)

        # Page tabs
        tabs = QHBoxLayout()
        tabs.setSpacing(5)
        self._tab_group = QButtonGroup(self)
        self._tab_group.setExclusive(True)
        self._tabs = []
        for i, name in enumerate(self.PAGES):
            b = _button(name, checkable=True)
            self._tab_group.addButton(b)
            b.clicked.connect(lambda _=False, idx=i: self._show_page(idx))
            tabs.addWidget(b, stretch=1)
            self._tabs.append(b)
        root.addLayout(tabs)

        self._pages = QStackedWidget()
        self._pages.addWidget(self._build_motor_page())
        self._pages.addWidget(self._build_handwheel_page())
        self._pages.addWidget(self._build_backlash_page())
        self._pages.addWidget(self._build_review_page())
        self._pages.addWidget(self._build_machine_page())
        self._pages.addWidget(self._build_backup_page())
        root.addWidget(self._pages, stretch=1)

        # Footer: instruction, status, STOP / EXIT
        foot = QHBoxLayout()
        foot.setSpacing(8)
        msgs = QVBoxLayout()
        msgs.setSpacing(0)
        self._hint = _label("", 14)
        self._hint.setMinimumHeight(38)
        self._status = _label("", 13)
        self._status.setMinimumHeight(18)
        msgs.addWidget(self._hint)
        msgs.addWidget(self._status)
        foot.addLayout(msgs, stretch=1)
        self._btn_stop = QPushButton("STOP")
        self._btn_stop.setObjectName("danger_btn")
        self._btn_stop.setStyleSheet("min-height: 44px; min-width: 90px; font-size: 16px;")
        self._btn_stop.clicked.connect(self._on_stop)
        foot.addWidget(self._btn_stop)
        self._btn_exit = _button("\u2190 EXIT")
        self._btn_exit.setStyleSheet("min-height: 44px; min-width: 90px; font-size: 15px;")
        self._btn_exit.clicked.connect(self._on_exit)
        foot.addWidget(self._btn_exit)
        root.addLayout(foot)

    # -- page 1: motor --------------------------------------------------------

    def _dir_buttons(self, on_change) -> tuple[QHBoxLayout, QButtonGroup, dict]:
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(_label("Move", 13, wrap=False))
        group = QButtonGroup(self)
        group.setExclusive(True)
        btns = {}
        for sign, text in ((1, "+  direction"), (-1, "\u2212  direction")):
            b = _button(text, checkable=True)
            group.addButton(b)
            btns[sign] = b
            b.clicked.connect(lambda _=False, s=sign: on_change(s))
            row.addWidget(b)
        btns[1].setChecked(True)
        return row, group, btns

    def _build_motor_page(self) -> QWidget:
        page = QWidget()
        lay = QHBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        left, ll = _card("A  MACHINE MOVES THE SLIDE")
        row, self._motor_dir_group, self._motor_dir_btns = self._dir_buttons(self._on_motor_dir)
        ll.addLayout(row)
        self._motor_dist = ValueEditor("Distance", 1, 25, 0.5, 1, " mm", slider=True)
        self._motor_dist.changed.connect(lambda _v: self._refresh_motor())
        self._motor_rate = ValueEditor("Speed", 200, cfg.AUTOCAL_RATE_MAX_SPS, 100, 0, " sps", slider=True)
        self._motor_rate.set_value(cfg.AUTOCAL_RATE_SPS)
        ll.addWidget(self._motor_dist)
        ll.addWidget(self._motor_rate)
        self._motor_cmd = _label("", 13)
        ll.addWidget(self._motor_cmd)
        btns = QHBoxLayout()
        self._btn_motor_takeup = _button("1  TAKE UP SLACK")
        self._btn_motor_takeup.clicked.connect(self._on_motor_takeup)
        self._btn_motor_run = _button("2  RUN MOVE")
        self._btn_motor_run.clicked.connect(self._on_motor_run)
        btns.addWidget(self._btn_motor_takeup)
        btns.addWidget(self._btn_motor_run)
        ll.addLayout(btns)
        ll.addStretch(1)
        lay.addWidget(left, stretch=1)

        right, rl = _card("B  READ THE DIAL")
        self._motor_dro = _label("", 15, bold=True)
        rl.addWidget(self._motor_dro)
        self._motor_dial = ValueEditor("Dial reads", 0, 1, 0.001, 3, " mm", slider=True)
        self._motor_dial.changed.connect(lambda _v: self._refresh_motor())
        rl.addWidget(self._motor_dial)
        self._motor_result = _label("", 13)
        rl.addWidget(self._motor_result)
        btns = QHBoxLayout()
        self._btn_motor_add = _button("ADD TRIAL")
        self._btn_motor_add.clicked.connect(self._on_motor_add)
        self._btn_motor_clear = _button("CLEAR")
        self._btn_motor_clear.clicked.connect(lambda: self._clear_trials("motor"))
        btns.addWidget(self._btn_motor_add)
        btns.addWidget(self._btn_motor_clear)
        rl.addLayout(btns)
        self._motor_summary = _label("", 13)
        rl.addWidget(self._motor_summary)
        rl.addStretch(1)
        lay.addWidget(right, stretch=1)
        return page

    # -- page 2: handwheel ----------------------------------------------------

    def _build_handwheel_page(self) -> QWidget:
        page = QWidget()
        lay = QHBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        left, ll = _card("A  TURN THE HANDWHEEL")
        ll.addWidget(_label("Zero the dial and mark the handwheel.  Press START, turn it "
                            "slowly, stop exactly back on the mark, press DONE.", 13))
        self._hw_live = _label("", 14, bold=True)
        ll.addWidget(self._hw_live)
        btns = QHBoxLayout()
        self._btn_hw_start = _button("1  START")
        self._btn_hw_start.clicked.connect(self._on_hw_start)
        self._btn_hw_done = _button("2  DONE")
        self._btn_hw_done.clicked.connect(self._on_hw_done)
        btns.addWidget(self._btn_hw_start)
        btns.addWidget(self._btn_hw_done)
        ll.addLayout(btns)
        self._hw_turns = ValueEditor("Turns made", 0.25, 3.0, 0.05, 2, "", coarse=5, slider=True)
        self._hw_turns.set_value(1.0)
        self._hw_turns.changed.connect(lambda _v: self._refresh_hw())
        ll.addWidget(self._hw_turns)
        ll.addStretch(1)
        lay.addWidget(left, stretch=1)

        right, rl = _card("B  READ THE DIAL")
        self._hw_dial = ValueEditor("Dial reads", 0, 1, 0.001, 3, " mm", slider=True)
        self._hw_dial.changed.connect(lambda _v: self._refresh_hw())
        rl.addWidget(self._hw_dial)
        self._hw_result = _label("", 13)
        rl.addWidget(self._hw_result)
        btns = QHBoxLayout()
        self._btn_hw_add = _button("ADD TRIAL")
        self._btn_hw_add.clicked.connect(self._on_hw_add)
        self._btn_hw_clear = _button("CLEAR")
        self._btn_hw_clear.clicked.connect(lambda: self._clear_trials("handwheel"))
        btns.addWidget(self._btn_hw_add)
        btns.addWidget(self._btn_hw_clear)
        rl.addLayout(btns)
        self._hw_summary = _label("", 13)
        rl.addWidget(self._hw_summary)
        rl.addStretch(1)
        lay.addWidget(right, stretch=1)
        return page

    # -- page 3: backlash -----------------------------------------------------

    def _build_backlash_page(self) -> QWidget:
        page = QWidget()
        lay = QHBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        left, ll = _card("A  OUT AND BACK")
        row, self._bl_dir_group, self._bl_dir_btns = self._dir_buttons(self._on_bl_dir)
        ll.addLayout(row)
        self._bl_dist = ValueEditor("Distance", 0.5, 5, 0.25, 2, " mm", slider=True)
        self._bl_dist.set_value(1.0)
        ll.addWidget(self._bl_dist)
        ll.addWidget(_label("Take up the slack, zero the dial, then the slide goes out and "
                            "comes back to the same step count.", 13))
        btns = QHBoxLayout()
        self._btn_bl_takeup = _button("1  TAKE UP SLACK")
        self._btn_bl_takeup.clicked.connect(self._on_bl_takeup)
        self._btn_bl_run = _button("2  OUT AND BACK")
        self._btn_bl_run.clicked.connect(self._on_bl_run)
        btns.addWidget(self._btn_bl_takeup)
        btns.addWidget(self._btn_bl_run)
        ll.addLayout(btns)
        ll.addStretch(1)
        lay.addWidget(left, stretch=1)

        right, rl = _card("B  READ THE DIAL")
        self._bl_dial = ValueEditor("Left over", 0, 2, 0.001, 3, " mm", slider=True)
        self._bl_dial.changed.connect(lambda _v: self._refresh_backlash())
        rl.addWidget(self._bl_dial)
        self._bl_result = _label("", 13)
        rl.addWidget(self._bl_result)
        btns = QHBoxLayout()
        self._btn_bl_add = _button("ADD TRIAL")
        self._btn_bl_add.clicked.connect(self._on_bl_add)
        self._btn_bl_clear = _button("CLEAR")
        self._btn_bl_clear.clicked.connect(lambda: self._clear_trials("backlash"))
        btns.addWidget(self._btn_bl_add)
        btns.addWidget(self._btn_bl_clear)
        rl.addLayout(btns)
        self._bl_summary = _label("", 13)
        rl.addWidget(self._bl_summary)
        rl.addStretch(1)
        lay.addWidget(right, stretch=1)
        return page

    # -- page 4: review / apply ----------------------------------------------

    _ROWS = (("steps_per_mm", "Motor steps per mm"),
             ("enc_per_rev", "Encoder counts per turn"),
             ("handwheel_mm", "Handwheel travel per turn"))

    def _build_review_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(5)

        card, cl = _card("PROPOSED VALUES   (tap a value to type it, or use + / \u2212)")
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(3)
        for col, text in enumerate(("", "NOW", "NEW", "CHANGE", "USE")):
            grid.addWidget(_label(text, 12, wrap=False, bold=True), 0, col)
        self._rv_now, self._rv_new, self._rv_chg, self._rv_use = {}, {}, {}, {}
        for r, (key, name) in enumerate(self._ROWS, start=1):
            grid.addWidget(_label(name, 13, wrap=False), r, 0)
            self._rv_now[key] = _label("", 13, wrap=False)
            grid.addWidget(self._rv_now[key], r, 1)
            ed = ValueEditor("", 1, 2, 1, 1, "", coarse=10, slider=False)
            ed.changed.connect(lambda _v: self._review_changed())
            self._rv_new[key] = ed
            grid.addWidget(ed, r, 2)
            self._rv_chg[key] = _label("", 13, wrap=False)
            grid.addWidget(self._rv_chg[key], r, 3)
            use = _button("", checkable=True)
            use.setStyleSheet("min-height: 34px; min-width: 52px; font-size: 13px;")
            use.toggled.connect(lambda _c: self._review_changed())
            self._rv_use[key] = use
            grid.addWidget(use, r, 4)
        grid.setColumnStretch(2, 1)
        cl.addLayout(grid)
        self._rv_info = _label("", 13)
        cl.addWidget(self._rv_info)
        lay.addWidget(card)

        self._rv_notes = _label("", 13)
        lay.addWidget(self._rv_notes, stretch=1)

        btns = QHBoxLayout()
        self._btn_apply = _button("\u2713  APPLY")
        self._btn_apply.clicked.connect(self._on_apply)
        self._btn_revert = _button("REVERT TO START")
        self._btn_revert.clicked.connect(self._on_revert)
        self._btn_reset = _button("DISCARD TRIALS")
        self._btn_reset.clicked.connect(lambda: self._clear_trials("all"))
        for b in (self._btn_apply, self._btn_revert, self._btn_reset):
            btns.addWidget(b)
        lay.addLayout(btns)
        return page

    # ── Axis / units / pages ──────────────────────────────────────────────────

    def _show_page(self, idx: int) -> None:
        self._pages.setCurrentIndex(idx)
        self._tabs[idx].setChecked(True)
        self._refresh_all()
        self._say({0: "Take up the slack, zero the dial, run the move, then type what the dial reads.",
                   1: "Zero the dial, mark the handwheel, press START, turn, press DONE.",
                   2: "Optional: measures the play in the screw so it can be recorded.",
                   3: "Check the proposed values, untick any you do not want, then APPLY.",
                   4: "Both axes: feed knob range and the C391 gauge offset. Each SAVE is kept for the next start.",
                   5: "Every calibration or settings save is kept as a version. Pick one to see what differs, "
                      "then RESTORE."}[idx])
        if idx == 5:
            self._refresh_backups()

    def _set_axis(self, axis: str) -> None:
        self._abort_motion()
        self._axis = axis
        self._axis_btns[axis].setChecked(True)
        self._capture = HandwheelCapture(self._hw, self._st, axis)
        self._hw_frozen = False
        self._motor["ran"] = self._bl["ran"] = False
        self._refresh_all()

    def _toggle_units(self) -> None:
        keep = {"motor": self._mm(self._motor_dist.value()), "bl": self._mm(self._bl_dist.value())}
        self._inch = not self._inch
        self._apply_units(keep)
        self._refresh_all()

    def _apply_units(self, keep: Optional[dict] = None) -> None:
        """Re-range every length editor for the chosen unit.  *keep* = test lengths in mm."""
        keep = keep or {"motor": cfg.AUTOCAL_TEST_MM, "bl": 1.0}
        self._btn_units.setText("UNITS: inch" if self._inch else "UNITS: mm")
        u, dec = f" {self._unit}", self._dec
        fine = 0.0001 if self._inch else 0.001
        self._motor_dist.configure(self._d(1.0), self._d(cfg.AUTOCAL_TEST_MM_MAX),
                                   0.01 if self._inch else 0.5, 2 if self._inch else 1, u,
                                   value=self._d(keep["motor"]))
        self._bl_dist.configure(self._d(0.5), self._d(5.0), 0.01 if self._inch else 0.25, 2, u,
                                value=self._d(keep["bl"]))
        self._motor_dial.configure(0, self._d(1.0), fine, dec, u)
        self._hw_dial.configure(0, self._d(1.0), fine, dec, u)
        self._bl_dial.configure(0, self._d(2.0), fine, dec, u)
        self._rv_new["handwheel_mm"].configure(
            self._d(autocal.HANDWHEEL_MM_RANGE[0]), self._d(autocal.HANDWHEEL_MM_RANGE[1]),
            0.001 if self._inch else 0.01, dec, "")

    # ── Footer helpers ────────────────────────────────────────────────────────

    def _say(self, text: str, level: str = "info") -> None:
        colour = {"info": CLR_TEXT, "ok": CLR_GREEN, "warn": CLR_AMBER, "error": CLR_RED}[level]
        self._hint.setText(text)
        _colour(self._hint, colour, 14)

    def _params(self) -> AxisParams:
        return autocal.current_params(self._axis)

    @property
    def _busy(self) -> bool:
        return bool(self._queue) or (self._runner is not None and self._runner.running)

    # ── Motion sequencing (take-up / test moves) ──────────────────────────────

    def _begin(self, kind: str, moves: list[int]) -> None:
        reason = autocal.block_reason(self._st)
        if reason:
            self._say(reason, "warn")
            return
        self._kind = kind
        self._queue = list(moves)
        self._start_next()

    def _start_next(self) -> None:
        steps = self._queue.pop(0)
        self._runner = MoveRunner(self._hw, self._st, self._axis)
        self._runner.start(steps, self._motor_rate.value(), ramp_steps=self.RAMP_STEPS)
        if self._runner.error and not self._runner.running:
            self._on_sequence_done()

    def _abort_motion(self) -> None:
        if self._runner is not None:
            self._runner.abort()
            self._runner.join(2.0)
        self._queue.clear()
        self._kind = ""

    def _on_stop(self) -> None:
        self._abort_motion()
        self._st.motion_hold = False
        self._say("Stopped.", "warn")
        self._refresh_all()

    def _on_sequence_done(self) -> None:
        kind, err = self._kind, (self._runner.error if self._runner else None)
        self._kind = ""
        self._queue.clear()
        if err:
            self._say(f"Move stopped: {err}.  Check the slide, then try again.", "error")
            self._refresh_all()
            return
        if kind == "takeup":
            self._last_dir[self._axis] = self._takeup_dir
            self._say("Slack taken up.  Now zero the dial and press the RUN button.", "ok")
        elif kind == "motor":
            self._motor["ran"] = True
            self._last_dir[self._axis] = self._motor["dir"]
            exp = abs(self._motor["steps"]) / self._params().steps_per_mm
            self._motor_dial.configure(self._d(0.5 * exp), self._d(1.5 * exp),
                                       0.0001 if self._inch else 0.001, self._dec,
                                       f" {self._unit}", value=self._d(exp))
            self._say("Done.  Read the dial and enter the value on the right "
                      "(slide the slider, +/\u2212, or tap the number).", "ok")
        elif kind == "backlash":
            self._bl["ran"] = True
            self._last_dir[self._axis] = -self._bl["dir"]
            self._bl_dial.set_value(0.0)
            self._say("Back at the start.  Enter how far the needle is from ZERO "
                      "(0 if it is exactly on zero).", "ok")
        self._refresh_all()

    # ── Page 1: motor ─────────────────────────────────────────────────────────

    def _on_motor_dir(self, sign: int) -> None:
        self._motor["dir"] = sign
        self._motor["ran"] = False
        self._refresh_all()

    def _motor_move_steps(self) -> int:
        return round(self._mm(self._motor_dist.value()) * self._params().steps_per_mm)

    def _need_takeup(self, sign: int) -> bool:
        return self._last_dir[self._axis] != sign

    def _on_motor_takeup(self) -> None:
        self._motor["ran"] = False
        self._takeup_dir = self._motor["dir"]
        self._begin("takeup", [self._motor["dir"] * cfg.AUTOCAL_PRELOAD_STEPS])

    def _on_motor_run(self) -> None:
        if self._need_takeup(self._motor["dir"]):
            self._say("Take up the slack in this direction first (button 1).", "warn")
            return
        steps = self._motor["dir"] * self._motor_move_steps()
        self._motor["steps"] = steps
        self._motor["ran"] = False
        self._begin("motor", [steps])

    def _motor_dial_mm(self) -> float:
        return self._mm(self._motor_dial.value())

    def _on_motor_add(self) -> None:
        if not self._motor["ran"]:
            self._say("Run the move first.", "warn")
            return
        try:
            t = self._trials[self._axis].add_motor(self._motor["dir"], self._motor["steps"],
                                                   self._motor_dial_mm())
        except ValueError as exc:
            self._say(str(exc), "error")
            return
        self._motor["ran"] = False
        self._say(f"Trial saved: {t.steps_per_mm:.1f} steps/mm.  Zero the dial and repeat "
                  "(other direction is a good check), or open 4 REVIEW.", "ok")
        self._refresh_all()

    def _refresh_motor(self) -> None:
        p = self._params()
        sign = self._motor["dir"]
        self._motor_dir_btns[sign].setChecked(True)
        n = self._motor_move_steps()
        self._motor_cmd.setText(f"= {n} steps  ({self._fmt(n / p.steps_per_mm)} on the DRO)")
        free = not self._busy and autocal.block_reason(self._st) is None
        self._btn_motor_takeup.setEnabled(free)
        self._btn_motor_run.setEnabled(free and not self._need_takeup(sign))
        ran = self._motor["ran"]
        self._motor_dial.setEnabled(ran)
        self._btn_motor_add.setEnabled(ran)
        if ran:
            steps = abs(self._motor["steps"])
            dro = steps / p.steps_per_mm
            actual = self._motor_dial_mm()
            self._motor_dro.setText(f"DRO shows  {self._fmt(dro)}")
            if actual > 0:
                err = (dro - actual) / actual * 100.0
                colour = CLR_GREEN if abs(err) < 0.5 else CLR_AMBER
                self._motor_result.setText(
                    f"Dial {self._fmt(actual)}  \u2192  DRO is {err:+.2f}% off\n"
                    f"This trial: {steps / actual:.1f} steps/mm  (now {p.steps_per_mm:.1f})")
                _colour(self._motor_result, colour)
        else:
            self._motor_dro.setText("DRO shows  \u2014")
            self._motor_result.setText("Run a move to compare the DRO with the dial.")
            _colour(self._motor_result, CLR_TEXT)
        self._motor_summary.setText(self._summary("motor"))

    # ── Page 2: handwheel ─────────────────────────────────────────────────────

    def _on_hw_start(self) -> None:
        reason = autocal.block_reason(self._st)
        if reason:
            self._say(reason, "warn")
            return
        self._hw_frozen = False
        self._capture.arm()
        self._say("Capturing - turn the handwheel slowly, then press DONE.", "info")
        self._refresh_all()

    def _on_hw_done(self) -> None:
        if not self._capture.armed:
            self._say("Press START first.", "warn")
            return
        self._btn_hw_done.setEnabled(False)
        self._say("Letting the motor catch up...", "info")
        QTimer.singleShot(self.SETTLE_MS, self._hw_freeze)

    def _hw_freeze(self) -> None:
        if not self._capture.armed:
            return
        d_enc, d_steps = self._capture.freeze()
        if d_enc == 0 or d_steps == 0:
            self._say("The encoder or the motor did not move - check the handwheel and try again.", "error")
            self._refresh_all()
            return
        self._hw_frozen = True
        dro = abs(d_steps) / self._params().steps_per_mm
        self._hw_dial.configure(self._d(0.5 * dro), self._d(1.5 * dro),
                                0.0001 if self._inch else 0.001, self._dec,
                                f" {self._unit}", value=self._d(dro))
        self._say("Captured.  Enter how many turns you made (1.00 if back on the mark) and the "
                  "dial reading.", "ok")
        self._refresh_all()

    def _on_hw_add(self) -> None:
        if not self._hw_frozen:
            self._say("Capture a turn first (START ... DONE).", "warn")
            return
        d_enc, d_steps = self._capture.live()
        p = self._params()
        try:
            t = self._trials[self._axis].add_handwheel(
                1 if d_steps > 0 else -1, d_enc, d_steps, self._hw_turns.value(),
                self._mm(self._hw_dial.value()), abs(d_steps) / p.steps_per_mm,
                expected_steps=abs(d_enc) * p.steps_per_enc_count)
        except ValueError as exc:
            self._say(str(exc), "error")
            return
        self._hw_frozen = False
        self._capture = HandwheelCapture(self._hw, self._st, self._axis)
        self._say(f"Trial saved: {t.enc_per_rev:.1f} counts/turn.  Repeat the other way "
                  "round, or open 4 REVIEW.", "ok")
        self._refresh_all()

    def _refresh_hw(self) -> None:
        p = self._params()
        d_enc, d_steps = self._capture.live()
        dro = d_steps / p.steps_per_mm
        self._hw_live.setText(f"Encoder {d_enc:+d}   Motor {d_steps:+d}\nDRO {self._fmt(dro, True)}")
        free = autocal.block_reason(self._st) is None
        self._btn_hw_start.setEnabled(free and not self._busy)
        self._btn_hw_done.setEnabled(self._capture.armed)
        self._hw_dial.setEnabled(self._hw_frozen)
        self._btn_hw_add.setEnabled(self._hw_frozen)
        if self._hw_frozen:
            turns, actual = self._hw_turns.value(), self._mm(self._hw_dial.value())
            if actual > 0:
                err = (abs(dro) - actual) / actual * 100.0
                self._hw_result.setText(
                    f"{abs(d_enc) / turns:.1f} counts per turn  (now {p.enc_per_rev:.1f})\n"
                    f"Real {self._fmt(actual / turns)} per turn\n"
                    f"DRO {self._fmt(abs(dro))} vs dial {self._fmt(actual)}: {err:+.2f}%")
                _colour(self._hw_result, CLR_GREEN if abs(err) < 0.5 else CLR_AMBER)
        else:
            self._hw_result.setText("Capture a turn to compare the DRO with the dial.")
            _colour(self._hw_result, CLR_TEXT)
        self._hw_summary.setText(self._summary("handwheel"))

    # ── Page 3: backlash ──────────────────────────────────────────────────────

    def _on_bl_dir(self, sign: int) -> None:
        self._bl["dir"] = sign
        self._bl["ran"] = False
        self._refresh_all()

    def _on_bl_takeup(self) -> None:
        self._bl["ran"] = False
        self._takeup_dir = self._bl["dir"]
        self._begin("takeup", [self._bl["dir"] * cfg.AUTOCAL_PRELOAD_STEPS])

    def _on_bl_run(self) -> None:
        if self._need_takeup(self._bl["dir"]):
            self._say("Take up the slack in this direction first (button 1).", "warn")
            return
        n = round(self._mm(self._bl_dist.value()) * self._params().steps_per_mm)
        self._bl["steps"] = n
        self._bl["ran"] = False
        self._begin("backlash", [self._bl["dir"] * n, -self._bl["dir"] * n])

    def _on_bl_add(self) -> None:
        if not self._bl["ran"]:
            self._say("Run the out-and-back move first.", "warn")
            return
        try:
            t = self._trials[self._axis].add_backlash(self._bl["steps"], self._mm(self._bl_dial.value()))
        except ValueError as exc:
            self._say(str(exc), "error")
            return
        self._bl["ran"] = False
        self._say(f"Trial saved: backlash {self._fmt(t.residual_mm)}.", "ok")
        self._refresh_all()

    def _refresh_backlash(self) -> None:
        sign = self._bl["dir"]
        self._bl_dir_btns[sign].setChecked(True)
        free = not self._busy and autocal.block_reason(self._st) is None
        self._btn_bl_takeup.setEnabled(free)
        self._btn_bl_run.setEnabled(free and not self._need_takeup(sign))
        ran = self._bl["ran"]
        self._bl_dial.setEnabled(ran)
        self._btn_bl_add.setEnabled(ran)
        p = self._params()
        if ran:
            mm = self._mm(self._bl_dial.value())
            self._bl_result.setText(f"Backlash {self._fmt(mm)}  \u2248 {mm * p.steps_per_mm:.0f} motor steps")
        else:
            saved = autocal.saved_backlash_mm(self._axis)
            self._bl_result.setText("Saved backlash: " + (self._fmt(saved) if saved is not None else "none yet"))
        _colour(self._bl_result, CLR_TEXT)
        self._bl_summary.setText(self._summary("backlash"))

    # ── Trials ────────────────────────────────────────────────────────────────

    def _summary(self, kind: str) -> str:
        ts = self._trials[self._axis]
        if kind == "motor" and ts.motor:
            v = [t.steps_per_mm for t in ts.motor]
            return (f"Trials: {len(v)}   mean {sum(v) / len(v):.1f} steps/mm   "
                    f"spread {autocal.spread_pct(v):.1f}%")
        if kind == "handwheel" and ts.handwheel:
            v = [t.enc_per_rev for t in ts.handwheel]
            return (f"Trials: {len(v)}   mean {sum(v) / len(v):.1f} counts/turn   "
                    f"spread {autocal.spread_pct(v):.1f}%")
        if kind == "backlash" and ts.backlash:
            v = [t.residual_mm for t in ts.backlash]
            return f"Trials: {len(v)}   mean {self._fmt(sum(v) / len(v))}"
        return "No trials yet."

    def _clear_trials(self, kind: str) -> None:
        ts = self._trials[self._axis]
        if kind == "all":
            ts.clear()
        else:
            getattr(ts, kind).clear()
        self._say("Trials cleared.", "info")
        self._refresh_all()

    # ── Page 4: review / apply ────────────────────────────────────────────────

    def _row_fmt(self, key: str, v: float) -> str:
        if key == "steps_per_mm":
            return f"{v:.1f}"
        if key == "enc_per_rev":
            return f"{v:.0f}"
        return f"{self._d(v):.{self._dec}f} {self._unit}"

    def _refresh_review(self) -> None:
        cur = self._params()
        prop = autocal.build_proposal(self._axis, self._trials[self._axis], cur)
        self._prop = prop
        proposed = {"steps_per_mm": prop.steps_per_mm, "enc_per_rev": prop.enc_per_rev,
                    "handwheel_mm": None}
        rng = {"steps_per_mm": (autocal.STEPS_PER_MM_RANGE, 0.1, 1),
               "enc_per_rev": (autocal.ENC_PER_REV_RANGE, 1.0, 0)}
        for key, _name in self._ROWS:
            now = getattr(cur, key)
            self._rv_now[key].setText(self._row_fmt(key, now))
            ed, use = self._rv_new[key], self._rv_use[key]
            if key in rng:
                (lo, hi), step, dec = rng[key]
                ed.configure(lo, hi, step, dec, "", value=proposed[key] or now)
            else:
                ed.set_value(self._d(now))
            use.blockSignals(True)
            use.setChecked(proposed[key] is not None and abs(proposed[key] / now - 1) * 100 >= autocal.SIGNIFICANT_PCT)
            use.blockSignals(False)
        self._review_changed()

    def _review_params(self) -> AxisParams:
        cur = self._params()
        vals = {}
        for key, _n in self._ROWS:
            v = self._rv_new[key].value()
            if key == "handwheel_mm":
                v = self._mm(v)
            vals[key] = v if self._rv_use[key].isChecked() else getattr(cur, key)
        return AxisParams(vals["steps_per_mm"], vals["enc_per_rev"], vals["handwheel_mm"])

    def _review_changed(self) -> None:
        cur, new = self._params(), self._review_params()
        for key, _n in self._ROWS:
            a, b = getattr(cur, key), getattr(new, key)
            pct = (b / a - 1.0) * 100.0 if a else 0.0
            self._rv_chg[key].setText(f"{pct:+.2f}%")
            _colour(self._rv_chg[key], CLR_TEXT if abs(pct) < 0.05 else CLR_AMBER)
            self._rv_use[key].setText("USE" if self._rv_use[key].isChecked() else "SKIP")
        errors, warnings = autocal.validate(self._axis, new, cur)
        notes = [f"\u2715 {e}" for e in errors] + [f"\u25b2 {w}" for w in warnings]
        if self._prop:
            notes += [f"\u25b2 {w}" for w in self._prop.warnings]
            if self._prop.backlash_mm is not None:
                bl = self._prop.backlash_mm
                self._rv_info.setText(
                    f"{new.steps_per_enc_count:.2f} motor steps per encoder count  |  "
                    f"backlash {self._fmt(bl)} \u2248 {bl * new.steps_per_mm:.0f} steps (recorded)")
            else:
                self._rv_info.setText(f"{new.steps_per_enc_count:.2f} motor steps per encoder count")
        if not notes:
            notes = ["No problems found." if not self._trials[self._axis].empty
                     else "No trials yet - values shown are the current ones."]
        self._rv_notes.setText("<br>".join(notes[:4]))
        has_warn = bool(warnings or (self._prop and self._prop.warnings))
        _colour(self._rv_notes, CLR_RED if errors else CLR_AMBER if has_warn else CLR_TEXT)
        changed = any(abs(getattr(new, k) / getattr(cur, k) - 1) * 100 >= 0.001 for k, _n in self._ROWS)
        self._btn_apply.setEnabled(changed and not errors)
        self._btn_apply.setText("\u2713  APPLY")
        self._apply_armed_at = 0.0

    def _on_apply(self) -> None:
        now = time.monotonic()
        if now - self._apply_armed_at > _APPLY_CONFIRM_S or not self._apply_armed_at:
            self._apply_armed_at = now
            self._btn_apply.setText("TAP AGAIN TO CONFIRM")
            self._say("Apply changes the DRO scale and handwheel following immediately "
                      "and saves them for the next start.", "warn")
            return
        self._apply_armed_at = 0.0
        new = self._review_params()
        try:
            autocal.apply_params(self._axis, new, trials=self._trials[self._axis].as_dict())
        except ValueError as exc:
            self._say(str(exc), "error")
            return
        if self._prop and self._prop.backlash_mm is not None:
            autocal.save_backlash_mm(self._axis, self._prop.backlash_mm)
        self._trials[self._axis].clear()
        self._motor["ran"] = self._bl["ran"] = False
        self._say(f"{self._axis.upper()} calibration applied and saved.  Run a MOTOR test again: "
                  "the DRO should now match the dial.", "ok")
        self._refresh_all()

    def _on_revert(self) -> None:
        before = self._before.get(self._axis)
        if before is None:
            return
        try:
            autocal.apply_params(self._axis, before)
        except ValueError as exc:
            self._say(str(exc), "error")
            return
        self._say(f"{self._axis.upper()} restored to the values from when this screen opened.", "ok")
        self._refresh_all()

    # ── Refresh / tick ────────────────────────────────────────────────────────

    def _refresh_all(self) -> None:
        self._refresh_motor()
        self._refresh_hw()
        self._refresh_backlash()
        if self._pages.currentIndex() == 3:
            self._refresh_review()
        self._refresh_machine()
        self._btn_stop.setEnabled(True)

    # -- page 5: machine (feed knob, C391 gauge, spindle) -----------------------

    def _build_machine_page(self) -> QWidget:
        page = QWidget()
        lay = QHBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self._pot = {"lo": None, "hi": None}
        self._c391 = {"gauge": None, "tip": None}

        left, ll = _card("FEED KNOB RANGE")
        self._pot_live = _label("", 14, bold=True)
        ll.addWidget(self._pot_live)
        ll.addWidget(_label("Turn the knob fully down, SET MIN; fully up, SET MAX; then SAVE.", 13))
        row = QHBoxLayout()
        self._btn_pot_lo = _button("SET MIN")
        self._btn_pot_lo.clicked.connect(lambda: self._pot_mark("lo"))
        self._btn_pot_hi = _button("SET MAX")
        self._btn_pot_hi.clicked.connect(lambda: self._pot_mark("hi"))
        self._btn_pot_save = _button("SAVE RANGE")
        self._btn_pot_save.clicked.connect(self._pot_save)
        for b in (self._btn_pot_lo, self._btn_pot_hi, self._btn_pot_save):
            row.addWidget(b)
        ll.addLayout(row)
        self._pot_info = _label("", 13)
        ll.addWidget(self._pot_info)
        self._spindle_info = _label("", 13)
        ll.addWidget(self._spindle_info)
        ll.addStretch(1)
        lay.addWidget(left, stretch=1)

        right, rl = _card("C391 GAUGE OFFSET (threading)")
        rl.addWidget(_label("On one turned OD: touch the C391 gauge, RECORD GAUGE; touch the "
                            "threading tip, RECORD TIP; then SAVE.", 13))
        row = QHBoxLayout()
        self._btn_c391_g = _button("RECORD GAUGE")
        self._btn_c391_g.clicked.connect(lambda: self._c391_mark("gauge"))
        self._btn_c391_t = _button("RECORD TIP")
        self._btn_c391_t.clicked.connect(lambda: self._c391_mark("tip"))
        row.addWidget(self._btn_c391_g)
        row.addWidget(self._btn_c391_t)
        rl.addLayout(row)
        self._btn_c391_save = _button("SAVE OFFSET")
        self._btn_c391_save.clicked.connect(self._c391_save)
        rl.addWidget(self._btn_c391_save)
        self._c391_info = _label("", 13)
        rl.addWidget(self._c391_info)
        rl.addStretch(1)
        lay.addWidget(right, stretch=1)
        return page

    def _pot_mark(self, end: str) -> None:
        self._pot[end] = int(self._hw.read_potentiometer())
        self._refresh_machine()

    def _pot_save(self) -> None:
        lo = self._pot["lo"] if self._pot["lo"] is not None else cfg.POT_ADC_MIN
        hi = self._pot["hi"] if self._pot["hi"] is not None else cfg.POT_ADC_MAX
        try:
            autocal.save_pot_range(lo, hi)
        except ValueError as exc:
            self._say(str(exc), "error")
            return
        self._pot = {"lo": None, "hi": None}
        self._say(f"Feed knob range {lo} .. {hi} saved.", "ok")
        self._refresh_machine()

    def _c391_offset_mm(self) -> Optional[float]:
        g, t = self._c391["gauge"], self._c391["tip"]
        return None if g is None or t is None else (g - t) / cfg.X_STEPS_PER_MM

    def _c391_mark(self, which: str) -> None:
        self._c391[which] = self._st.mtr_pos_x
        self._refresh_machine()

    def _c391_save(self) -> None:
        mm = self._c391_offset_mm()
        lo, hi = settings_store.PREFS["THRD_C391"][1:]
        if mm is None or not lo <= mm <= hi:
            self._say(f"Record both touches first; the offset must be {lo:g} .. {hi:g} mm.", "error")
            return
        settings_store.save_pref("THRD_C391", round(mm, 3))
        self._c391 = {"gauge": None, "tip": None}
        self._say(f"C391 offset {mm:.3f} mm saved (Settings shows it too).", "ok")
        self._refresh_machine()

    def _refresh_machine(self) -> None:
        pot = self._hw.read_potentiometer()
        self._pot_live.setText(f"Knob now: {pot}   \u2192   {self._st.feed_rate_ipm:.1f} IPM")
        lo = self._pot["lo"] if self._pot["lo"] is not None else "\u2014"
        hi = self._pot["hi"] if self._pot["hi"] is not None else "\u2014"
        self._pot_info.setText(f"Saved range {cfg.POT_ADC_MIN} .. {cfg.POT_ADC_MAX}   ·   new min {lo}, max {hi}")
        rpm = self._st.spindle_rpm
        self._spindle_info.setText(f"Spindle sensor: {rpm:.0f} rpm" if rpm > 0 else
                                   "Spindle sensor: no pulses (turn the spindle to check it)")
        mm = self._c391_offset_mm()
        g = "recorded" if self._c391["gauge"] is not None else "\u2014"
        t = "recorded" if self._c391["tip"] is not None else "\u2014"
        self._c391_info.setText(f"Gauge {g}, tip {t}   ·   measured "
                                f"{'%.3f mm' % mm if mm is not None else chr(0x2014)}   ·   in use {cfg.THRD_C391:.3f} mm")

    # -- page 6: backups ------------------------------------------------------

    def _build_backup_page(self) -> QWidget:
        page = QWidget()
        lay = QHBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        left, ll = _card("VERSIONS  (newest first)")
        self._bk_list = QListWidget()
        self._bk_list.setStyleSheet(f"QListWidget {{ {_TEXT} font-size: 13px; border: none; }}"
                                    f"QListWidget::item {{ min-height: 30px; }}"
                                    f"QListWidget::item:selected {{ background: {CLR_ACCENT}; color: #04202a; }}")
        QScroller.grabGesture(self._bk_list.viewport(), QScroller.LeftMouseButtonGesture)
        self._bk_list.currentRowChanged.connect(lambda _r: self._show_backup_diff())
        ll.addWidget(self._bk_list, 1)
        row = QHBoxLayout()
        self._btn_bk_now = _button("BACKUP NOW")
        self._btn_bk_now.clicked.connect(self._backup_now)
        self._btn_bk_restore = _button("RESTORE")
        self._btn_bk_restore.clicked.connect(self._restore_backup)
        row.addWidget(self._btn_bk_now)
        row.addWidget(self._btn_bk_restore)
        ll.addLayout(row)
        lay.addWidget(left, stretch=1)

        right, rl = _card("DIFFERENCES  (this version \u2192 now)")
        self._bk_table = QTableWidget(0, 3)
        self._bk_table.setHorizontalHeaderLabels(["Setting", "Version", "Now"])
        self._bk_table.verticalHeader().setVisible(False)
        self._bk_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._bk_table.setSelectionMode(QTableWidget.NoSelection)
        self._bk_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self._bk_table.setStyleSheet(f"QTableWidget {{ {_TEXT} font-size: 12px; border: none; gridline-color: #2e2e2e; }}"
                                     f"QHeaderView::section {{ background: #1a1a1a; color: {CLR_ACCENT}; "
                                     f"border: none; font-weight: bold; }}")
        rl.addWidget(self._bk_table, 1)
        self._bk_info = _label("", 13)
        rl.addWidget(self._bk_info)
        lay.addWidget(right, stretch=1)
        return page

    @staticmethod
    def _setting_name(key: str) -> str:
        names = {"steps_per_mm": "steps / mm", "enc_per_rev": "handwheel counts / rev",
                 "handwheel_mm": "handwheel mm / rev"}
        parts = key.split(".")
        if parts[:2] == ["autocal", "axes"] and len(parts) == 4:
            return f"{parts[2].upper()} {names.get(parts[3], parts[3])}"
        if parts[:2] == ["autocal", "pot"]:
            return f"Feed knob {'min' if parts[-1] == 'lo' else 'max'}"
        if parts[:2] == ["autocal", "backlash_mm"]:
            return f"{parts[-1].upper()} backlash (mm)"
        if parts[:2] == ["user_settings", "prefs"]:
            return {"DEFAULT_UNIT_MM": "Start-up units mm", "LIMIT_SOUND": "Limit alarm sound",
                    "SOUND_EVENTS": "Pass / job beeps", "THRD_AUTO_SPRING": "Thread spring passes",
                    "THRD_C391": "C391 gauge offset (mm)"}.get(parts[-1], parts[-1])
        if parts[0] == "user_settings":
            m = {"jog_ratio": "jog ratio", "invert": "wheel reversed"}
            stem, _, axis = parts[-1].rpartition("_")
            return f"{axis.upper()} {m.get(stem, stem)}" if stem in m else parts[-1]
        return key.split(".", 1)[-1]

    @staticmethod
    def _fmt_setting(v) -> str:
        if v is None:
            return "default"
        if isinstance(v, float):
            return f"{v:.4g}"
        return str(v)

    def _refresh_backups(self) -> None:
        self._bk_versions = settings_backup.versions()
        self._bk_list.blockSignals(True)
        self._bk_list.clear()
        for v in self._bk_versions:
            self._bk_list.addItem(QListWidgetItem(v.label))
        self._bk_list.blockSignals(False)
        if self._bk_versions:
            self._bk_list.setCurrentRow(0)
        self._show_backup_diff()

    def _selected_backup(self):
        row = self._bk_list.currentRow()
        versions = getattr(self, "_bk_versions", [])
        return versions[row] if 0 <= row < len(versions) else None

    def _show_backup_diff(self) -> None:
        v = self._selected_backup()
        changes = settings_backup.diff(v.files, settings_backup.current()) if v else []
        self._bk_table.setRowCount(len(changes))
        for r, (key, old, new) in enumerate(changes):
            for c, text in enumerate((self._setting_name(key), self._fmt_setting(old), self._fmt_setting(new))):
                item = QTableWidgetItem(text)
                if c == 1:
                    item.setForeground(QColor(CLR_AMBER))
                self._bk_table.setItem(r, c, item)
        if v is None:
            self._bk_info.setText("No versions yet: press BACKUP NOW.")
        else:
            self._bk_info.setText(f"v{v.number}: {len(changes)} setting(s) differ from now." if changes
                                  else f"v{v.number} is the same as now.")
        self._btn_bk_restore.setEnabled(bool(changes) and not self._busy)

    def _backup_now(self) -> None:
        v = settings_backup.snapshot("manual backup", force=True)
        if v:
            self._say(f"Saved as v{v.number}.", "ok")
        else:
            self._say("Could not write the backup folder.", "error")
        self._refresh_backups()

    def _restore_backup(self) -> None:
        v = self._selected_backup()
        if v is None or self._busy:
            return
        n = len(settings_backup.diff(v.files, settings_backup.current()))
        reply = QMessageBox.question(
            self, "Restore settings",
            f"Restore v{v.number} ({v.reason})?\n\n{n} setting(s) change now. "
            "The current settings are saved as a new version first.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if reply != QMessageBox.Yes:
            return
        changes = settings_backup.restore(v)
        self._before = {a: autocal.current_params(a) for a in AXES}
        self._say(f"v{v.number} restored: {len(changes)} setting(s) changed. "
                  "The previous state is kept as a version.", "ok")
        self._refresh_all()
        self._refresh_backups()

    def _tick(self) -> None:
        if not self._entered:
            return
        st = self._st
        self._dro_lbl.setText(f"X {self._d(st.x_display_mm()):+.{self._dec}f}   "
                              f"Z {self._d(st.z_display_mm()):+.{self._dec}f}  {self._unit}")
        if self._pages.currentIndex() == 4 and int(time.monotonic() * 4) != getattr(self, "_mach_tick", None):
            self._mach_tick = int(time.monotonic() * 4)     # 4 Hz: the knob is read over I2C
            self._refresh_machine()

        if self._runner is not None:
            if self._runner.running:
                self._status.setText(f"Moving... {self._runner.steps_done} / {self._runner.steps_total} steps")
                _colour(self._status, CLR_ACCENT)
                return
            if self._kind:
                if self._runner.error or not self._queue:
                    self._next_at = 0.0
                    self._on_sequence_done()
                elif not self._next_at:
                    self._next_at = time.monotonic() + self.BACKLASH_PAUSE_S
                elif time.monotonic() >= self._next_at:
                    self._next_at = 0.0
                    self._start_next()
                return
        reason = autocal.block_reason(st)
        self._status.setText(reason or "Ready")
        _colour(self._status, CLR_AMBER if reason else CLR_GREEN)
        page = self._pages.currentIndex()
        (self._refresh_motor, self._refresh_hw, self._refresh_backlash, lambda: None, lambda: None,
         lambda: None)[page]()
