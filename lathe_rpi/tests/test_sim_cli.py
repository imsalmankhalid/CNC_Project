"""sim_run.py command line, the live simulator console, and a live (windowed) run."""

import os
import sys

if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt5.QtWidgets import QApplication

import sim_run
from sim.jobs import JOBS
from sim.verify import Check, JobReport

app = QApplication.instance() or QApplication([])


def test_verify_log_cli_good_and_empty(tmp_path, capsys):
    empty = tmp_path / "empty.log"
    empty.write_text("12:00:00 INFO    x: hello\n")
    assert sim_run.main(["--verify-log", str(empty)]) == 2
    assert "no trace records" in capsys.readouterr().out
    bad = tmp_path / "fault.log"
    bad.write_text("12:00:00 WARNING modes: motion.fault mode=Threading reason=E-STOP\n")
    assert sim_run.main(["--verify-log", str(bad)]) == 1
    assert "FAIL" in capsys.readouterr().out


def test_run_cli_reports_exit_code(monkeypatch, capsys):
    made = {}

    class FakeRunner:
        def __init__(self, jobs, **kw):
            made.update(jobs=jobs, **kw)
            self.report_path = "logs/sim/x_report.txt"

        def run(self, _auto_close=None):
            rep = JobReport("cove", "Cove", "radius")
            rep.add("path", "Finished radius", True, "4.2", "4.2")
            return [rep]

        run_live = run

    monkeypatch.setattr("sim.runner.SimRunner", FakeRunner)
    assert sim_run.main(["--headless", "--job", "cove", "--backlash", "3"]) == 0
    assert made["jobs"] == ["cove"] and made["backlash"] == {"Z": 3, "X": 3} and not made["live"]
    assert "1/1 jobs passed" in capsys.readouterr().out
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    assert sim_run.main(["--job", "all"]) == 0
    assert made["jobs"] == list(JOBS) and made["live"]
    os.environ["QT_QPA_PLATFORM"] = "offscreen"


def test_console_shows_jobs_results_and_closes():
    from sim.console import SimConsole
    jobs = [JOBS["cove"], JOBS["profile"]]
    con = SimConsole(jobs)
    con.say("=== Cove")
    con.say("!! something")
    con.job_started("cove")
    assert "running" in con._jobs.text()
    rep = JobReport("cove", "Cove", "radius")
    rep.add("path", "Finished radius", True, "4.2", "4.2")
    con.job_finished(rep)
    con.show_report([rep], "")
    assert "PASS" in con._jobs.text() and "1/1 jobs passed" in con._log.toPlainText()
    closed = []
    con.closed.connect(lambda: closed.append(1))
    con.close()
    assert closed == [1]


def test_live_run_closes_itself_after_the_report():
    from sim.runner import SimRunner
    from tests.test_simulator import SMALL_PROFILE
    runner = SimRunner([SMALL_PROFILE], live=True, fast=True, pace=0.0, out_dir=None)
    reports = runner.run_live(auto_close_s=0.05)
    assert len(reports) == 1 and reports[0].checks
    assert "1/1" in runner.console._log.toPlainText() or "0/1" in runner.console._log.toPlainText()


def test_unknown_job_is_rejected():
    from sim.runner import SimRunner
    with pytest.raises(ValueError, match="unknown job"):
        SimRunner(["nope"])
