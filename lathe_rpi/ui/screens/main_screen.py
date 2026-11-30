"""
Main DRO Screen
===============
The primary operating screen shown in Standard (mode 0) operation.

Layout (800 × 480):
┌─────────────────────────────────────────────────────────────────────┐
│  [X]  +000.0000 mm  M1  │  RPM  1200  │  Z-STOP  Not Set          │
│  [Z]  -000.000  mm  M3  │  IPM   12.5  │  ●●●● limit indicators   │
├─────────────────────────────────────────────────────────────────────┤
│  [ZERO X]  [ZERO Z]  [UNIT mm/in]  [SET STOP]  [MODES]  [E-STOP]  │
└─────────────────────────────────────────────────────────────────────┘

The DRO values update via a QTimer at 20 Hz from MachineState.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtWidgets import (
    QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel, QMessageBox, QProgressBar,
    QButtonGroup, QPushButton, QSizePolicy, QSlider, QVBoxLayout, QWidget,
)

from ui.theme import (
    ALARM_SCREEN_OFF, ALARM_SCREEN_ON, CLR_ACCENT, CLR_AMBER, CLR_GREEN, CLR_RED,
    CLR_TEXT_DIM, STYLESHEET,
)
import config as cfg
from core.settings_store import load_invert, load_jog_ratio, save_invert, save_jog_ratio
from core.goto import PositionMover
from core.state_manager import get_state
from log_setup import KV
from modes.base_mode import BaseMode
from ui import sounds
from ui.help import help_button
from ui.jog_slider import JogSlider

if TYPE_CHECKING:
    from modes.standard_mode import StandardMode


class DroValueLabel(QLabel):
    """Large monospaced DRO value display."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("dro_value")
        self.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.setMinimumWidth(250)


