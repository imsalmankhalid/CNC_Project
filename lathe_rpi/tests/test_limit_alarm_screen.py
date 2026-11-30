"""Whole-screen red limit alarm, roomy axis-card layout, and the limit guard that stops
automatic moves at a hit switch."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt5.QtCore import QPoint, QRect
from PyQt5.QtWidgets import QApplication

import config as cfg
from core.limit_guard import CHUNK_STEPS, LimitGuard
from core.state_manager import reset_state
from hal.mock_interface import MockInterface
from modes.standard_mode import StandardMode
from ui.screens.main_screen import MainScreen
from ui.theme import STYLESHEET

app = QApplication.instance() or QApplication([])


@pytest.fixture
def st():
    return reset_state()


@pytest.fixture
def hw():
    h = MockInterface()
    h.initialise()
    return h


@pytest.fixture
def screen(st, hw):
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


def pixel(screen, x, y):
    c = screen.grab().toImage().pixelColor(x, y)
    return c.red(), c.green(), c.blue()


def show_phase(screen, phase):
    screen._alarm_phase = 0 if phase == "on" else 4
    screen._refresh()
    app.processEvents()


# ── whole-screen red ──────────────────────────────────────────────────────────

def test_normal_screen_is_not_red(screen):
    screen._refresh()
    r, g, b = pixel(screen, 3, 3)
    assert not (r > g + 40 and r > b + 40)


def test_limit_hit_turns_the_whole_display_red(screen, st):
    st.limit_z_plus = True
    show_phase(screen, "on")
    card = rect_in(screen._x_val.parentWidget(), screen).topLeft() + QPoint(8, 8)
    for point in ((3, 3), (card.x(), card.y())):               # screen margin, inside a card
        r, g, b = pixel(screen, *point)
        assert r > 120 and g < 60 and b < 60, (point, (r, g, b))
    bar_r, bar_g, bar_b = pixel(screen, 3, 478 - 5)
    assert bar_r > bar_g and bar_r > bar_b                      # bottom bar is tinted too


def test_whole_screen_blinks_between_bright_and_dark_red(screen, st):
    st.limit_x_minus = True
    show_phase(screen, "on")
    bright = pixel(screen, 3, 3)
    show_phase(screen, "off")
    dark = pixel(screen, 3, 3)
    assert bright[0] > dark[0] + 60 and dark[0] > dark[1]


def test_screen_returns_to_normal_when_limit_clears(screen, st):
    st.limit_z_minus = True
    show_phase(screen, "on")
    assert screen.styleSheet() != ""
    st.limit_z_minus = False
    screen._refresh()
    app.processEvents()
    assert screen.styleSheet() == ""
    r, g, b = pixel(screen, 3, 3)
    assert not (r > g + 40 and r > b + 40)


def test_limit_hit_in_either_axis_turns_it_red(screen, st):
    for flag in ("limit_x_plus", "limit_z_minus"):
        setattr(st, flag, True)
        show_phase(screen, "on")
        assert pixel(screen, 3, 3)[0] > 120
        setattr(st, flag, False)
        screen._refresh()


def test_warning_text_is_readable_on_the_red_screen(screen, st):
    st.limit_z_plus = True
    show_phase(screen, "on")
    text = screen._alarm_banner.text()
    assert text.startswith("LIMIT HIT") and "MOTION BLOCKED" in text
    banner = screen._alarm_banner.grab().toImage()
    colours = {banner.pixelColor(x, y).name() for x in range(0, banner.width(), 7)
               for y in range(0, banner.height(), 5)}
    assert "#ffffff" in colours                                  # white inverse strip on the red


def test_values_still_visible_on_red(screen, st):
    st.limit_z_plus = True
    show_phase(screen, "on")
    banner = rect_in(screen._alarm_banner, screen)
    for lbl in (screen._x_val, screen._z_val):
        assert not banner.intersects(rect_in(lbl, screen)) and lbl.isVisible()


# ── layout: compact toggle with breathing room ────────────────────────────────

@pytest.mark.parametrize("axis", ["x", "z"])
def test_wheel_toggle_is_compact(screen, axis):
    t = screen._inv_btns[axis]
    assert t.height() <= 36 and t.width() <= 170


@pytest.mark.parametrize("axis", ["x", "z"])
def test_space_between_value_slider_and_toggle(screen, axis):
    value = rect_in(getattr(screen, f"_{axis}_val"), screen)
    slider = rect_in(screen._jog_ui[axis][0], screen)
    minus, plus = (rect_in(b, screen) for b in screen._jog_btns[axis])
    toggle = rect_in(screen._inv_btns[axis], screen)
    assert slider.top() - value.bottom() >= 8                    # value -> control row
    assert slider.left() - minus.right() >= 4 and plus.left() - slider.right() >= 4
    assert toggle.left() - plus.right() >= 8                     # slider group -> toggle


def test_cards_do_not_run_into_each_other(screen):
    x_val, z_val = rect_in(screen._x_val, screen), rect_in(screen._z_val, screen)
    assert z_val.top() - screen._jog_ui["x"][0].geometry().bottom() > 0
    assert not x_val.intersects(z_val)


# ── limit guard ───────────────────────────────────────────────────────────────

def test_guard_passes_normal_moves_through_in_chunks(hw, st):
    g = LimitGuard(hw, st)
    g.z_step(100)
    g.x_step(-60)
    assert hw.z_steps_issued == 100 and hw.x_steps_issued == -60
    assert max(abs(c) for c in hw.z_step_history) <= CHUNK_STEPS


@pytest.mark.parametrize("axis,sign,flag", [("z", 1, "limit_z_plus"), ("z", -1, "limit_z_minus"),
                                            ("x", 1, "limit_x_plus"), ("x", -1, "limit_x_minus")])
def test_guard_refuses_to_drive_into_a_hit_limit(hw, st, axis, sign, flag):
    setattr(st, flag, True)
    g = LimitGuard(hw, st)
    getattr(g, f"{axis}_step")(sign * 500)
    assert getattr(hw, f"{axis}_steps_issued") == 0 and g.dropped_steps == 500


def test_guard_allows_backing_away_from_the_limit(hw, st):
    st.limit_z_plus = True
    g = LimitGuard(hw, st)
    g.z_step(-80)
    assert hw.z_steps_issued == -80 and g.dropped_steps == 0


def test_guard_blocks_everything_on_estop(hw, st):
    st.estop = True
    g = LimitGuard(hw, st)
    g.z_step(100)
    g.x_step(-100)
    assert hw.z_steps_issued == 0 and hw.x_steps_issued == 0


def test_guard_stops_a_batch_midway_when_the_switch_trips(hw, st):
    class Tripping(MockInterface):
        def z_step(self, counts):
            super().z_step(counts)
            if self.z_steps_issued >= 2 * CHUNK_STEPS:
                st.limit_z_plus = True

    h = Tripping()
    h.initialise()
    g = LimitGuard(h, st)
    g.z_step(1000)
    assert 2 * CHUNK_STEPS <= h.z_steps_issued < 1000
    assert g.dropped_steps == 1000 - h.z_steps_issued


def test_guard_forwards_everything_else(hw, st):
    g = LimitGuard(hw, st)
    hw.set_pot_value(321)
    assert g.read_potentiometer() == 321
    assert g.supports_z_pulse_train == hw.supports_z_pulse_train


def test_app_gives_the_automatic_modes_the_guard(st, hw):
    from ui.app import MainWindow
    cfg.FULLSCREEN = False
    w = MainWindow(hw=hw)
    try:
        for mode in (w._thread_mode, w._profile_mode, w._radius_mode):
            assert isinstance(mode._hw, LimitGuard)
        assert not isinstance(w._motion._hw, LimitGuard)          # follower keeps its own checks
    finally:
        w.close()
