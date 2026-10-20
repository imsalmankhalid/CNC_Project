"""
Calibration Screen
==================
Touch page for the servo scale: pulley / lead / pulses-per-rev geometry and the
measured-travel correction from CNC_Lathe_Servo_Calibration.xlsx.  Opens with
the values currently live in config; APPLY validates, activates and saves them.
"""

from __future__ import annotations

import html
from typing import Callable, Dict, Optional

from PyQt5.QtCore import Qt, QTimer, pyqtSignal
from PyQt5.QtWidgets import (
    QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton, QSlider,
    QStackedWidget, QVBoxLayout, QWidget,
)

from core.calibration import (
    ACCURACY_IN, AXES, COUNTS_MAX, COUNTS_MIN, LEAD_MAX, LEAD_MIN, TEETH_MAX,
    TEETH_MIN, TRAVEL_MAX, TRAVEL_MIN, CalibrationModel,
)
from ui.theme import CLR_ACCENT, CLR_AMBER, CLR_BORDER, CLR_GREEN, CLR_RED, CLR_TEXT_DIM

_CONFIRM_TIMEOUT_MS = 4000
_SLIDER_RES = 1e-4   # in per slider tick, same as the measured stepper

# (model field, label, min, max, step, decimals)
_GEOMETRY_ROWS = (
    ("mtr_teeth",  "Motor pulley (T)", TEETH_MIN,  TEETH_MAX,  1,    0),
    ("scr_teeth",  "Screw pulley (T)", TEETH_MIN,  TEETH_MAX,  1,    0),
    ("lead_mm",    "Screw lead (mm)",  LEAD_MIN,   LEAD_MAX,   0.05, 2),
    ("counts_rev", "Pulses / rev",     COUNTS_MIN, COUNTS_MAX, 50,   0),
)

_BTN_STYLE = "min-height: 40px; max-height: 40px; font-size: 20px; padding: 0;"


class _Stepper(QWidget):
    """label  [-]  value  [+]  - press and hold to repeat."""

    changed = pyqtSignal(float)

    def __init__(self, label: str, lo: float, hi: float, step: float, decimals: int,
                 parent=None) -> None:
        super().__init__(parent)
        self._lo, self._hi, self._step, self._dec = lo, hi, step, decimals
        self._value = lo

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        self._label = QLabel(label)
        self._label.setFixedWidth(128)
        self._label.setStyleSheet(f"color: {CLR_TEXT_DIM}; font-size: 14px; background: transparent;")
        self._minus = self._button("−", -1)
        self._plus = self._button("+", +1)
        self._display = QLabel()
        self._display.setAlignment(Qt.AlignCenter)
        self._display.setMinimumWidth(90)
        self._display.setFixedHeight(40)

        lay.addWidget(self._label)
        lay.addWidget(self._minus)
        lay.addWidget(self._display, 1)
        lay.addWidget(self._plus)
        self.setEnabled(True)

    def _button(self, text: str, direction: int) -> QPushButton:
        btn = QPushButton(text)
        btn.setFixedWidth(52)
        btn.setStyleSheet(_BTN_STYLE)
        btn.setAutoRepeat(True)
        btn.setAutoRepeatDelay(400)
        btn.setAutoRepeatInterval(70)
        btn.clicked.connect(lambda _c=False, d=direction: self.set_value(
            self._value + d * self._step, emit=True))
        return btn

    def value(self) -> float:
        return self._value

    def set_range(self, lo: float, hi: float) -> None:
        self._lo, self._hi = lo, hi
        self.set_value(self._value)

    def set_value(self, value: float, emit: bool = False) -> None:
        value = round(min(max(value, self._lo), self._hi), self._dec)
        changed = value != self._value
        self._value = value
        self._display.setText(f"{value:.{self._dec}f}")
        self._minus.setEnabled(self.isEnabled() and value > self._lo)
        self._plus.setEnabled(self.isEnabled() and value < self._hi)
        if emit and changed:
            self.changed.emit(value)

    def setEnabled(self, enabled: bool) -> None:   # noqa: N802 (Qt naming)
        super().setEnabled(enabled)
        self.set_value(self._value)
        colour = CLR_ACCENT if enabled else CLR_TEXT_DIM
        self._display.setStyleSheet(
            f"color: {colour}; font-family: Consolas, monospace; font-size: 20px; "
            f"font-weight: bold; border: 1px solid {CLR_BORDER}; border-radius: 4px;"
        )