class MainScreen(QWidget):
    """Primary DRO screen for standard handwheel operation."""

    def __init__(self, standard_mode: "StandardMode", parent=None):
        super().__init__(parent)
        self._std = standard_mode
        self._state = get_state()
        self._mover = PositionMover(standard_mode._hw)
        self._job_shown = ""

        # Limit-alarm state
        self._alarm_phase = 0            # flash phase counter
        self._prev_limit_z = False       # rising-edge detection for sound
        self._prev_limit_x = False
        self._alarm_theme = ""           # "", "on" or "off": whole-screen red blink phase
        self.setObjectName("main_screen")
        self.setAttribute(Qt.WA_StyledBackground, True)

        # Restore the jog ratios saved on the previous run.
        self._state.jog_ratio_x = load_jog_ratio("x")
        self._state.jog_ratio_z = load_jog_ratio("z")
        self._state.invert_x = load_invert("x")
        self._state.invert_z = load_invert("z")

        # Slider drags save after a short pause (avoids a write per tick).
        self._jog_save_timer = QTimer(self)
        self._jog_save_timer.setSingleShot(True)
        self._jog_save_timer.setInterval(500)
        self._jog_save_timer.timeout.connect(self.save_settings)

        self._build_ui()
        self._jog_save_timer.stop()   # initial slider sync is not a user change

        # Refresh DRO at 20 Hz
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh)
        self._timer.start(50)
        self._refresh()

    # ── UI construction ───────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 4)
        root.setSpacing(6)

        # ── Top strip: DRO + side panels ────────────────────────────────────
        top_strip = QHBoxLayout()
        top_strip.setSpacing(8)

        top_strip.addWidget(self._build_dro_panel(), stretch=8)

        right = QVBoxLayout()
        right.setSpacing(8)
        right.addWidget(self._build_speed_panel(), stretch=0)

        # Limit warning lives here so the DRO values stay readable while it flashes.
        self._alarm_banner = QLabel("LIMITS OK")
        self._alarm_banner.setObjectName("alarm_banner_ok")
        self._alarm_banner.setAlignment(Qt.AlignCenter)
        self._alarm_banner.setFixedHeight(58)
        banner_row = QHBoxLayout()
        banner_row.setSpacing(6)
        banner_row.addWidget(self._alarm_banner, 1)
        self._help_btn = help_button("main", w=44, h=54)
        banner_row.addWidget(self._help_btn)
        right.addLayout(banner_row, stretch=0)
        self._job_bar = QProgressBar()
        self._job_bar.setObjectName("job_bar")
        self._job_bar.setTextVisible(False)
        self._job_bar.setRange(0, 1000)
        self._job_bar.setFixedHeight(6)
        self._job_bar.setVisible(False)
        right.addWidget(self._job_bar, stretch=0)

        right.addWidget(self._build_status_panel(), stretch=1)
        top_strip.addLayout(right, stretch=4)

        root.addLayout(top_strip, stretch=10)

        # ── Bottom button bar ────────────────────────────────────────────────
        root.addWidget(self._build_button_bar(), stretch=0)

    def _make_card(self) -> QFrame:
        f = QFrame()
        f.setObjectName("card")
        return f

    def _build_dro_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self._jog_ui = {}
        self._jog_btns = {}
        self._inv_btns = {}
        layout.addWidget(self._build_axis_card("x", "+0.0000", cfg.JOG_X_RATIO_MAX))
        layout.addWidget(self._build_axis_card("z", "+0.000", cfg.JOG_Z_RATIO_MAX))
        return panel

    def _build_axis_card(self, axis: str, initial: str, jog_max: float) -> QFrame:
        """One axis: big DRO value, then a single control row (jog +/- slider, wheel direction)."""
        card = self._make_card()
        col = QVBoxLayout(card)
        col.setContentsMargins(18, 8, 18, 14)
        col.setSpacing(14)

        row = QHBoxLayout()
        row.setSpacing(10)
        letter = QLabel(axis.upper())
        letter.setObjectName("dro_axis_label")
        value = DroValueLabel()
        value.setText(initial)
        unit = QLabel("mm")
        unit.setObjectName("dro_unit_label")
        mem = QLabel("M1")
        mem.setObjectName("dro_mem_label")
        mem.setAlignment(Qt.AlignCenter)
        row.addWidget(letter)
        row.addWidget(value, stretch=1)
        row.addWidget(unit)
        row.addWidget(mem, 0, Qt.AlignVCenter)
        col.addLayout(row, stretch=1)

        ctl = QHBoxLayout()
        ctl.setSpacing(8)
        jog_slider = self._make_jog_slider(axis, jog_max)
        jog_caption = QLabel("JOG")
        jog_caption.setObjectName("panel_label")
        ctl.addWidget(jog_caption)
        minus, plus = QPushButton("\u2212"), QPushButton("+")
        for b, delta in ((minus, -1), (plus, 1)):
            b.setObjectName("step_btn")
            b.setAutoRepeat(True)
            b.setAutoRepeatDelay(400)
            b.setAutoRepeatInterval(100)
            b.clicked.connect(lambda _=False, s=jog_slider, d=delta: s.setValue(s.value() + d))
        ctl.addWidget(minus)
        ctl.addWidget(jog_slider, stretch=1)
        ctl.addWidget(plus)
        ctl.addSpacing(10)
        ctl.addWidget(self._make_wheel_toggle(axis))
        col.addLayout(ctl)
        self._jog_btns[axis] = (minus, plus)

        setattr(self, f"_{axis}_val", value)
        setattr(self, f"_{axis}_unit_lbl", unit)
        setattr(self, f"_{axis}_mem", mem)
        return card

    def _make_wheel_toggle(self, axis: str) -> QPushButton:
        """Small switch for the handwheel direction of *axis* (lit amber = reversed)."""
        btn = QPushButton()
        btn.setObjectName("wheel_toggle")
        btn.setCheckable(True)
        btn.setChecked(getattr(self._state, f"invert_{axis}"))
        self._set_wheel_text(btn)
        btn.toggled.connect(lambda on, a=axis, b=btn: (self._set_wheel_text(b), self._on_invert(a, on)))
        self._inv_btns[axis] = btn
        return btn

    @staticmethod
    def _set_wheel_text(btn: QPushButton) -> None:
        btn.setText("WHEEL REVERSED" if btn.isChecked() else "WHEEL NORMAL")

    def _build_speed_panel(self) -> QFrame:
        card = self._make_card()
        layout = QHBoxLayout(card)
        layout.setContentsMargins(14, 6, 14, 8)
        layout.setSpacing(12)

        for caption, attr, obj, initial in (
                ("RPM", "_rpm_val", "rpm_value", "0000"),
                ("IPM", "_feed_val", "feed_value", "00.0")):
            col = QVBoxLayout()
            col.setSpacing(0)
            cap = QLabel(caption)
            cap.setObjectName("panel_label")
            val = QLabel(initial)
            val.setObjectName(obj)
            val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            col.addWidget(cap)
            col.addWidget(val)
            layout.addLayout(col, stretch=1)
            setattr(self, attr, val)
        return card

    def _make_jog_slider(self, axis: str, ratio_max: float) -> JogSlider:
        scale = round(1.0 / cfg.JOG_RATIO_STEP)
        slider = JogSlider(label_fmt=lambda v: f"x{v / scale:.1f}", tick_every=scale,
                           pill_width=58)
        slider.setRange(round(cfg.JOG_RATIO_MIN * scale), round(ratio_max * scale))
        slider.setSingleStep(1)
        slider.setPageStep(scale // 2 or 1)
        slider.setValue(round(getattr(self._state, f"jog_ratio_{axis}") * scale))
        slider.valueChanged.connect(lambda v, a=axis: self._on_jog_changed(a, v))
        self._jog_ui[axis] = (slider, scale)
        self._on_jog_changed(axis, slider.value())
        return slider

    def _build_status_panel(self) -> QFrame:
        card = self._make_card()
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 8, 12, 10)
        layout.setSpacing(4)

        stop_row = QHBoxLayout()
        stop_row.setSpacing(8)
        stop_lbl = QLabel("Z-STOP")
        stop_lbl.setObjectName("panel_label")
        stop_row.addWidget(stop_lbl)
        self._zstop_display = QLabel("Not Set")
        self._zstop_display.setObjectName("zstop_notset")
        self._zstop_display.setAlignment(Qt.AlignCenter)
        stop_row.addWidget(self._zstop_display, stretch=1)
        layout.addLayout(stop_row)

        layout.addSpacing(14)

        lim_lbl = QLabel("LIMITS")
        lim_lbl.setObjectName("panel_label")
        layout.addWidget(lim_lbl)

        lim_row = QHBoxLayout()
        lim_row.setSpacing(6)
        self._lim_zp = self._make_limit_dot("Z+")
        self._lim_zm = self._make_limit_dot("Z-")
        self._lim_xp = self._make_limit_dot("X+")
        self._lim_xm = self._make_limit_dot("X-")
        for tile in (self._lim_zp, self._lim_zm, self._lim_xp, self._lim_xm):
            lim_row.addWidget(tile)
        layout.addLayout(lim_row)

        layout.addSpacing(14)
        hn_lbl = QLabel("HALF-NUT")
        hn_lbl.setObjectName("panel_label")
        layout.addWidget(hn_lbl)

        hn_row = QHBoxLayout()
        hn_row.setSpacing(6)
        self._halfnut_ind = QLabel("RELEASED")
        self._halfnut_ind.setObjectName("halfnut_off")
        self._halfnut_ind.setAlignment(Qt.AlignCenter)
        hn_row.addWidget(self._halfnut_ind, stretch=3)

        # Half-nut feed direction selector (Z+ / Z-)
        self._hn_dir_group = QButtonGroup(self)
        self._hn_dir_group.setExclusive(True)
        self._hn_dir_btns = {}
        for sign, text in ((1, "Z+"), (-1, "Z-")):
            b = QPushButton(text)
            b.setObjectName("dir_btn")
            b.setCheckable(True)
            b.setChecked(self._state.halfnut_dir == sign)
            self._hn_dir_group.addButton(b)
            self._hn_dir_btns[sign] = b
            hn_row.addWidget(b, stretch=1)
            b.clicked.connect(lambda _=False, s=sign: self._on_halfnut_dir(s))
        layout.addLayout(hn_row)

        layout.addStretch()
        return card

    @staticmethod
    def _make_limit_dot(label: str) -> QLabel:
        lbl = QLabel(label)
        lbl.setObjectName("limit_ok")
        lbl.setAlignment(Qt.AlignCenter)
        lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        return lbl

    def _build_button_bar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("mode_bar")
        # Height must clear the tallest button (E-STOP, 64px min) plus the 6px
        # top/bottom margins, otherwise the button overflows the bar and
        # overlaps the DRO area in fullscreen.
        bar.setFixedHeight(80)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(5)

        def btn(text: str, obj_name: str = "") -> QPushButton:
            b = QPushButton(text)
            b.setObjectName(obj_name or "mode_btn")
            return b

        # Two-line labels so all buttons fit the 800 px panel.
        self._btn_mem_x    = btn("X M1\n\u25b6")
        self._btn_zero_x   = btn("ZERO\nX")
        self._btn_mem_z    = btn("Z M1\n\u25b6")
        self._btn_zero_z   = btn("ZERO\nZ")
        self._btn_unit     = btn("mm /\nin")
        self._btn_set_stop = btn("SET\nSTOP")
        self._btn_clr_stop = btn("CLR\nSTOP")
        self._btn_goto     = btn("GO TO\n\u25b6")
        self._btn_modes    = btn("MODES\n\u25b6")
        self._btn_exit     = btn("\u2715\nEXIT")
        self._btn_estop    = btn("\u2b1b E-STOP", "danger_btn")

        self._btn_mem_x.clicked.connect(self._on_mem_cycle_x)
        self._btn_zero_x.clicked.connect(self._on_zero_x)
        self._btn_mem_z.clicked.connect(self._on_mem_cycle_z)
        self._btn_zero_z.clicked.connect(self._on_zero_z)
        self._btn_unit.clicked.connect(self._on_toggle_unit)
        self._btn_set_stop.clicked.connect(self._on_set_stop)
        self._btn_clr_stop.clicked.connect(self._on_clr_stop)
        self._btn_goto.clicked.connect(self._on_goto)
        self._btn_modes.clicked.connect(self._on_modes)
        self._btn_exit.clicked.connect(self._on_exit)
        self._btn_estop.clicked.connect(self._on_estop)

        for b in (self._btn_mem_x, self._btn_zero_x,
                  self._btn_mem_z, self._btn_zero_z,
                  self._btn_unit, self._btn_set_stop,
                  self._btn_clr_stop, self._btn_goto, self._btn_modes):
            b.setStyleSheet("padding: 0 2px; font-size: 14px;")
            b.setMinimumWidth(56)
            b.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            layout.addWidget(b, stretch=2)

        # Compact EXIT button (quit the app – useful on a fullscreen panel).
        self._btn_exit.setStyleSheet("padding: 0 2px; font-size: 13px;")
        self._btn_exit.setFixedWidth(56)
        layout.addWidget(self._btn_exit, stretch=0)

        layout.addSpacing(6)
        self._btn_estop.setMinimumWidth(130)
        layout.addWidget(self._btn_estop, stretch=0)

        return bar

    # ── Button handlers ───────────────────────────────────────────────────────

    def _on_jog_changed(self, axis: str, value: int) -> None:
        _slider, scale = self._jog_ui[axis]
        setattr(self._state, f"jog_ratio_{axis}", value / scale)
        self._jog_save_timer.start()

    def save_settings(self) -> None:
        """Persist operator settings (also called on application close)."""
        save_jog_ratio("x", self._state.jog_ratio_x)
        save_jog_ratio("z", self._state.jog_ratio_z)
        save_invert("x", self._state.invert_x)
        save_invert("z", self._state.invert_z)

    def _on_invert(self, axis: str, reversed_: bool) -> None:
        setattr(self._state, f"invert_{axis}", reversed_)
        save_invert(axis, reversed_)

    def _sync_invert(self) -> None:
        for axis, btn in self._inv_btns.items():
            want = getattr(self._state, f"invert_{axis}")
            if btn.isChecked() != want:
                btn.setChecked(want)

    def _on_halfnut_dir(self, sign: int) -> None:
        self._state.halfnut_dir = sign

    def _on_mem_cycle_x(self) -> None:
        st = self._state
        st.active_mem_x = (st.active_mem_x + 1) % 3

    def _on_mem_cycle_z(self) -> None:
        st = self._state
        st.active_mem_z = (st.active_mem_z + 1) % 3

    def _on_zero_x(self) -> None:
        st = self._state
        st.mem_offset_x[st.active_mem_x] = st.mtr_pos_x

    def _on_zero_z(self) -> None:
        st = self._state
        st.mem_offset_z[st.active_mem_z] = st.mtr_pos_z

    def _on_toggle_unit(self) -> None:
        self._state.unit_mm = not self._state.unit_mm

    def _on_set_stop(self) -> None:
        st = self._state
        st.mem_stop_z[st.active_mem_z] = st.mtr_pos_z

    def _on_clr_stop(self) -> None:
        st = self._state
        st.mem_stop_z[st.active_mem_z] = 999_999

    def _on_goto(self) -> None:
        """GO TO: pick a target; while a move runs the same button stops it."""
        if self._mover.running:
            self._mover.stop()
            return
        from ui.goto_dialog import GotoDialog
        dlg = GotoDialog(self._mover, self)
        if dlg.exec_() and dlg.choice:
            reason = self._mover.start(dlg.choice)
            if reason:
                QMessageBox.warning(self, "GO TO", f"Move not started: {reason}.")

    def _show_job(self) -> bool:
        """Running feed / GO TO in the banner; returns True while one is shown."""
        st = self._state
        text = st.job_text
        if self._job_shown and not text and st.job_result == "target":
            sounds.play("move_done")
        self._job_shown = text
        moving = self._mover.running
        self._btn_goto.setText("STOP\nMOVE" if moving else "GO TO\n\u25b6")
        self._btn_modes.setEnabled(not text)
        self._job_bar.setVisible(bool(text) and st.job_frac >= 0)
        if not text:
            return False
        line = []
        if st.job_frac >= 0:
            line.append(f"{st.job_frac * 100:.0f} %")
            self._job_bar.setValue(round(st.job_frac * 1000))
        if st.job_eta_s >= 0:
            line.append(f"{BaseMode.format_duration(st.job_eta_s)} left")
        self._alarm_banner.setText(text + ("\n" + "  \u00b7  ".join(line) if line else ""))
        self._set_object_name(self._alarm_banner, "alarm_banner_job")
        return True

    def _on_modes(self) -> None:
        # show_mode_select is injected as an instance attribute by app.py
        show_fn = getattr(self, 'show_mode_select', None)
        if callable(show_fn):
            show_fn()

    def _on_exit(self) -> None:
        """Confirm, then quit the application (injected request_close callback)."""
        reply = QMessageBox.question(
            self,
            "Exit MbW Lathe",
            "Close the lathe control application?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            close_fn = getattr(self, 'request_close', None)
            if callable(close_fn):
                close_fn()

    def _on_estop(self) -> None:
        st = self._state
        logging.getLogger("ui.main").warning(KV("safety.estop", on=not st.estop, z=st.mtr_pos_z, x=st.mtr_pos_x))
        st.estop = not st.estop
        self._show_estop(st.estop)

    def _show_estop(self, on: bool) -> None:
        self._estop_shown = on
        if not on:
            self._btn_estop.setText("⬛ E-STOP")
            self._btn_estop.setStyleSheet("")
        else:
            self._btn_estop.setText("RESET\nE-STOP")
            self._btn_estop.setStyleSheet(
                "background-color: #ff1744; color: white; border-color: #ff0000;"
            )

    # ── Refresh ───────────────────────────────────────────────────────────────

    def _refresh(self) -> None:
        st = self._state
        if st.estop != getattr(self, "_estop_shown", False):   # set by the physical switch
            self._show_estop(st.estop)
        unit = st.unit_label()
        prec = 3 if st.unit_mm else 4

        # X display
        x_disp = st.x_display()
        sign = "+" if x_disp >= 0 else ""
        self._x_val.setText(f"{sign}{x_disp:.{prec}f}")
        self._x_unit_lbl.setText(unit)
        self._x_mem.setText(f"M{st.active_mem_x + 1}")
        self._btn_mem_x.setText(f"X M{st.active_mem_x + 1}\n\u25b6")

        # Z display
        z_disp = st.z_display()
        sign = "+" if z_disp >= 0 else ""
        self._z_val.setText(f"{sign}{z_disp:.{prec}f}")
        self._z_unit_lbl.setText(unit)
        self._z_mem.setText(f"M{st.active_mem_z + 1}")
        self._btn_mem_z.setText(f"Z M{st.active_mem_z + 1}\n\u25b6")

        # RPM
        self._rpm_val.setText(f"{int(st.spindle_rpm):04d}")

        # Feed
        self._feed_val.setText(f"{st.feed_rate_ipm:4.1f}")

        # Z-STOP
        stop = st.mem_stop_z[st.active_mem_z]
        if stop >= 999_999:
            self._zstop_display.setText("Not Set")
            self._zstop_display.setObjectName("zstop_notset")
        else:
            from config import Z_PITCH, Z_MTR_CNT_PER_REV
            stop_mm = (stop - st.mem_offset_z[st.active_mem_z]) * (
                Z_PITCH / Z_MTR_CNT_PER_REV
            )
            stop_val = stop_mm if st.unit_mm else stop_mm / 25.4
            self._zstop_display.setText(f"{stop_val:+.3f} {unit}")
            self._zstop_display.setObjectName("zstop_set")
        self._zstop_display.style().unpolish(self._zstop_display)
        self._zstop_display.style().polish(self._zstop_display)

        # Limit indicators
        self._update_limit(self._lim_zp, st.limit_z_plus,  "Z+")
        self._update_limit(self._lim_zm, st.limit_z_minus, "Z-")
        self._update_limit(self._lim_xp, st.limit_x_plus,  "X+")
        self._update_limit(self._lim_xm, st.limit_x_minus, "X-")

        # Limit-hit alarm: red DRO box(es), flashing banner, and a beep.
        self._update_limit_alarm(
            st.limit_z or st.limit_z_plus or st.limit_z_minus,
            st.limit_x or st.limit_x_plus or st.limit_x_minus)
        hn = st.halfnut_engaged
        self._sync_invert()
        self._halfnut_ind.setText("ENGAGED" if hn else "RELEASED")
        self._set_object_name(self._halfnut_ind, "halfnut_on" if hn else "halfnut_off")

    # ── Limit-hit alarm ───────────────────────────────────────────────────────

    def _update_limit_alarm(self, limit_z: bool, limit_x: bool) -> None:
        # Audible alert on the rising edge of either limit, then periodically.
        if (limit_z and not self._prev_limit_z) or (limit_x and not self._prev_limit_x):
            self._play_alarm_sound()
        elif limit_z or limit_x:
            self._maybe_repeat_alarm_sound()
        self._prev_limit_z = limit_z
        self._prev_limit_x = limit_x

        if not (limit_z or limit_x):
            self._alarm_phase = 0
            self._apply_alarm_theme("")
            self._set_axis_alarm(self._z_val, False, False)
            self._set_axis_alarm(self._x_val, False, False)
            if self._show_job():
                return
            self._alarm_banner.setText("LIMITS OK")
            self._set_object_name(self._alarm_banner, "alarm_banner_ok")
            return

        # Flash ~2.5 Hz (every 4 refresh ticks at 20 Hz): the hit axis' DRO and the strip.
        self._alarm_phase = (self._alarm_phase + 1) % 8
        on = self._alarm_phase < 4
        self._apply_alarm_theme("on" if on else "off")
        self._set_axis_alarm(self._z_val, limit_z, on)
        self._set_axis_alarm(self._x_val, limit_x, on)
        self._alarm_banner.setText(self._limit_message(limit_z, limit_x))
        self._set_object_name(self._alarm_banner, "alarm_banner_on" if on else "alarm_banner_off")

    def _limit_message(self, limit_z: bool, limit_x: bool) -> str:
        st = self._state
        parts = []
        if limit_z:
            parts.append("Z" + ("\u00b1" if st.limit_z_plus and st.limit_z_minus
                                else "+" if st.limit_z_plus else "-"))
        if limit_x:
            parts.append("X" + ("\u00b1" if st.limit_x_plus and st.limit_x_minus
                                else "+" if st.limit_x_plus else "-"))
        return "LIMIT HIT  " + " ".join(parts) + "\nMOTION BLOCKED"

    def _apply_alarm_theme(self, phase: str) -> None:
        """Turn the whole screen red ('on' = bright, 'off' = dark) or back to normal ('')."""
        if phase != self._alarm_theme:
            self._alarm_theme = phase
            self.setStyleSheet({"on": ALARM_SCREEN_ON, "off": ALARM_SCREEN_OFF}.get(phase, ""))

    @staticmethod
    def _set_axis_alarm(lbl: QLabel, triggered: bool, on: bool) -> None:
        want = ("dro_value_alarm_on" if on else "dro_value_alarm") if triggered else "dro_value"
        if lbl.objectName() != want:
            lbl.setObjectName(want)
            lbl.style().unpolish(lbl)
            lbl.style().polish(lbl)

    def _play_alarm_sound(self) -> None:
        """Play the limit alarm WAV (best-effort; falls back to a system beep)."""
        import time
        self._last_alarm_sound = time.monotonic()
        sounds.play("limit")

    def _maybe_repeat_alarm_sound(self) -> None:
        """Replay the alarm periodically while a limit remains hit."""
        import time
        period = float(getattr(cfg, "LIMIT_SOUND_REPEAT_S", 0) or 0)
        if not sounds.enabled("limit") or period <= 0:
            return
        last = getattr(self, "_last_alarm_sound", 0.0)
        if time.monotonic() - last >= period:
            self._play_alarm_sound()

    @staticmethod
    def _resolve_alarm_wav(cfg) -> str | None:
        return sounds.resolve_wav(getattr(cfg, "LIMIT_SOUND_FILE", "assets/sounds/limit_alarm.wav"))

    @staticmethod
    def _spawn_wav_player(wav: str) -> bool:
        return sounds.spawn_wav_player(wav)

    @staticmethod
    def _update_limit(lbl: QLabel, triggered: bool, name: str) -> None:
        lbl.setText(name)
        MainScreen._set_object_name(
            lbl, "limit_triggered" if triggered else "limit_ok")

    @staticmethod
    def _set_object_name(lbl: QLabel, name: str) -> None:
        if lbl.objectName() == name:
            return
        lbl.setObjectName(name)
        lbl.style().unpolish(lbl)
        lbl.style().polish(lbl)
