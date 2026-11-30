"""Settings versions (core/settings_backup.py) and the calibration screen BACKUPS page."""

import json
import os
import sys

if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt5.QtWidgets import QApplication, QMessageBox

import config as cfg
from core import autocal, settings_backup as sb, settings_store
from core.autocal import AxisParams

app = QApplication.instance() or QApplication([])


def _z(steps):
    autocal.apply_params("z", AxisParams(steps, cfg.Z_ENC_CNT_PER_REV, cfg.Z_HANDWHEEL))


def test_versions_are_numbered_and_not_duplicated():
    assert sb.versions() == []
    v1 = sb.snapshot("first")
    assert v1.number == 1 and sb.snapshot("same again") is None
    assert sb.snapshot("forced", force=True).number == 2
    assert [v.number for v in sb.versions()] == [2, 1]
    assert "first" in sb.versions()[1].label


def test_calibration_and_settings_saves_make_versions_automatically():
    _z(650.0)
    settings_store.save_pref("THRD_AUTO_SPRING", 3)
    reasons = [v.reason for v in sb.versions()]
    assert reasons == ["setting THRD_AUTO_SPRING", "calibration saved"]
    assert sb.versions()[0].files["user_settings"]["prefs"]["THRD_AUTO_SPRING"] == 3


def test_old_versions_are_pruned(monkeypatch):
    monkeypatch.setattr(cfg, "SETTINGS_BACKUP_KEEP", 3)
    for i in range(5):
        sb.snapshot(f"n{i}", force=True)
    assert [v.number for v in sb.versions()] == [5, 4, 3]


def test_diff_lists_changed_added_and_removed_values_but_not_timestamps():
    old = {"autocal": {"saved": "t1", "version": 1, "axes": {"z": {"steps_per_mm": 650.0}}},
           "user_settings": {"prefs": {"LIMIT_SOUND": True}}}
    new = {"autocal": {"saved": "t2", "axes": {"z": {"steps_per_mm": 660.7}}, "pot": {"lo": 18}},
           "user_settings": {}}
    assert sb.diff(old, new) == [
        ("autocal.axes.z.steps_per_mm", 650.0, 660.7),
        ("autocal.pot.lo", None, 18),
        ("user_settings.prefs.LIMIT_SOUND", True, None),
    ]
    assert sb.diff(old, old) == []


def test_restore_brings_back_calibration_prefs_and_jog(monkeypatch):
    from core.state_manager import get_state
    default_steps = cfg.Z_STEPS_PER_MM_CAL
    _z(650.0)
    settings_store.save_pref("THRD_AUTO_SPRING", 1)
    settings_store.save_jog_ratio("x", 3.0)
    keep = sb.snapshot("good", force=True)
    _z(700.0)
    settings_store.save_pref("THRD_AUTO_SPRING", 4)
    settings_store.save_jog_ratio("x", 1.0)
    changes = sb.restore(keep)
    assert cfg.Z_STEPS_PER_MM_CAL == pytest.approx(650.0) and cfg.THRD_AUTO_SPRING == 1
    assert get_state().jog_ratio_x == 3.0
    assert {k for k, _o, _n in changes} >= {"autocal.axes.z.steps_per_mm", "user_settings.prefs.THRD_AUTO_SPRING"}
    assert sb.versions()[0].reason == f"before restore of v{keep.number}"
    # A version without any calibration goes back to config.py values.
    empty = sb.Version(99, "", "empty", "", {"autocal": {}, "user_settings": {}})
    sb.restore(empty)
    assert cfg.Z_STEPS_PER_MM_CAL == default_steps and not os.path.exists(autocal._path())


def test_unreadable_backups_are_skipped():
    sb.snapshot("ok")
    os.makedirs(sb.backup_dir(), exist_ok=True)
    with open(os.path.join(sb.backup_dir(), "v0009_20260101-000000.json"), "w") as fh:
        fh.write("{broken")
    with open(os.path.join(sb.backup_dir(), "v0010_20260101-000000.json"), "w") as fh:
        json.dump({"no": "files"}, fh)
    assert [v.number for v in sb.versions()] == [1]


def test_startup_takes_a_baseline_version(hw_state):
    from ui.app import MainWindow
    hw, _st = hw_state
    w = MainWindow(hw=hw)
    w.close()
    assert sb.versions()[0].reason == "start-up"


# ── calibration screen page 6 ─────────────────────────────────────────────────

@pytest.fixture
def cal(hw_state):
    from ui.screens.autocal_screen import AutoCalScreen
    hw, _st = hw_state
    s = AutoCalScreen(hw)
    s._timer.stop()
    s.enter()
    return s


def test_backups_page_lists_versions_and_differences(cal):
    _z(650.0)
    _z(700.0)
    cal._show_page(5)
    assert cal._bk_list.count() == 2 and cal.help_topic() == "cal_backup"
    cal._bk_list.setCurrentRow(1)                      # v1: 650
    rows = [(cal._bk_table.item(r, 0).text(), cal._bk_table.item(r, 1).text(), cal._bk_table.item(r, 2).text())
            for r in range(cal._bk_table.rowCount())]
    assert ("Z steps / mm", "650", "700") in rows
    assert cal._btn_bk_restore.isEnabled()
    cal._bk_list.setCurrentRow(0)
    assert "same as now" in cal._bk_info.text() and not cal._btn_bk_restore.isEnabled()


def test_backup_now_and_restore_from_the_screen(cal, monkeypatch):
    _z(650.0)
    _z(700.0)
    cal._show_page(5)
    cal._btn_bk_now.click()
    assert cal._bk_list.count() == 3 and "Saved as v3" in cal._hint.text()
    cal._bk_list.setCurrentRow(2)                      # v1
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.No)
    cal._btn_bk_restore.click()
    assert cfg.Z_STEPS_PER_MM_CAL == pytest.approx(700.0), "No = nothing restored"
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    cal._btn_bk_restore.click()
    assert cfg.Z_STEPS_PER_MM_CAL == pytest.approx(650.0)
    assert "v1 restored" in cal._hint.text()
    assert cal._bk_list.count() == 3, "v3 (BACKUP NOW) already holds the pre-restore state"


@pytest.mark.parametrize("key, name", [
    ("autocal.axes.x.enc_per_rev", "X handwheel counts / rev"),
    ("autocal.pot.hi", "Feed knob max"),
    ("autocal.backlash_mm.z", "Z backlash (mm)"),
    ("user_settings.prefs.THRD_C391", "C391 gauge offset (mm)"),
    ("user_settings.jog_ratio_z", "Z jog ratio"),
    ("user_settings.invert_x", "X wheel reversed"),
    ("user_settings.other", "other"),
])
def test_setting_names_are_readable(key, name):
    from ui.screens.autocal_screen import AutoCalScreen
    assert AutoCalScreen._setting_name(key) == name
