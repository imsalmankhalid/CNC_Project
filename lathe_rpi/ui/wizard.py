"""
Wizard screens
==============
Shared layout for the thread / profile / radius wizards (800 x 480):

    header      title                                     live X / Z DRO
    step track  1 Setup - 2 Touch-off - 3 Positions - 4 Cut - 5 Done
    prompt      what to do now
    hero card   [-]  big value (or live DRO / run progress)  [+]     <- hold to repeat
    lower area  job summary, or the live work view once the job is set up
    buttons     [EXIT]                                   [ACCEPT / RUN]

A subclass only describes its steps (``STEPS``), phases (``PHASES``), the text
for each step (``hero``) and the job summary (``summary``); the layout, the
refresh logic and the touch behaviour live here.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
import logging
from typing import Optional

from PyQt5.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QPainter, QPen
from PyQt5.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QProgressBar, QPushButton,
    QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)

import config as cfg
from core.state_manager import get_state
from log_setup import KV
from ui import sounds
from ui.help import help_button
from ui.theme import CLR_ACCENT, CLR_AMBER, CLR_BORDER, CLR_GREEN, CLR_RED, CLR_TEXT

log = logging.getLogger("ui.wizard")


@dataclass(frozen=True)
class StepSpec:
    prompt: str
    kind: str = "choice"      # choice (-/+), touch (live DRO), ready (run button), run, done, stop
    action: str = "ACCEPT"    # label of the main button


# ── helpers ───────────────────────────────────────────────────────────────────

def fmt_len(mm: float, signed: bool = False) -> str:
    """A length in the DRO's unit (inch by default)."""
    st = get_state()
    v, unit, dec = (mm, "mm", 3) if st.unit_mm else (mm / 25.4, "in", 4)
    return f"{v:{'+' if signed else ''}.{dec}f} {unit}"


class RepeatButton(QPushButton):
    """Calls ``step`` on press and keeps calling it while held, getting faster."""

    step = pyqtSignal()

    FIRST_MS, MIN_MS = 450, 45

    def __init__(self, text: str, parent=None) -> None:
        super().__init__(text, parent)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._repeat)
        self.pressed.connect(self._start)
        self.released.connect(self._timer.stop)

    def _start(self) -> None:
        self.step.emit()
        self._timer.start(self.FIRST_MS)

    def _repeat(self) -> None:
        self.step.emit()
        self._timer.setInterval(max(self.MIN_MS, int(self._timer.interval() * 0.8)))


class StepTrack(QWidget):
    """Numbered phase dots with names: done = green, current = cyan, next = outline."""

    def __init__(self, names: list[str], parent=None) -> None:
        super().__init__(parent)
        self._names = names
        self._current = 0
        self.setFixedHeight(40)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_current(self, index: int) -> None:
        if index != self._current:
            self._current = index
            self.update()

    def paintEvent(self, _event) -> None:   # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        n, w = len(self._names), self.width()
        radius, cy = 10.0, 11.0
        xs = [w * (i + 0.5) / n for i in range(n)]
        for i in range(n - 1):
            p.setPen(QPen(QColor(CLR_GREEN if i < self._current else CLR_BORDER), 3))
            p.drawLine(QPointF(xs[i] + radius, cy), QPointF(xs[i + 1] - radius, cy))
        num_font = QFont("Segoe UI, Helvetica, Arial")
        num_font.setPixelSize(13)
        num_font.setBold(True)
        name_font = QFont("Segoe UI, Helvetica, Arial")
        name_font.setPixelSize(12)
        for i, (x, name) in enumerate(zip(xs, self._names)):
            done, now = i < self._current, i == self._current
            circle = QRectF(x - radius, cy - radius, 2 * radius, 2 * radius)
            if now:
                glow = QColor(CLR_ACCENT)
                glow.setAlpha(70)
                p.setPen(Qt.NoPen)
                p.setBrush(glow)
                p.drawEllipse(circle.adjusted(-4, -4, 4, 4))
            p.setPen(QPen(QColor(CLR_GREEN if done else CLR_ACCENT if now else CLR_TEXT), 2))
            p.setBrush(QColor(CLR_GREEN) if done else QColor(CLR_ACCENT) if now else QColor("#0d0d0d"))
            p.drawEllipse(circle)
            p.setFont(num_font)
            p.setPen(QColor("#04202a") if (done or now) else QColor(CLR_TEXT))
            p.drawText(circle, Qt.AlignCenter, str(i + 1))
            p.setFont(name_font)
            p.setPen(QColor(CLR_ACCENT if now else CLR_TEXT))
            p.drawText(QRectF(x - w / n / 2, cy + radius + 1, w / n, 16), Qt.AlignHCenter, name)
        p.end()


# ── the screen ────────────────────────────────────────────────────────────────