def _card(title: str) -> tuple:
    frame = QFrame()
    frame.setObjectName("card")
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(10, 8, 10, 8)
    lay.setSpacing(6)
    head = QLabel(title)
    head.setStyleSheet(f"color: {CLR_ACCENT}; font-size: 16px; font-weight: bold; background: transparent;")
    lay.addWidget(head)
    return frame, lay


def _info_label(height: int = 20) -> QLabel:
    lbl = QLabel()
    lbl.setWordWrap(True)
    lbl.setMinimumHeight(height)
    lbl.setStyleSheet(f"color: {CLR_TEXT_DIM}; font-size: 13px; background: transparent;")
    return lbl


class CalibrationScreen(QWidget):
    exit_requested = pyqtSignal()

    def __init__(self, block_reason: Optional[Callable[[], Optional[str]]] = None,
                 parent=None) -> None:
        super().__init__(parent)
        self._block_reason = block_reason or (lambda: None)
        self._model = CalibrationModel()
        self._armed = False
        self._flash: Optional[tuple] = None   # (text, colour) shown until the next edit

        self._geo: Dict[str, dict] = {}
        self._meas: Dict[str, dict] = {}
        self._build_ui()

        self._confirm_timer = QTimer(self)
        self._confirm_timer.setSingleShot(True)
        self._confirm_timer.timeout.connect(self._disarm)
        self._poll_timer = QTimer(self)
        self._poll_timer.timeout.connect(self._poll)
        self._poll_timer.start(500)
        self._refresh()

    # ── Public ────────────────────────────────────────────────────────────────

    def reload(self) -> None:
        """Discard the draft and show the values that are live in config."""
        self._model.reload()
        self._flash = None
        self._disarm()
        self._refresh()

    def showEvent(self, event) -> None:   # noqa: N802 (Qt naming)
        self.reload()
        super().showEvent(event)

    # ── UI construction ───────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 8, 12, 8)
        root.setSpacing(6)

        top = QHBoxLayout()
        title = QLabel("⚙  Servo Calibration")
        title.setStyleSheet(f"color: {CLR_ACCENT}; font-size: 20px; font-weight: bold;")
        top.addWidget(title)
        top.addStretch()
        self._tab_geo = QPushButton("GEOMETRY")
        self._tab_meas = QPushButton("MEASURE")
        group = QButtonGroup(self)
        for i, btn in enumerate((self._tab_geo, self._tab_meas)):
            btn.setCheckable(True)
            btn.setMinimumSize(130, 44)
            btn.setMaximumHeight(44)
            group.addButton(btn, i)
            top.addWidget(btn)
        self._tab_geo.setChecked(True)
        root.addLayout(top)

        self._pages = QStackedWidget()
        self._pages.addWidget(self._build_geometry_page())
        self._pages.addWidget(self._build_measure_page())
        group.buttonClicked[int].connect(self._pages.setCurrentIndex)
        root.addWidget(self._pages, 1)

        self._message = QLabel()
        self._message.setWordWrap(True)
        self._message.setTextFormat(Qt.RichText)
        self._message.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self._message.setFixedHeight(56)
        root.addWidget(self._message)

        nav = QHBoxLayout()
        nav.setSpacing(8)
        self._btn_revert = QPushButton("↺  REVERT")
        self._btn_apply = QPushButton("✓  APPLY")
        self._btn_back = QPushButton("←  BACK")
        for b in (self._btn_revert, self._btn_apply, self._btn_back):
            b.setMinimumSize(130, 56)
            b.setMaximumHeight(56)
            nav.addWidget(b)
        self._btn_revert.clicked.connect(self.reload)
        self._btn_apply.clicked.connect(self._on_apply)
        self._btn_back.clicked.connect(self.exit_requested.emit)
        root.addLayout(nav)

    def _build_geometry_page(self) -> QWidget:
        page = QWidget()
        row = QHBoxLayout(page)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        for ax in AXES:
            card, lay = _card(f"{ax} AXIS")
            steppers = {}
            for name, label, lo, hi, step, dec in _GEOMETRY_ROWS:
                s = _Stepper(label, lo, hi, step, dec)
                s.changed.connect(lambda v, a=ax, n=name: self._on_geometry(a, n, v))
                lay.addWidget(s)
                steppers[name] = s
            info = _info_label(36)
            lay.addWidget(info)
            lay.addStretch()
            self._geo[ax] = {"steppers": steppers, "info": info}
            row.addWidget(card)
        return page

    def _build_measure_page(self) -> QWidget:
        page = QWidget()
        row = QHBoxLayout(page)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        for ax in AXES:
            card, lay = _card(f"{ax} AXIS - measured travel")
            live = _info_label()
            cmd = _Stepper("Commanded (in)", TRAVEL_MIN, TRAVEL_MAX, 0.25, 2)
            meas = _Stepper("Measured (in)", 0.0, 1.0, _SLIDER_RES, 4)
            slider = QSlider(Qt.Horizontal)
            slider.setMinimumHeight(30)
            result = _info_label(44)
            cmd.changed.connect(lambda v, a=ax: self._on_commanded(a, v))
            meas.changed.connect(lambda v, a=ax: self._on_measured(a, v))
            slider.valueChanged.connect(lambda v, a=ax: self._on_slider(a, v))
            for w in (live, cmd, meas, slider, result):
                lay.addWidget(w)
            lay.addStretch()
            self._meas[ax] = {"live": live, "cmd": cmd, "meas": meas,
                              "slider": slider, "result": result}
            row.addWidget(card)
        return page

    # ── Edit handlers ─────────────────────────────────────────────────────────

    def _edited(self) -> None:
        self._flash = None
        self._disarm()
        self._refresh()

    def _on_geometry(self, ax: str, name: str, value: float) -> None:
        self._model.set_geometry(ax, name, value)
        self._edited()

    def _on_commanded(self, ax: str, value: float) -> None:
        self._model.set_commanded(ax, value)
        self._edited()

    def _on_measured(self, ax: str, value: float) -> None:
        self._model.set_measured(ax, value)
        self._edited()

    def _on_slider(self, ax: str, ticks: int) -> None:
        lo, _hi = self._model.measured_range(ax)
        self._model.set_measured(ax, lo + ticks * _SLIDER_RES)
        self._edited()

    # ── Apply (two-tap) ───────────────────────────────────────────────────────

    def _can_apply(self) -> bool:
        return (self._model.dirty and self._model.validate().ok
                and self._block_reason() is None)

    def _disarm(self) -> None:
        self._armed = False
        self._confirm_timer.stop()
        self._update_buttons()

    def _on_apply(self) -> None:
        if not self._can_apply():
            return
        if not self._armed:
            self._armed = True
            self._confirm_timer.start(_CONFIRM_TIMEOUT_MS)
            self._update_buttons()
            return
        self._disarm()
        try:
            self._model.apply()
        except ValueError as exc:
            self._flash = (f"Rejected: {exc}", CLR_RED)
        except OSError as exc:
            self._flash = (f"Applied but NOT saved ({exc}); lost on restart", CLR_AMBER)
        else:
            self._flash = ("Applied and saved. DRO re-scaled; position counts unchanged.", CLR_GREEN)
        self._refresh()

    # ── Rendering ─────────────────────────────────────────────────────────────

    def _poll(self) -> None:
        if self.isVisible():
            self._update_buttons()
            self._update_message()

    def _refresh(self) -> None:
        m = self._model
        for ax in AXES:
            pend, draft = m.pending(ax), m.draft[ax]
            geo = self._geo[ax]
            for name, stepper in geo["steppers"].items():
                stepper.set_value(getattr(draft, name))
            geo["info"].setText(
                f"{draft.scr_teeth / draft.mtr_teeth:.3f} motor rev / screw rev\n"
                f"{pend.steps_per_mm:.2f} steps/mm   {pend.steps_per_inch:.1f} steps/in"
            )
            self._refresh_measure(ax)
        self._update_buttons()
        self._update_message()

    def _refresh_measure(self, ax: str) -> None:
        m, w = self._model, self._meas[ax]
        live = m.applied[ax]
        allowed = m.measurement_allowed(ax)
        lo, hi = m.measured_range(ax)

        w["live"].setText(f"Live: {live.steps_per_inch:.1f} steps/in  (correction {live.factor:.4f})")
        w["cmd"].setEnabled(allowed)
        w["cmd"].set_value(m.commanded[ax])
        w["meas"].setEnabled(allowed)
        w["meas"].set_range(lo, hi)
        w["meas"].set_value(m.measured[ax])
        slider = w["slider"]
        slider.blockSignals(True)
        slider.setRange(0, round((hi - lo) / _SLIDER_RES))
        slider.setValue(round((m.measured[ax] - lo) / _SLIDER_RES))
        slider.setEnabled(allowed)
        slider.blockSignals(False)

        if not allowed:
            w["result"].setText("Geometry changed - APPLY it first, then measure.")
            w["result"].setStyleSheet(f"color: {CLR_AMBER}; font-size: 13px; background: transparent;")
            return
        err, pend = m.error_in(ax), m.pending(ax)
        colour = CLR_GREEN if abs(err) <= ACCURACY_IN else CLR_AMBER
        text = (f"Error {err:+.4f} in (target ±{ACCURACY_IN:g})  →  "
                f"correction {pend.factor:.4f}, {pend.steps_per_inch:.1f} steps/in")
        if ax == "X":
            text += f"\nDiameter error {2 * err:+.4f} in"
        w["result"].setText(text)
        w["result"].setStyleSheet(f"color: {colour}; font-size: 13px; background: transparent;")

    def _update_buttons(self) -> None:
        self._btn_apply.setEnabled(self._can_apply())
        self._btn_revert.setEnabled(self._model.dirty)
        if self._armed:
            self._btn_apply.setText("TAP AGAIN TO CONFIRM")
            self._btn_apply.setStyleSheet(f"color: {CLR_AMBER}; border-color: {CLR_AMBER};")
        else:
            self._btn_apply.setText("✓  APPLY")
            self._btn_apply.setStyleSheet("")

    def _update_message(self) -> None:
        if self._flash:
            lines = [self._flash]
        else:
            v = self._model.validate()
            lines = [(f"✕ {e}", CLR_RED) for e in v.errors]
            lines += [(f"⚠ {w}", CLR_AMBER) for w in v.warnings]
            reason = self._block_reason()
            if reason and self._model.dirty:
                lines.append((f"Apply blocked: {reason}", CLR_RED))
            if not lines:
                lines = [("No problems found." if self._model.dirty
                          else "Showing live values. Change a value to begin.", CLR_TEXT_DIM)]
        shown, extra = lines[:3], len(lines) - 3
        parts = [f'<span style="color:{c}">{html.escape(t)}</span>' for t, c in shown]
        if extra > 0:
            parts.append(f'<span style="color:{CLR_TEXT_DIM}">+{extra} more</span>')
        self._message.setText("<br>".join(parts))
