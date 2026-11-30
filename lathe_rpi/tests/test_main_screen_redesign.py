"""Main-screen redesign: inch default, big DRO values, jog slider with +/- buttons,
custom slider widget, and the blinking limit alarm that keeps the values readable."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt5.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PyQt5.QtGui import QMouseEvent
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

import config as cfg
from core.state_manager import MachineState, reset_state
from hal.mock_interface import MockInterface
from modes.standard_mode import StandardMode
from ui.jog_slider import JogSlider
from ui.screens.main_screen import MainScreen
from ui.theme import STYLESHEET

app = QApplication.instance() or QApplication([])


@pytest.fixture
def st():
    return reset_state()


@pytest.fixture
def screen(st):
    hw = MockInterface()
    hw.initialise()
    s = MainScreen(StandardMode(hw))
    s.setStyleSheet(STYLESHEET)
    s.resize(800, 480)
    s.show()
    app.processEvents()
    s._timer.stop()
    yield s
    s.close()


def rect_in(widget, ancestor) -> QRect:
    return QRect(widget.mapTo(ancestor, QPoint(0, 0)), widget.size())


# ── inch by default ───────────────────────────────────────────────────────────

def test_inch_is_the_default_unit(st):
    assert cfg.DEFAULT_UNIT_MM is False and MachineState().unit_mm is False
    assert st.unit_label() == "in"


def test_screen_starts_in_inches_with_four_decimals(screen, st):
    assert screen._x_unit_lbl.text() == "in" and screen._z_unit_lbl.text() == "in"
    assert screen._x_val.text() == "+0.0000"
    st.mtr_pos_x = round(25.4 * cfg.X_MTR_CNT_PER_REV / cfg.X_PITCH)       # 1 inch of travel
    screen._refresh()
    assert float(screen._x_val.text()) == pytest.approx(1.0, abs=0.001)
    assert len(screen._x_val.text().split(".")[1]) == 4


def test_unit_button_switches_to_mm(screen, st):
    screen._btn_unit.click()
    screen._refresh()
    assert st.unit_mm and screen._x_unit_lbl.text() == "mm" and screen._x_val.text() == "+0.000"


# ── jog slider +/- ────────────────────────────────────────────────────────────

def test_plus_minus_buttons_step_the_jog_ratio(screen, st):
    minus, plus = screen._jog_btns["z"]
    slider, scale = screen._jog_ui["z"]
    start = slider.value()
    plus.click()
    assert slider.value() == start + 1 and st.jog_ratio_z == pytest.approx(1.0 + 1 / scale)
    minus.click()
    minus.click()
    assert slider.value() == slider.minimum()                  # clamped at 1.0x
    assert st.jog_ratio_z == pytest.approx(cfg.JOG_RATIO_MIN)


def test_plus_stops_at_the_axis_maximum(screen, st):
    _, plus = screen._jog_btns["z"]
    slider, _ = screen._jog_ui["z"]
    for _i in range(100):
        plus.click()
    assert st.jog_ratio_z == pytest.approx(cfg.JOG_Z_RATIO_MAX)
    assert slider.value() == slider.maximum()


def test_x_and_z_jog_are_independent(screen, st):
    screen._jog_btns["x"][1].click()
    assert st.jog_ratio_x > cfg.JOG_X_RATIO_DEFAULT and st.jog_ratio_z == cfg.JOG_Z_RATIO_DEFAULT


def test_jog_buttons_are_touch_sized(screen):
    for axis in "xz":
        for b in screen._jog_btns[axis]:
            assert b.width() >= 40 and b.height() >= 34


# ── JogSlider widget ──────────────────────────────────────────────────────────

def make_slider(**kw):
    s = JogSlider(**kw)
    s.setRange(2, 30)
    s.resize(300, 40)
    s.show()
    app.processEvents()
    return s


def test_click_positions_map_to_values():
    s = make_slider(label_fmt=lambda v: f"x{v / 2:.1f}", tick_every=2)
    QTest.mouseClick(s, Qt.LeftButton, pos=QPoint(0, 20))
    assert s.value() == 2
    QTest.mouseClick(s, Qt.LeftButton, pos=QPoint(299, 20))
    assert s.value() == 30
    QTest.mouseClick(s, Qt.LeftButton, pos=QPoint(150, 20))
    assert 15 <= s.value() <= 17


def test_dragging_changes_value_continuously():
    s = make_slider()
    seen = []
    s.valueChanged.connect(seen.append)
    QTest.mousePress(s, Qt.LeftButton, pos=QPoint(40, 20))
    for x in (150, 260):
        s.mouseMoveEvent(QMouseEvent(QEvent.MouseMove, QPointF(x, 20), Qt.NoButton,
                                     Qt.LeftButton, Qt.NoModifier))
    assert s.isSliderDown()
    QTest.mouseRelease(s, Qt.LeftButton, pos=QPoint(260, 20))
    assert seen == sorted(seen) and seen[-1] > seen[0] and not s.isSliderDown()


def test_disabled_slider_ignores_clicks():
    s = make_slider()
    s.setValue(10)
    s.setEnabled(False)
    QTest.mouseClick(s, Qt.LeftButton, pos=QPoint(290, 20))
    assert s.value() == 10


def test_slider_paints_value_text_and_fill():
    s = make_slider(label_fmt=lambda v: f"x{v / 2:.1f}", tick_every=2)
    s.setValue(30)
    full = s.grab().toImage()
    s.setValue(2)
    low = s.grab().toImage()
    probe = QPoint(100, 17)                                     # on the track, left of the high handle
    assert full.pixelColor(probe) != low.pixelColor(probe)      # filled vs empty track
    s.setEnabled(False)
    assert not s.grab().isNull()


def test_slider_handle_stays_inside_the_widget():
    s = make_slider(label_fmt=lambda v: str(v))
    for v in (s.minimum(), s.maximum()):
        s.setValue(v)
        x = s._x_for(v)
        assert x - s._pill_w / 2 >= 0 and x + s._pill_w / 2 <= s.width()


# ── DRO size ──────────────────────────────────────────────────────────────────

def test_dro_text_is_larger_than_before(screen):
    for lbl in (screen._x_val, screen._z_val):
        assert lbl.font().pixelSize() >= 60 or "62px" in STYLESHEET
        assert lbl.height() >= 70


@pytest.mark.parametrize("mm,counts", [(True, 82.217), (False, 3.2369)])
def test_dro_label_is_wide_enough_for_typical_values(screen, st, mm, counts):
    st.unit_mm = mm
    screen._refresh()
    digits = len(f"{counts:+.{3 if mm else 4}f}")                   # sign + digits + point
    for lbl in (screen._x_val, screen._z_val):
        assert lbl.width() >= (digits + 1) * 0.6 * 62 + 10
    assert len(screen._x_val.text()) <= digits + 1


# ── limit alarm ───────────────────────────────────────────────────────────────

def flash(screen, ticks=8):
    names = []
    for _ in range(ticks):
        screen._refresh()
        names.append((screen._z_val.objectName(), screen._alarm_banner.objectName()))
    return names


def test_no_limit_shows_calm_strip(screen):
    screen._refresh()
    assert screen._alarm_banner.text() == "LIMITS OK"
    assert screen._alarm_banner.objectName() == "alarm_banner_ok"
    assert screen._z_val.objectName() == "dro_value" and screen._x_val.objectName() == "dro_value"


def test_limit_hit_blinks_the_dro_red_and_names_the_switch(screen, st):
    st.limit_z_plus = True
    seen = flash(screen)
    z_styles = {z for z, _ in seen}
    assert z_styles == {"dro_value_alarm_on", "dro_value_alarm"}        # alternates: it blinks
    assert {b for _, b in seen} == {"alarm_banner_on", "alarm_banner_off"}
    assert screen._alarm_banner.text().splitlines()[0] == "LIMIT HIT  Z+"
    assert screen._x_val.objectName() == "dro_value"                    # other axis untouched


def test_blink_period_is_about_four_ticks_each_way(screen, st):
    st.limit_z_minus = True
    on = [z == "dro_value_alarm_on" for z, _ in flash(screen, 16)]
    assert sum(on) == 8 and on[:8].count(True) in (3, 4, 5)


@pytest.mark.parametrize("flags,text", [
    (dict(limit_z_minus=True), "LIMIT HIT  Z-"),
    (dict(limit_x_plus=True), "LIMIT HIT  X+"),
    (dict(limit_x_minus=True), "LIMIT HIT  X-"),
    (dict(limit_z_plus=True, limit_z_minus=True), "LIMIT HIT  Z\u00b1"),
    (dict(limit_z_plus=True, limit_x_minus=True), "LIMIT HIT  Z+ X-"),
])
def test_message_names_axis_and_direction(screen, st, flags, text):
    for k, v in flags.items():
        setattr(st, k, v)
    screen._refresh()
    assert screen._alarm_banner.text().splitlines()[0] == text
    assert screen._alarm_banner.text().splitlines()[1] == "MOTION BLOCKED"


def test_x_limit_without_whole_axis_flag_still_alarms(screen, st):
    st.limit_x_minus = True            # limit_x stays False (whole-axis check is bench-disabled)
    flash(screen)
    assert screen._x_val.objectName().startswith("dro_value_alarm")


def test_alarm_clears_when_limit_releases(screen, st):
    st.limit_z_plus = True
    flash(screen)
    st.limit_z_plus = False
    screen._refresh()
    assert screen._z_val.objectName() == "dro_value"
    assert screen._alarm_banner.text() == "LIMITS OK"


def test_values_stay_visible_during_alarm(screen, st):
    st.limit_z_plus = st.limit_x_minus = True
    flash(screen)
    banner = rect_in(screen._alarm_banner, screen)
    for lbl in (screen._x_val, screen._z_val, screen._rpm_val, screen._feed_val):
        assert not banner.intersects(rect_in(lbl, screen)), lbl.objectName()
    assert screen.rect().contains(banner)
    assert screen._alarm_banner.isVisible()


def test_alarm_sound_plays_once_per_hit_not_every_tick(screen, st, monkeypatch):
    plays = []
    monkeypatch.setattr(screen, "_play_alarm_sound", lambda: plays.append(1))
    monkeypatch.setattr(cfg, "LIMIT_SOUND_REPEAT_S", 0)
    st.limit_z_plus = True
    for _ in range(30):
        screen._refresh()
    assert len(plays) == 1
    st.limit_z_plus = False
    screen._refresh()
    st.limit_z_plus = True
    screen._refresh()
    assert len(plays) == 2
