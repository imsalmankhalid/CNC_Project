"""
Mode Selection Screen
=====================
Shown when the user taps MODES.  Touch-friendly grid of large mode buttons.
"""

from __future__ import annotations

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from ui.help import help_button
from ui.theme import CLR_ACCENT, CLR_TEXT


class ModeSelectScreen(QWidget):
    """Grid of large touch tiles: icon, name and what the mode does."""

    mode_selected = pyqtSignal(int)   # mode index (0/1/3/4); -1 = back; 90 = calibration; 91 = settings

    AUTOCAL_ID = 90
    SETTINGS_ID = 91

    _MODES = [
        (0, "\u25ce", "DRO / Handwheel", "Manual turning, half-nut feed, Z stop"),
        (1, "\u27e8\u27e9", "Thread Cutting", "Metric and UNC/UNF, automatic passes"),
        (3, "\u25b3", "Profile / Taper", "Up to 10 points, roughing + finish"),
        (4, "\u25d4", "Radius / Sphere", "Ball or cove with round or diamond insert"),
        (90, "\u2316", "Calibration", "Dial-indicator check of steps and handwheels"),
        (91, "\u2261", "Settings & Info", "Preferences and machine data in use"),
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        self._build_ui()

    @staticmethod
    def _tile(icon: str, name: str, desc: str) -> QPushButton:
        btn = QPushButton()
        btn.setObjectName("mode_btn")
        btn.setMinimumSize(240, 120)
        btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        lay = QVBoxLayout(btn)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(2)
        for text, style in ((icon, f"color: {CLR_ACCENT}; font-size: 24px;"),
                            (name, "font-size: 18px; font-weight: bold;"),
                            (desc, f"color: {CLR_TEXT}; font-size: 12px;")):
            lbl = QLabel(text)
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setWordWrap(True)
            lbl.setStyleSheet(style + " background: transparent;")
            lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
            lay.addWidget(lbl)
        return btn

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)

        title = QLabel("Select Operating Mode")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet(f"color: {CLR_ACCENT}; font-size: 22px; font-weight: bold;")
        head = QHBoxLayout()
        head.addSpacing(44)
        head.addWidget(title, 1)
        head.addWidget(help_button("modes"))
        root.addLayout(head)

        grid = QGridLayout()
        grid.setSpacing(10)
        for idx, (mode_id, icon, name, desc) in enumerate(self._MODES):
            btn = self._tile(icon, name, desc)
            btn.clicked.connect(lambda _checked, mid=mode_id: self.mode_selected.emit(mid))
            grid.addWidget(btn, idx // 3, idx % 3)
        root.addLayout(grid, 1)

        back_btn = QPushButton("\u2190 Back to DRO")
        back_btn.setMinimumHeight(52)
        back_btn.clicked.connect(lambda: self.mode_selected.emit(-1))  # -1 = cancel
        root.addWidget(back_btn)