class WizardScreen(QWidget):
    exit_requested = pyqtSignal()
    _step_signal = pyqtSignal(int)      # modes notify from motion threads; Qt queues to the GUI thread

    TITLE = ""
    HELP_TOPIC = "main"
    PHASES: list[tuple[str, tuple[int, ...]]] = []
    STEPS: dict[int, StepSpec] = {}
    VIEW_STEPS: frozenset[int] = frozenset()      # steps where the lower area shows the work view

    def __init__(self, mode, parent=None) -> None:
        super().__init__(parent)
        self._mode = mode
        self._view = None
        self._build_ui()
        self._step_signal.connect(self._on_step_changed)
        self._mode.register_step_changed(self._step_signal.emit)
        self._refresh()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(100)
        self._tick()

    # ── subclass hooks ───────────────────────────────────────────────────────

    def hero(self, step: int) -> tuple[str, str]:
        """(big text, small text) for choice / ready / done / stop steps."""
        return "", ""

    def summary(self) -> list[tuple[str, str]]:
        return []

    def hint(self, step: int) -> str:
        """Small text under the live DRO on touch-off steps."""
        return "Move the slides with the handwheels"

    def is_running(self) -> bool:
        return self._mode.step == 30

    def progress(self) -> Optional[tuple[int, int]]:
        return None

    def run_text(self) -> tuple[str, str]:
        return "", ""

    # ── construction ─────────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 6, 12, 8)
        root.setSpacing(6)

        head = QHBoxLayout()
        title = QLabel(self.TITLE)
        title.setObjectName("wizard_title")
        head.addWidget(title)
        head.addStretch(1)
        self._live_x = QLabel()
        self._live_z = QLabel()
        for lbl in (self._live_x, self._live_z):
            lbl.setObjectName("wizard_dro")
            head.addWidget(lbl)
        head.itemAt(head.count() - 1).widget().setContentsMargins(14, 0, 0, 0)
        head.addSpacing(8)
        head.addWidget(help_button(self.HELP_TOPIC))
        root.addLayout(head)

        self._track = StepTrack([name for name, _ in self.PHASES])
        root.addWidget(self._track)

        self._prompt = QLabel()
        self._prompt.setObjectName("wizard_prompt")
        self._prompt.setWordWrap(True)
        root.addWidget(self._prompt)

        root.addWidget(self._build_hero())

        self._lower = QStackedWidget()
        self._lower.addWidget(self._build_summary())
        self._view = self._make_view()
        if self._view is not None:
            self._lower.addWidget(self._view)
        root.addWidget(self._lower, stretch=1)

        nav = QHBoxLayout()
        nav.setSpacing(10)
        self._btn_exit = QPushButton("\u2715  EXIT")
        self._btn_exit.setObjectName("wizard_exit")
        self._btn_exit.clicked.connect(self._on_exit)
        self._btn_ok = QPushButton("\u2713  ACCEPT")
        self._btn_ok.setObjectName("wizard_primary")
        self._btn_ok.clicked.connect(self._on_ok)
        nav.addWidget(self._btn_exit)
        nav.addStretch(1)
        nav.addWidget(self._btn_ok)
        root.addLayout(nav)
        self._btn_run = self._btn_ok          # one main button; its label changes per step

    def _build_hero(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        lay = QHBoxLayout(card)
        lay.setContentsMargins(12, 6, 12, 6)
        lay.setSpacing(12)
        self._btn_dec = RepeatButton("\u2212")
        self._btn_inc = RepeatButton("+")
        for b, fn in ((self._btn_dec, self._mode.select_prev), (self._btn_inc, self._mode.select_next)):
            b.setObjectName("wizard_step")
            b.step.connect(fn)
        mid = QVBoxLayout()
        mid.setSpacing(2)
        self._value = QLabel()
        self._value.setObjectName("hero_value")
        self._value.setAlignment(Qt.AlignCenter)
        self._sub = QLabel()
        self._sub.setObjectName("hero_sub")
        self._sub.setAlignment(Qt.AlignCenter)
        self._sub.setWordWrap(True)
        self._bar = QProgressBar()
        self._bar.setObjectName("wizard_bar")
        self._bar.setTextVisible(False)
        self._bar.setFixedHeight(10)
        mid.addWidget(self._value)
        mid.addWidget(self._sub)
        mid.addWidget(self._bar)
        lay.addWidget(self._btn_dec)
        lay.addLayout(mid, stretch=1)
        lay.addWidget(self._btn_inc)
        return card

    def _build_summary(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        self._summary_grid = QGridLayout(card)
        self._summary_grid.setContentsMargins(16, 8, 16, 8)
        self._summary_grid.setHorizontalSpacing(14)
        self._summary_grid.setVerticalSpacing(2)
        self._summary_labels: list[tuple[QLabel, QLabel]] = []
        return card

    def _make_view(self):
        if not cfg.ANIMATION_ENABLED:
            return None
        from ui.work_view import WorkView
        return WorkView(self._mode)

    # ── refresh ──────────────────────────────────────────────────────────────

    def _on_step_changed(self, _step: int) -> None:
        self._refresh()

    def _phase_index(self, step: int) -> int:
        for i, (_, steps) in enumerate(self.PHASES):
            if step in steps:
                return i
        return len(self.PHASES) - 1

    def _refresh(self) -> None:
        mode = self._mode
        step = mode.step
        spec = self.STEPS.get(step, StepSpec(""))
        kind = "run" if self.is_running() else spec.kind

        self._track.set_current(self._phase_index(step))
        self._prompt.setText("Running ..." if kind == "run" else spec.prompt)

        choice = kind == "choice"
        self._btn_dec.setVisible(choice)
        self._btn_inc.setVisible(choice)

        if kind == "touch":
            big, small = self._dro_text(), self.hint(step)
        elif kind == "run":
            big, small = self.run_text()
        else:
            big, small = self.hero(step)
        self._value.setText(big)
        if mode.fault:
            self._sub.setText(f"\u2715  {mode.fault}")
            self._sub.setStyleSheet(f"color: {CLR_RED}; font-weight: bold;")
        else:
            self._sub.setText(small)
            self._sub.setStyleSheet("")
        self._sub.setVisible(bool(self._sub.text()))

        prog = self.progress() if kind == "run" else None
        self._bar.setVisible(prog is not None)
        if prog is not None:
            self._bar.setRange(0, max(1, prog[1]))
            self._bar.setValue(prog[0])
        self._cue(kind, prog)

        # Main button: hidden while running and when the wizard is over.
        self._btn_ok.setVisible(kind not in ("run", "done", "stop"))
        self._btn_ok.setText(f"\u2713  {spec.action}" if kind != "ready" else f"\u25b6  {spec.action}")
        self._btn_exit.setText("\u25a0  STOP" if kind == "run" else "\u2715  EXIT")

        self._refresh_summary()
        if self._view is not None:
            self._lower.setCurrentIndex(1 if step in self.VIEW_STEPS else 0)

    def _cue(self, kind: str, prog: Optional[tuple[int, int]]) -> None:
        """Beep when a pass completes and when the job is done."""
        last_kind, last_pass = getattr(self, "_cue_state", (kind, None))
        if kind == "done" and last_kind != "done":
            sounds.play("job_done")
        elif prog is not None and last_pass is not None and prog[0] > last_pass:
            sounds.play("pass_done")
        self._cue_state = (kind, prog[0] if prog is not None else last_pass if kind == "run" else None)

    def _refresh_summary(self) -> None:
        rows = self.summary()
        while len(self._summary_labels) < len(rows):
            k, v = QLabel(), QLabel()
            k.setObjectName("summary_key")
            v.setObjectName("summary_val")
            i = len(self._summary_labels)
            self._summary_grid.addWidget(k, i % 4, (i // 4) * 2)
            self._summary_grid.addWidget(v, i % 4, (i // 4) * 2 + 1)
            self._summary_labels.append((k, v))
        for (k, v), (name, value) in zip(self._summary_labels, rows):
            k.setText(name)
            v.setText(value)
        for k, v in self._summary_labels[len(rows):]:
            k.setText("")
            v.setText("")

    def _dro_text(self) -> str:
        st = get_state()
        dec = 3 if st.unit_mm else 4
        return f"X {st.x_display():+.{dec}f}    Z {st.z_display():+.{dec}f}  {st.unit_label()}"

    def _tick(self) -> None:
        st = get_state()
        dec = 3 if st.unit_mm else 4
        u = st.unit_label()
        self._live_x.setText(f"X {st.x_display():+.{dec}f} {u}")
        self._live_z.setText(f"Z {st.z_display():+.{dec}f} {u}")
        if self._mode.step in self._live_steps():
            self._refresh()

    def _live_steps(self) -> frozenset[int]:
        """Steps whose text changes while nothing is clicked (live DRO, countdown, RPM)."""
        return frozenset(s for s, spec in self.STEPS.items() if spec.kind in ("touch", "ready", "run")) | {30}

    def _on_exit(self) -> None:
        log.info(KV("mode.exit", mode=self._mode_name(), step=self._mode.step))
        self._mode.exit()
        self.exit_requested.emit()

    def _mode_name(self) -> str:
        return type(self._mode).__name__.removesuffix("Mode")

    def _on_ok(self) -> None:
        """Main button: run the step, then log what the operator did and what was recorded."""
        before = self._mode.step
        st = get_state()
        self._mode.confirm()
        setup = {f.name: getattr(self._mode.setup, f.name) for f in fields(self._mode.setup)
                 if isinstance(getattr(self._mode.setup, f.name), (int, float, str))
                 and f.name not in ("mode", "step", "to", "fault", "z", "x")}
        log.info(KV("mode.confirm", mode=self._mode_name(), step=before, to=self._mode.step,
                    fault=self._mode.fault or "-", z=st.mtr_pos_z, x=st.mtr_pos_x, **setup))
