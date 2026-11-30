"""
Settings & Machine Info Screen
==============================
Left: operator preferences kept in user_settings.json (core.settings_store.PREFS).
Right: the machine geometry and files the controller is using right now, so the
calibration in force can be checked without opening config.py.
"""

from __future__ import annotations

import os

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

import config as cfg
from core import settings_store
from ui.help import help_button
from ui.screens.autocal_screen import _button, _card, _label
from ui.theme import CLR_ACCENT, CLR_TEXT

_VAL = f"color: {CLR_ACCENT}; background: transparent; font-size: 14px; font-weight: bold;"
_STEP_BTN = "min-height: 40px; min-width: 46px; max-width: 46px; font-size: 18px; padding: 0;"


class SettingsScreen(QWidget):
    exit_requested = pyqtSignal()

    def __init__(self, hw, parent=None) -> None:
        super().__init__(parent)
        self._hw = hw
        self._rows: dict[str, QLabel] = {}
        self._info: dict[str, QLabel] = {}
        self._build_ui()

    # ── layout ────────────────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 6, 8, 6)
        root.setSpacing(6)
        title = QLabel("SETTINGS & MACHINE INFO")
        title.setStyleSheet(f"color: {CLR_ACCENT}; font-size: 20px; font-weight: bold;")
        head = QHBoxLayout()
        head.addWidget(title, 1)
        head.addWidget(help_button("settings"))
        root.addLayout(head)

        body = QHBoxLayout()
        body.setSpacing(8)
        prefs, pl = _card("OPERATOR SETTINGS  (saved)")
        grid = QGridLayout()
        grid.setVerticalSpacing(6)
        self._toggle_row(grid, 0, "Start-up units", "DEFAULT_UNIT_MM", ("INCH", "MM"))
        self._toggle_row(grid, 1, "Limit alarm sound", "LIMIT_SOUND", ("OFF", "ON"))
        self._toggle_row(grid, 2, "Pass / job beeps", "SOUND_EVENTS", ("OFF", "ON"))
        self._step_row(grid, 3, "Thread spring passes", "THRD_AUTO_SPRING", 1)
        self._step_row(grid, 4, "C391 gauge offset (mm)", "THRD_C391", 0.01)
        pl.addLayout(grid)
        pl.addWidget(_label("Units apply at the next start; the others apply now. "
                            "Jog ratio and handwheel direction are set on the DRO screen.", 12))
        pl.addStretch(1)
        body.addWidget(prefs, 1)

        info, il = _card("MACHINE  (in use now)")
        igrid = QGridLayout()
        igrid.setVerticalSpacing(3)
        for i, key in enumerate(["Z steps / mm", "X steps / mm", "Calibration", "Z handwheel",
                                 "X handwheel", "Max step rate", "Spindle range", "Feed range",
                                 "Hardware", "Log file"]):
            igrid.addWidget(_label(key, 12, wrap=False), i, 0)
            val = QLabel()
            val.setStyleSheet(f"color: {CLR_TEXT}; background: transparent; font-size: 12px;")
            igrid.addWidget(val, i, 1)
            self._info[key] = val
        il.addLayout(igrid)
        il.addStretch(1)
        body.addWidget(info, 1)
        root.addLayout(body, 1)

        bar = QHBoxLayout()
        bar.addStretch(1)
        exit_btn = _button("\u2190 EXIT")
        exit_btn.setMinimumWidth(150)
        exit_btn.clicked.connect(self.exit_requested.emit)
        bar.addWidget(exit_btn)
        root.addLayout(bar)

    def _toggle_row(self, grid, row, text, key, labels) -> None:
        grid.addWidget(_label(text, 13, wrap=False), row, 0)
        btn = QPushButton()
        btn.setCheckable(True)
        btn.setMinimumHeight(40)
        btn.setObjectName("wheel_toggle")
        btn._labels = labels
        btn.setChecked(bool(getattr(cfg, key)))
        btn.setText(labels[btn.isChecked()])

        def flip(on, b=btn):
            settings_store.save_pref(key, on)
            b.setText(labels[on])
        btn.toggled.connect(flip)
        grid.addWidget(btn, row, 1, 1, 3)
        self._rows[key] = btn

    def _step_row(self, grid, row, text, key, step) -> None:
        grid.addWidget(_label(text, 13, wrap=False), row, 0)
        minus, plus = QPushButton("\u2212"), QPushButton("+")
        val = QLabel()
        val.setAlignment(Qt.AlignCenter)
        val.setStyleSheet(_VAL)
        for col, (b, sign) in enumerate(((minus, -1), (plus, 1))):
            b.setStyleSheet(_STEP_BTN)
            b.setAutoRepeat(True)
            b.clicked.connect(lambda _c=False, s=sign: self._nudge(key, s * step))
            grid.addWidget(b, row, 1 if sign < 0 else 3)
        grid.addWidget(val, row, 2)
        self._rows[key] = val

    # ── behaviour ─────────────────────────────────────────────────────────────

    def _nudge(self, key: str, delta) -> None:
        settings_store.save_pref(key, round(getattr(cfg, key) + delta, 4))
        self.refresh()

    def refresh(self) -> None:
        for key, w in self._rows.items():
            if isinstance(w, QPushButton):
                w.blockSignals(True)
                w.setChecked(bool(getattr(cfg, key)))
                w.setText(w._labels[w.isChecked()])
                w.blockSignals(False)
        self._rows["THRD_AUTO_SPRING"].setText(str(cfg.THRD_AUTO_SPRING))
        self._rows["THRD_C391"].setText(f"{cfg.THRD_C391:.2f}")

        path = cfg.AUTOCAL_FILE if os.path.isabs(cfg.AUTOCAL_FILE) else os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), cfg.AUTOCAL_FILE)
        z_turn, x_turn = cfg.Z_HANDWHEEL, cfg.X_HANDWHEEL
        info = {
            "Z steps / mm": f"{cfg.Z_STEPS_PER_MM:.2f}",
            "X steps / mm": f"{cfg.X_STEPS_PER_MM:.2f}",
            "Calibration": "autocal.json (screen)" if os.path.exists(path) else "config.py",
            "Z handwheel": f"{z_turn / 25.4:.4f} in / turn, {cfg.Z_ENC_CNT_PER_REV:g} counts",
            "X handwheel": f"{x_turn / 25.4:.4f} in / turn, {cfg.X_ENC_CNT_PER_REV:g} counts",
            "Max step rate": f"{cfg.MAX_STEP_RATE_HZ / 1000:g} kHz",
            "Spindle range": f"{cfg.SPNDL_RPM_MIN:.0f} - {cfg.SPNDL_RPM_MAX:.0f} rpm",
            "Feed range": f"{cfg.FEED_RATE_MIN_MM / 25.4:.1f} - {cfg.FEED_RATE_MAX_MM / 25.4:.0f} IPM",
            "Hardware": type(self._hw).__name__,
            "Log file": cfg.LOG_FILE,
        }
        for key, text in info.items():
            self._info[key].setText(text)

    def showEvent(self, event) -> None:   # noqa: N802 (Qt naming)
        self.refresh()
        super().showEvent(event)
