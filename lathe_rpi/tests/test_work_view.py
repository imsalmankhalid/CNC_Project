"""Animation (live work view) tests: config gating, pause/resource release, real
offscreen rendering of the carved part and rotating thread, data panel, auto-pause."""

import os
import subprocess
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import QApplication

import config as cfg
from demo import setup_sphere_job, setup_thread_job
from modes.radius_mode import RadiusMode
from modes.threading_mode import ThreadingMode
from tests.test_threading_passes import Spindle
from tests.test_work_model import _run_sampled

app = QApplication.instance() or QApplication([])
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(autouse=True)
def fresh_view_state():
    from ui.work_view import WorkView
    WorkView.paused, WorkView.disabled_reason = False, ""
    yield
    WorkView.paused, WorkView.disabled_reason = False, ""


def _render(view, w=760, h=220):
    view.resize(w, h)
    return view.grab().toImage()


def _bright(img, pt) -> int:
    return QColor(img.pixel(int(pt.x()), int(pt.y()))).value()


def test_disabled_in_config_creates_and_imports_nothing():
    code = (
        "import os, sys; os.environ['QT_QPA_PLATFORM'] = 'offscreen'\n"
        "import config as cfg; cfg.ANIMATION_ENABLED = False\n"
        "from PyQt5.QtWidgets import QApplication, QWidget; app = QApplication([])\n"
        "from hal.mock_interface import MockInterface\n"
        "from modes.threading_mode import ThreadingMode\n"
        "from modes.profile_mode import ProfileMode\n"
        "from modes.radius_mode import RadiusMode\n"
        "from ui.screens.thread_screen import ThreadScreen\n"
        "from ui.screens.profile_screen import ProfileScreen\n"
        "from ui.screens.radius_screen import RadiusScreen\n"
        "hw = MockInterface(); hw.initialise()\n"
        "scr = [ThreadScreen(ThreadingMode(hw)), ProfileScreen(ProfileMode(hw)), RadiusScreen(RadiusMode(hw))]\n"
        "views = [s._view for s in scr]\n"
        "print('views', views, 'imported', 'ui.work_view' in sys.modules, 'model', 'ui.work_model' in sys.modules)\n"
        "sys.stdout.flush(); os._exit(0)\n"
    )
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=60)
    line = [l for l in out.stdout.splitlines() if l.startswith("views")]
    assert line == ["views [None, None, None] imported False model False"], out.stdout + out.stderr


def test_enabled_screens_get_a_view_and_pause_releases_resources(hw, monkeypatch):
    from ui.screens.radius_screen import RadiusScreen
    from ui.work_view import WorkView
    monkeypatch.setattr(cfg, "ANIMATION_ENABLED", True)
    screen = RadiusScreen(RadiusMode(hw))
    view = screen._view
    assert isinstance(view, WorkView)
    screen._mode.step = 20                        # the lower area shows the view from the DOC step on
    screen._refresh()
    screen.resize(800, 480)
    screen.show()
    app.processEvents()
    assert view._timer.isActive()
    view.mousePressEvent(None)                    # tap: pause
    assert WorkView.paused and not view._timer.isActive() and view._cache is None
    assert view.height() <= 30
    view.mousePressEvent(None)                    # tap: resume
    assert not WorkView.paused and view._timer.isActive()
    screen.hide()
    assert not view._timer.isActive(), "no timer while the screen is not shown"


def test_sphere_render_shows_carved_ball(hw_state, monkeypatch):
    from ui.work_view import WorkView
    hw, state = hw_state
    rm = RadiusMode(hw)
    rm.enter()
    setup_sphere_job(rm, state)
    state.feed_rate_mm = 1e9
    view = WorkView(rm)
    view.model = _run_sampled(rm, state, monkeypatch, rm._run_arc)
    img = _render(view)
    R = rm.setup.arc_radius_mm
    inside = view.to_px(R * 0.5, R * 0.5)         # inside the ball
    removed = view.to_px(R * 0.85, R * 0.85)      # stock corner cut away (r = 1.2 R)
    assert _bright(img, inside) > 60, "ball body must be drawn"
    assert _bright(img, removed) < 40, "material outside the ball must be gone"
    rows = dict((k, v) for k, v, _ in view.model.hud())
    assert rows["Ball"] == f"R {R:.3f}  (Ø {2 * R:.3f})" and rows["Pass"] == "8 / 8"
    assert view._frames >= 1


def test_thread_render_rotates_with_spindle(hw_state, monkeypatch):
    import ui.work_view as wv
    hw, state = hw_state
    monkeypatch.setattr(cfg, "MAX_STEP_RATE_HZ", 1e9)
    tm = ThreadingMode(hw)
    tm.enter()
    setup_thread_job(tm, state, length_mm=6.0)
    with Spindle(hw, state, rpm=1200):
        model = _run_sampled(tm, state, monkeypatch, lambda: [tm._run_thread_pass() for _ in tm.setup.schedule])
    view = wv.WorkView(tm)
    view.model = model
    state.spindle_rpm = 600.0
    monkeypatch.setattr(wv.time, "monotonic", lambda: 0.0)
    a = _render(view)
    monkeypatch.setattr(wv.time, "monotonic", lambda: 0.025)        # quarter turn at 600 rpm
    b = _render(view)
    za, zb = model.job.thread_z
    x0, x1 = int(view.to_px(za, 0).x()), int(view.to_px(zb, 0).x())
    y = int(view.to_px(0, model.job.stock_r - tm.setup.depth_nominal_mm / 2).y())
    changed = sum(a.pixel(x, y) != b.pixel(x, y) for x in range(x0, x1))
    assert changed > (x1 - x0) * 0.2, "helix must move as the spindle turns"
    rows = dict((k, v) for k, v, _ in model.hud())
    done, total = (float(t) for t in rows["Depth"].removesuffix(" mm").split(" / "))
    assert done == pytest.approx(total, abs=0.002) and total == pytest.approx(tm.setup.depth_nominal_mm, abs=0.002)


def test_auto_pause_on_slow_frames_during_motion(hw_state, monkeypatch, trace):
    import ui.work_view as wv
    hw, state = hw_state
    rm = RadiusMode(hw)
    rm.enter()
    setup_sphere_job(rm, state)
    view = wv.WorkView(rm)
    view.model.update(state)
    monkeypatch.setattr(wv, "_CPU_CLOCK", True)
    monkeypatch.setattr(cfg, "ANIMATION_MAX_FRAME_MS", -1.0)       # every frame "too slow"
    state.auto_motion = False
    _render(view)
    assert not wv.WorkView.paused, "slow frames while idle don't matter"
    state.auto_motion = True
    for _ in range(3):
        _render(view)
    assert wv.WorkView.paused and not view._timer.isActive()
    (rec,) = [r for r in trace("ui.anim") if "disabled" in r]
    assert rec["disabled"].startswith("frames")


def test_no_auto_pause_when_frame_clock_is_wall_time(hw_state, monkeypatch):
    import ui.work_view as wv
    hw, state = hw_state
    rm = RadiusMode(hw)
    rm.enter()
    setup_sphere_job(rm, state)
    view = wv.WorkView(rm)
    view.model.update(state)
    monkeypatch.setattr(wv, "_CPU_CLOCK", False)
    monkeypatch.setattr(cfg, "ANIMATION_MAX_FRAME_MS", -1.0)
    state.auto_motion = True
    for _ in range(5):
        _render(view)
    assert not wv.WorkView.paused
