"""Simulator runner error paths (script errors, crashes, wait timeouts), CSV dump, UI stall;
plus the work-view slot and the WAV player used by the limit alarm."""

import os
import sys

if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt5.QtWidgets import QApplication, QVBoxLayout, QWidget

import config as cfg
import sim.runner as runner_mod
from sim.jobs import JOBS, ScriptError, Wait
from sim.runner import SimRunner

app = QApplication.instance() or QApplication([])


def _run_with_script(monkeypatch, script, **kw):
    monkeypatch.setattr(runner_mod, "script_for", lambda op, job: script(op))
    return SimRunner([JOBS["cove"]], fast=True, **kw).run()


def test_script_error_is_reported_not_raised(monkeypatch):
    def script(op):
        yield 0.01
        raise ScriptError("handwheel did not reach 5 mm")
    (rep,) = _run_with_script(monkeypatch, script, out_dir=None)
    assert rep.error == "handwheel did not reach 5 mm" and not rep.ok


def test_script_crash_is_reported(monkeypatch):
    def script(op):
        yield 0.0
        raise KeyError("oops")
    (rep,) = _run_with_script(monkeypatch, script, out_dir=None)
    assert rep.error.startswith("script crashed") and "oops" in rep.error


def test_wait_timeout_is_reported(monkeypatch):
    def script(op):
        yield Wait(lambda: False, 0.05, "the spindle")
    (rep,) = _run_with_script(monkeypatch, script, out_dir=None)
    assert rep.error == "timed out waiting for the spindle"


def test_job_timeout(monkeypatch):
    monkeypatch.setattr(runner_mod, "JOB_TIMEOUT_S", 0.05)

    def script(op):
        while True:
            yield 0.01
    (rep,) = _run_with_script(monkeypatch, script, out_dir=None)
    assert "timed out after" in rep.error


def test_csv_report_files_and_ui_stall(monkeypatch, tmp_path):
    def script(op):
        op.hw.x_step(10)
        op.hw.z_step(-5)
        yield 0.3                                    # long enough for a UI stall to happen
    (rep,) = _run_with_script(monkeypatch, script, out_dir=str(tmp_path), csv=True, ui_stall_ms=5)
    names = os.listdir(tmp_path)
    assert any(n.endswith("_cove_path.csv") for n in names)
    assert any(n.endswith("_report.txt") for n in names) and any(n.endswith("_report.json") for n in names)
    rows = open(next(tmp_path.glob("*_path.csv"))).read().splitlines()
    assert rows[0] == "t_s,z_mm,x_mm" and len(rows) >= 3


def test_verification_crash_does_not_hide_the_run(monkeypatch):
    monkeypatch.setattr(runner_mod, "verify_job", lambda *a: 1 / 0)

    def script(op):
        yield 0.0
    (rep,) = _run_with_script(monkeypatch, script, out_dir=None)
    assert rep.error.startswith("verification crashed")


# ── work view slot (animation off / on) ──────────────────────────────────────

def test_work_view_slot_off_adds_only_a_stretch(monkeypatch):
    from ui import work_view_slot
    monkeypatch.setattr(cfg, "ANIMATION_ENABLED", False)
    host = QWidget()
    lay = QVBoxLayout(host)
    assert work_view_slot.add_work_view(lay, mode=None) is None
    assert lay.count() == 1 and lay.itemAt(0).spacerItem() is not None


def test_work_view_slot_on_creates_the_view(monkeypatch, hw_state):
    from modes.profile_mode import ProfileMode
    from ui import work_view_slot
    monkeypatch.setattr(cfg, "ANIMATION_ENABLED", True)
    host = QWidget()
    lay = QVBoxLayout(host)
    view = work_view_slot.add_work_view(lay, ProfileMode(hw_state[0]))
    assert view is not None and lay.count() == 1


# ── limit alarm WAV player ───────────────────────────────────────────────────

def test_wav_player_tries_devices_until_one_works(monkeypatch):
    from ui.screens.main_screen import MainScreen
    tried = []

    class Proc:
        def __init__(self, args, **_kw):
            tried.append(args[2])
            self.returncode = 1 if len(tried) == 1 else 0

        def poll(self):
            return self.returncode

    monkeypatch.setattr("shutil.which", lambda _n: "/usr/bin/aplay")
    monkeypatch.setattr("subprocess.Popen", Proc)
    monkeypatch.setattr("time.sleep", lambda _s: None)
    assert MainScreen._spawn_wav_player("alarm.wav") is True
    assert tried == ["hdmi:CARD=vc4hdmi1,DEV=0", "hdmi:CARD=vc4hdmi0,DEV=0"]

    def broken(*_a, **_k):
        raise OSError("no device")
    monkeypatch.setattr("subprocess.Popen", broken)
    assert MainScreen._spawn_wav_player("alarm.wav") is False
