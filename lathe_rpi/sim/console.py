"""Side window for live simulator runs: job list, operator narration, results."""

from __future__ import annotations

import html

from PyQt5.QtCore import pyqtSignal
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import QLabel, QTextEdit, QVBoxLayout, QWidget

_OK, _BAD, _RUN, _WAIT = "#3ddc84", "#ff5252", "#ffd54f", "#9e9e9e"


class SimConsole(QWidget):
    closed = pyqtSignal()

    def __init__(self, jobs) -> None:
        super().__init__()
        self.setWindowTitle("MbW Simulator")
        self.resize(560, 480)
        self.setStyleSheet("background:#111; color:#eee;")
        self._titles = {j.name: j.title for j in jobs}
        self._status = {j.name: ("waiting", _WAIT) for j in jobs}
        lay = QVBoxLayout(self)
        title = QLabel("SIMULATOR  -  motors, spindle and operator are simulated")
        title.setStyleSheet("font-size:14px; font-weight:bold; color:#4fc3f7;")
        lay.addWidget(title)
        self._jobs = QLabel()
        self._jobs.setStyleSheet("font-size:13px;")
        lay.addWidget(self._jobs)
        self._log = QTextEdit(readOnly=True)
        self._log.setFont(QFont("Consolas", 9))
        self._log.setStyleSheet("background:#000; color:#ddd; border:1px solid #333;")
        lay.addWidget(self._log, 1)
        self._render_jobs()

    def _render_jobs(self) -> None:
        rows = [f"<span style='color:{c}'>&#9679;</span> {html.escape(self._titles[n])} "
                f"<span style='color:{c}'>{s}</span>" for n, (s, c) in self._status.items()]
        self._jobs.setText("<br>".join(rows))

    def say(self, text: str) -> None:
        color = "#4fc3f7" if text.startswith("===") else ("#ff5252" if text.startswith("!!") else "#ddd")
        self._log.append(f"<span style='color:{color}'>{html.escape(text)}</span>")

    def job_started(self, name: str) -> None:
        self._status[name] = ("running", _RUN)
        self._render_jobs()

    def job_finished(self, rep) -> None:
        self._status[rep.name] = ("PASS" if rep.ok else "FAIL", _OK if rep.ok else _BAD)
        self._render_jobs()
        for c in rep.checks:
            col = _OK if c.ok else _BAD
            self._log.append(f"<span style='color:{col}'>{'PASS' if c.ok else 'FAIL'}</span> "
                             f"{html.escape(c.name)}: {html.escape(c.measured)}")

    def show_report(self, reports, text: str) -> None:
        n_ok = sum(r.ok for r in reports)
        col = _OK if n_ok == len(reports) else _BAD
        self._log.append(f"<br><b style='color:{col}'>{n_ok}/{len(reports)} jobs passed</b> "
                         f"- full report in logs/sim/")

    def closeEvent(self, event) -> None:
        self.closed.emit()
        event.accept()
