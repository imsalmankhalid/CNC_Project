"""
Simulator runner
================
Builds the real HMI (``ui.app.MainWindow``) on simulated motors and spindle
(``RecordingSim``), plays the job scripts with the scripted operator, then
verifies the recorded tool path and the trace log of every job.

* headless: Qt event loop pumped by ``run()`` (tests, CI, quick checks)
* live: the HMI window plus a "Simulator" console window show the operator's
  actions and, at the end, the PASS/FAIL report.
"""

from __future__ import annotations

import logging
import os
import tempfile
import time
from datetime import datetime
from typing import Callable, Iterable, Optional

import config as cfg
from core.state_manager import get_state, reset_state
from sim.jobs import JOBS, Operator, ScriptError, Wait, script_for
from sim.recorder import RecordingSim, TraceCapture
from sim.verify import JobReport, format_report, report_html, report_json, verify_job

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(HERE, "logs", "sim")
JOB_TIMEOUT_S = 900.0


class SimRunner:
    def __init__(self, jobs: Iterable[str], *, live: bool = False, fast: bool = False,
                 backlash: Optional[dict] = None, out_dir: Optional[str] = OUT_DIR,
                 pace: Optional[float] = None, say: Optional[Callable[[str], None]] = None,
                 cfg_overrides: Optional[dict] = None, csv: bool = False, ui_stall_ms: float = 0.0) -> None:
        self.csv = csv
        self.ui_stall_ms = ui_stall_ms
        self._next_stall = 0.0
        self.jobs = [JOBS[j] if isinstance(j, str) and j in JOBS else j for j in jobs]
        unknown = [j for j in self.jobs if isinstance(j, str)]
        if unknown:
            raise ValueError(f"unknown job(s) {unknown}; choose from {list(JOBS)}")
        self.job_names = [j.name for j in self.jobs]
        self.live, self.fast, self.backlash = live, fast, backlash
        self.out_dir = out_dir
        self.pace = (0.45 if live else 0.0) if pace is None else pace
        self._say_cb = say
        self.reports: list[JobReport] = []
        self.done = False
        self._stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self._cfg_overrides = cfg_overrides or {}
        self._saved_cfg: dict = {}
        self._tmp = tempfile.TemporaryDirectory(prefix="mbw_sim_")
        self.console = None

    # ── setup / teardown ─────────────────────────────────────────────────────

    def _patch_cfg(self) -> None:
        patch = {"FULLSCREEN": False, "DEBUG_HAL": False,
                 "USER_SETTINGS_FILE": os.path.join(self._tmp.name, "user_settings.json"),
                 "AUTOCAL_FILE": os.path.join(self._tmp.name, "autocal.json"),
                 "AUTOCAL_HISTORY_FILE": os.path.join(self._tmp.name, "autocal_history.jsonl"),
                 "ANIMATION_ENABLED": False}
        if self.fast:
            patch.update(MAX_STEP_RATE_HZ=40_000, JOG_Z_MAX_RATE_SPS=30_000)
        patch.update(self._cfg_overrides)
        for k, v in patch.items():
            if hasattr(cfg, k):
                self._saved_cfg[k] = getattr(cfg, k)
                setattr(cfg, k, v)
        os.environ["LATHE_DEBUG_HAL"] = "0"

    def start(self) -> None:
        from PyQt5.QtWidgets import QApplication
        self.app = QApplication.instance() or QApplication([])
        self._patch_cfg()
        reset_state()
        self.hw = RecordingSim(backlash=self.backlash)
        self.hw.initialise()

        root = logging.getLogger()
        self._root_level = root.level
        root.setLevel(logging.DEBUG)
        self.capture = TraceCapture()
        root.addHandler(self.capture)
        self._file_handler: Optional[logging.Handler] = None

        from ui.app import MainWindow
        self.win = MainWindow(hw=self.hw)
        self.state = get_state()
        self.win.resize(cfg.DISPLAY_WIDTH, cfg.DISPLAY_HEIGHT)
        self.win.setWindowTitle("MbW Lathe - SIMULATOR")
        if self.live:
            from sim.console import SimConsole
            self.console = SimConsole(self.jobs)
            self.win.move(40, 60)
            self.win.show()
            self.console.move(40 + cfg.DISPLAY_WIDTH + 20, 60)
            self.console.show()
        self.op = Operator(self.win, self.hw, self.state, self.say, pace=self.pace)
        self._queue = list(self.jobs)
        self._gen = None
        self._next_job()

    def close(self) -> None:
        self._end_file_log()
        logging.getLogger().removeHandler(self.capture)
        logging.getLogger().setLevel(self._root_level)
        try:
            self.win.close()
        finally:
            for k, v in self._saved_cfg.items():
                setattr(cfg, k, v)
            self._saved_cfg.clear()
            self._tmp.cleanup()

    # ── narration ────────────────────────────────────────────────────────────

    def say(self, text: str) -> None:
        logging.getLogger("sim").info("operator: %s", text)
        if self._say_cb:
            self._say_cb(text)
        if self.console:
            self.console.say(text)

    # ── job sequencing ───────────────────────────────────────────────────────

    def _start_file_log(self, name: str) -> None:
        self._end_file_log()
        if not self.out_dir:
            return
        os.makedirs(self.out_dir, exist_ok=True)
        h = logging.FileHandler(os.path.join(self.out_dir, f"{self._stamp}_{name}.log"), encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%H:%M:%S"))
        logging.getLogger().addHandler(h)
        self._file_handler = h
        logging.getLogger("log_setup").info(
            "machine.geometry z_steps_mm=%.6g x_steps_mm=%.6g z_cal=%s x_cal=%s max_step_hz=%s",
            cfg.Z_STEPS_PER_MM, cfg.X_STEPS_PER_MM, cfg.Z_STEPS_PER_MM_CAL, cfg.X_STEPS_PER_MM_CAL,
            cfg.MAX_STEP_RATE_HZ)

    def _end_file_log(self) -> None:
        if getattr(self, "_file_handler", None):
            logging.getLogger().removeHandler(self._file_handler)
            self._file_handler.close()
            self._file_handler = None

    def _next_job(self) -> None:
        if not self._queue:
            self._finish()
            return
        self.job = self._queue.pop(0)
        name = self.job.name
        self.rep = JobReport(name, self.job.title, self.job.kind)
        self.reports.append(self.rep)
        self._start_file_log(name)
        self.say(f"=== {self.job.title}")
        if self.console:
            self.console.job_started(name)
        self.hw.stop_spindle()
        self.hw.rev_times.clear()
        self.capture.records.clear()
        self._sample0 = len(self.hw.samples)
        self._t0 = time.perf_counter()
        self._gen = script_for(self.op, self.job)
        self._sleep_until = 0.0
        self._wait: Optional[Wait] = None

    def _end_job(self, error: str = "") -> None:
        rep, job = self.rep, self.job
        rep.seconds = time.perf_counter() - self._t0
        if error:
            rep.error = error
            self.say(f"!! {error}")
            self._abort_motion()
        self.hw.stop_spindle()
        samples = self.hw.samples[self._sample0:]
        if self.csv and self.out_dir:
            zc, xc = cfg.Z_STEPS_PER_MM, cfg.X_STEPS_PER_MM
            with open(os.path.join(self.out_dir, f"{self._stamp}_{job.name}_path.csv"), "w") as fh:
                fh.write("t_s,z_mm,x_mm\n")
                fh.writelines(f"{t - self._t0:.6f},{z / zc:.5f},{x / xc:.5f}\n" for t, z, x in samples)
        try:
            verify_job(rep, job, self.win, samples, list(self.capture.records), list(self.hw.rev_times))
        except Exception as exc:                       # a broken check must not hide the others
            rep.error = rep.error or f"verification crashed: {exc!r}"
            logging.getLogger("sim").exception("verification crashed")
        logging.getLogger("sim").info("report:%s", format_report([rep]))
        if self.console:
            self.console.job_finished(rep)
        self._gen = None
        self._next_job()

    def _abort_motion(self) -> None:
        for mode in (self.win._thread_mode, self.win._profile_mode, self.win._radius_mode):
            mode.exit()
            t = getattr(mode, "_motion_thread", None)
            if t and t.is_alive():
                t.join(5.0)
        self.win._return_to_main()

    def _finish(self) -> None:
        self.done = True
        self._end_file_log()
        text = format_report(self.reports)
        if self.out_dir:
            os.makedirs(self.out_dir, exist_ok=True)
            base = os.path.join(self.out_dir, f"{self._stamp}_report")
            with open(base + ".txt", "w", encoding="utf-8") as fh:
                fh.write(text + "\n")
            with open(base + ".json", "w", encoding="utf-8") as fh:
                fh.write(report_json(self.reports))
            with open(base + ".html", "w", encoding="utf-8") as fh:
                fh.write(report_html(self.reports, {r.name: f"{self._stamp}_{r.name}.log" for r in self.reports}))
            self.report_path = base + ".txt"
            self.report_html_path = base + ".html"
        if self.console:
            self.console.show_report(self.reports, text)

    # ── driver ───────────────────────────────────────────────────────────────

    def _stall(self) -> None:
        """Stress: hold the GIL on the UI thread for ui_stall_ms every 0.25 s, like a slow repaint.
        Index-pulse callbacks and the motion thread are delayed exactly as on a busy Pi."""
        now = time.perf_counter()
        if not self.ui_stall_ms or now < self._next_stall:
            return
        self._next_stall = now + 0.25
        if not hasattr(self, "_stall_unit"):
            t = time.perf_counter()
            sum(range(300_000))
            self._stall_unit = 300_000 / max((time.perf_counter() - t) * 1000.0, 1e-3)
        sum(range(int(self._stall_unit * self.ui_stall_ms)))     # C loop: never releases the GIL

    def step(self) -> None:
        """Advance the current script as far as it can go without waiting."""
        if self.done or self._gen is None:
            return
        self._stall()
        for _ in range(200):
            now = time.perf_counter()
            if now - self._t0 > JOB_TIMEOUT_S:
                self._end_job(f"job timed out after {JOB_TIMEOUT_S:.0f} s")
                return
            if now < self._sleep_until:
                return
            if self._wait is not None:
                if self._wait.pred():
                    self._wait = None
                elif now > self._wait_deadline:
                    what = self._wait.what
                    self._wait = None
                    self._end_job(f"timed out waiting for {what}")
                    return
                else:
                    return
            try:
                y = next(self._gen)
            except StopIteration:
                self._end_job()
                return
            except ScriptError as exc:
                self._end_job(str(exc))
                return
            except Exception as exc:
                logging.getLogger("sim").exception("script crashed")
                self._end_job(f"script crashed: {exc!r}")
                return
            if isinstance(y, Wait):
                self._wait, self._wait_deadline = y, now + y.timeout
            elif y:
                self._sleep_until = now + y

    def run(self) -> list[JobReport]:
        """Headless: pump Qt events and step the scripts until every job is done."""
        self.start()
        try:
            while not self.done:
                self.app.processEvents()
                self.step()
                time.sleep(0.002)
        finally:
            self.close()
        return self.reports

    def run_live(self, auto_close_s: Optional[float] = None) -> list[JobReport]:
        """On screen: QTimer drives the scripts; the windows stay open after the report
        (or close auto_close_s seconds after it)."""
        from PyQt5.QtCore import QTimer
        self.start()
        timer = QTimer()

        def tick():
            self.step()
            if self.done and auto_close_s is not None and not getattr(self, "_closing", False):
                self._closing = True
                QTimer.singleShot(int(auto_close_s * 1000), self.app.quit)

        timer.timeout.connect(tick)
        timer.start(10)
        self.console.closed.connect(self.app.quit)
        self.win.destroyed.connect(self.app.quit)
        try:
            self.app.exec_()
        finally:
            timer.stop()
            if not self.done:
                self._abort_motion()
            self.close()
        return self.reports
