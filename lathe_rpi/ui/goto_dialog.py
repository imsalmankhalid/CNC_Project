"""GO TO dialog: pick a safe automatic Z move on the DRO screen (core/goto.py)."""

from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from core.goto import TARGETS, PositionMover
from core.state_manager import get_state
from ui.theme import CLR_AMBER, CLR_RED


def fmt_z(counts: int) -> str:
    """Z motor count as the DRO shows it (active zero, current unit)."""
    import config as cfg
    st = get_state()
    mm = (counts - st.mem_offset_z[st.active_mem_z]) / cfg.Z_STEPS_PER_MM
    return f"{mm:+.3f} mm" if st.unit_mm else f"{mm / 25.4:+.4f} in"


class GotoDialog(QDialog):
    def __init__(self, mover: PositionMover, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("GO TO")
        self.setModal(True)
        self.setWindowFlags(self.windowFlags() | Qt.FramelessWindowHint)
        self.setObjectName("main_screen")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.choice: str | None = None
        self.buttons: dict[str, QPushButton] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 14)
        root.setSpacing(10)
        title = QLabel("GO TO")
        title.setObjectName("wizard_title")
        root.addWidget(title)

        blocked = mover.blocked()
        st = get_state()
        for key, label in TARGETS.items():
            target = mover.target(key)
            where = "not set" if target is None else fmt_z(target)
            b = QPushButton(f"{label}     {where}")
            b.setObjectName("wizard_primary")
            b.setMinimumHeight(64)
            b.setEnabled(not blocked and target is not None and target != st.mtr_pos_z)
            b.clicked.connect(lambda _=False, k=key: self._pick(k))
            root.addWidget(b)
            self.buttons[key] = b

        self.note = QLabel(f"\u26a0  {blocked}" if blocked else
                           "Retract the tool in X first.  STOP or E-STOP halts the move at once.")
        self.note.setWordWrap(True)
        self.note.setStyleSheet(f"color: {CLR_RED if blocked else CLR_AMBER}; font-size: 14px;")
        root.addWidget(self.note)

        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("\u2715  CANCEL")
        cancel.setObjectName("wizard_exit")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        root.addLayout(row)
        self.resize(560, 300)

    def _pick(self, key: str) -> None:
        self.choice = key
        self.accept()
