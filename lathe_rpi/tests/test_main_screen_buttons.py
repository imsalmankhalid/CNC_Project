"""DRO screen buttons, Z-stop display, halfnut direction, exit confirmation and the alarm sound."""

import os
import sys

if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt5.QtWidgets import QApplication, QMessageBox

import config as cfg
from modes.standard_mode import StandardMode
from ui.screens.main_screen import MainScreen

app = QApplication.instance() or QApplication([])


@pytest.fixture
def screen(hw_state):
    hw, state = hw_state
    s = MainScreen(StandardMode(hw))
    s._timer.stop()
    yield s, state


def test_memory_zero_and_unit_buttons(screen):
    s, st = screen
    st.mtr_pos_x, st.mtr_pos_z = 1234, -555
    s._btn_zero_x.click()
    s._btn_zero_z.click()
    assert st.mem_offset_x[0] == 1234 and st.mem_offset_z[0] == -555
    s._btn_mem_x.click()
    s._btn_mem_z.click()
    s._btn_mem_z.click()
    assert (st.active_mem_x, st.active_mem_z) == (1, 2)
    s._btn_mem_x.click()
    s._btn_mem_x.click()
    assert st.active_mem_x == 0, "M3 wraps back to M1"
    unit = st.unit_mm
    s._btn_unit.click()
    assert st.unit_mm is not unit


def test_z_stop_set_clear_and_display(screen):
    s, st = screen
    st.unit_mm = True
    st.mtr_pos_z = round(-12.5 * cfg.Z_STEPS_PER_MM)
    s._btn_set_stop.click()
    s._refresh()
    assert st.mem_stop_z[st.active_mem_z] == st.mtr_pos_z
    assert s._zstop_display.text() == "-12.500 mm"
    s._btn_clr_stop.click()
    s._refresh()
    assert s._zstop_display.text() == "Not Set"


def test_halfnut_direction_and_modes_callback(screen):
    s, st = screen
    s._on_halfnut_dir(-1)
    assert st.halfnut_dir == -1
    called = []
    s.show_mode_select = lambda: called.append(1)
    s._btn_modes.click()
    assert called == [1]


@pytest.mark.parametrize("answer, closed", [(QMessageBox.Yes, True), (QMessageBox.No, False)])
def test_exit_asks_before_closing(screen, monkeypatch, answer, closed):
    s, _st = screen
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: answer)
    done = []
    s.request_close = lambda: done.append(1)
    s._btn_exit.click()
    assert bool(done) is closed


def test_estop_toggles(screen):
    s, st = screen
    s._btn_estop.click()
    assert st.estop and "RESET" in s._btn_estop.text()
    s._btn_estop.click()
    assert not st.estop


@pytest.mark.parametrize("zp, zm, xp, xm, text", [
    (True, False, False, False, "Z+"), (False, True, False, False, "Z-"),
    (True, True, False, False, "Z\u00b1"), (False, False, True, True, "X\u00b1"),
    (True, False, False, True, "Z+ X-")])
def test_limit_message_names_the_switches(screen, zp, zm, xp, xm, text):
    s, st = screen
    st.limit_z_plus, st.limit_z_minus, st.limit_x_plus, st.limit_x_minus = zp, zm, xp, xm
    msg = s._limit_message(zp or zm, xp or xm)
    assert msg.startswith("LIMIT HIT") and text in msg and "MOTION BLOCKED" in msg


def test_alarm_sound_repeats_only_while_hit(screen, monkeypatch):
    s, _st = screen
    plays = []
    monkeypatch.setattr(s, "_play_alarm_sound", lambda: plays.append(1))
    monkeypatch.setattr(cfg, "LIMIT_SOUND", True)
    monkeypatch.setattr(cfg, "LIMIT_SOUND_REPEAT_S", 0.0)
    s._maybe_repeat_alarm_sound()
    assert plays == [], "repeat 0 = play once"
    monkeypatch.setattr(cfg, "LIMIT_SOUND_REPEAT_S", 0.01)
    s._last_alarm_sound = 0.0
    s._maybe_repeat_alarm_sound()
    assert plays == [1]
    monkeypatch.setattr(cfg, "LIMIT_SOUND", False)
    s._maybe_repeat_alarm_sound()
    assert plays == [1]


def test_alarm_sound_falls_back_quietly(screen, monkeypatch):
    s, _st = screen
    monkeypatch.setattr(cfg, "LIMIT_SOUND", True)
    monkeypatch.setattr("shutil.which", lambda _name: None)       # no aplay on this PC
    beeps = []
    monkeypatch.setattr(QApplication, "beep", lambda: beeps.append(1))
    s._play_alarm_sound()
    assert beeps == [1]
    monkeypatch.setattr(cfg, "LIMIT_SOUND", False)
    s._play_alarm_sound()
    assert beeps == [1], "sound off: no beep"


def test_alarm_wav_path_resolution(tmp_path, monkeypatch):
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"RIFF")
    monkeypatch.setattr(cfg, "LIMIT_SOUND_FILE", str(wav))
    assert MainScreen._resolve_alarm_wav(cfg) == str(wav)
    monkeypatch.setattr(cfg, "LIMIT_SOUND_FILE", str(tmp_path / "missing.wav"))
    assert MainScreen._resolve_alarm_wav(cfg) is None
    monkeypatch.setattr(cfg, "LIMIT_SOUND_FILE", "assets/sounds/995.wav")
    assert MainScreen._resolve_alarm_wav(cfg).endswith("995.wav")
