"""Regenerate the README screenshots (docs/images/*.png) with the mock HAL, offscreen.

    python docs/make_screenshots.py
"""

import os
import sys
import tempfile
import time

os.environ["QT_QPA_PLATFORM"] = "offscreen"
if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import config as cfg

TMP = tempfile.mkdtemp(prefix="mbw_shots_")
cfg.FULLSCREEN = False
os.environ["LATHE_MUTE"] = "1"     # silent, but the Settings shot shows the real defaults
cfg.USER_SETTINGS_FILE = os.path.join(TMP, "user_settings.json")
cfg.AUTOCAL_FILE = os.path.join(TMP, "autocal.json")

from PyQt5.QtWidgets import QApplication

from demo import setup_profile_job, setup_sphere_job, setup_thread_job
from hal.mock_interface import MockInterface
from ui.app import MainWindow

OUT = os.path.join(ROOT, "docs", "images")
os.makedirs(OUT, exist_ok=True)
app = QApplication.instance() or QApplication([])


def settle(n=6):
    for _ in range(n):
        app.processEvents()
        time.sleep(0.03)


def shot(name, widget=None):
    settle()
    (widget or w).grab().save(os.path.join(OUT, f"{name}.png"))
    print("saved", name)


if "--sim-only" in sys.argv:
    # Simulator console after a short job (own process: a closed MainWindow would disturb it).
    from sim.runner import SimRunner
    r = SimRunner(["cove"], live=True, fast=True, pace=0.02, out_dir=None)
    r.start()
    try:
        while not r.done:
            app.processEvents()
            r.step()
            time.sleep(0.002)
        shot("40_simulator_console", r.console)
    finally:
        r.close()
    os._exit(0)

hw = MockInterface()
hw.initialise()
w = MainWindow(hw=hw)
w.resize(cfg.DISPLAY_WIDTH, cfg.DISPLAY_HEIGHT)
w.show()
st, ms = w._state, w._main_screen


# ── Main DRO screen ───────────────────────────────────────────────────────────
ms._timer.stop()
st.mtr_pos_x, st.mtr_pos_z, st.spindle_rpm, st.feed_rate_ipm = 1234, -24321, 640, 4.5
ms._refresh()
shot("01_main_dro")
st.unit_mm = True
ms._jog_ui["x"][0].setValue(5)
ms._inv_btns["z"].click()
ms._refresh()
shot("02_main_mm_jog_reversed")
ms._inv_btns["z"].click()
ms._jog_ui["x"][0].setValue(0)
st.unit_mm = False
hw.trigger_limit("Z", "+", True)
settle()                                   # the motion thread polls the switch
ms._alarm_phase = 0
ms._refresh()
shot("03_main_limit_alarm")
hw.trigger_limit("Z", "+", False)
settle()
ms._refresh()
ms._on_estop()
ms._refresh()
shot("04_main_estop")
ms._on_estop()
st.mem_stop_z[0], st.cut_start_z = -9000, -24321
st.job_text, st.job_frac, st.job_eta_s = "FEED \u2192 Z-STOP", 0.42, 83
ms._refresh()
shot("04b_main_feed_progress")
st.job_text = ""
ms._refresh()
from ui.goto_dialog import GotoDialog
dlg = GotoDialog(ms._mover, w)
dlg.show()
shot("04c_goto_dialog", dlg)
dlg.close()
from ui.help import HelpDialog
hd = HelpDialog("main", ms)
hd.show()
shot("04d_help", hd)
hd.close()
from ui.splash import make_pixmap
make_pixmap(cfg.DISPLAY_WIDTH, cfg.DISPLAY_HEIGHT).save(os.path.join(OUT, "00_splash.png"))
ms._timer.start()

# ── Mode select + calibration ─────────────────────────────────────────────────
w.show_mode_select()
shot("05_mode_select")
w._mode_sel_screen.mode_selected.emit(w._mode_sel_screen.AUTOCAL_ID)
cal = w._autocal_screen
st.spindle_rpm = 0                         # calibration refuses to move with the spindle running
settle()
for i, name in enumerate(["motor", "handwheel", "backlash", "review", "machine"]):
    cal._show_page(i)
    shot(f"{6 + i:02d}_calibration_{name}")
from core import autocal as _ac, settings_backup as _sb, settings_store as _ss
_sb.snapshot("start-up")
_ss.save_pref("THRD_AUTO_SPRING", 3)
_ac.apply_params("z", _ac.AxisParams(650.0, cfg.Z_ENC_CNT_PER_REV, cfg.Z_HANDWHEEL))
cal._show_page(5)
cal._bk_list.setCurrentRow(2)
shot("11_calibration_backups")
_sb.restore(_sb.versions()[-1])

# Calibration guide: the screen in the states the operator sees (docs/CALIBRATION_GUIDE.md)
cal._set_axis("z")
cal._show_page(0)
cal._last_dir["z"] = 1                     # as if TAKE UP SLACK had run
cal._refresh_all()
shot("cal_1_motor_ready")
steps = cal._motor_move_steps()
cal._motor.update(ran=True, steps=steps)
exp = steps / cal._params().steps_per_mm
cal._motor_dial.configure(cal._d(0.5 * exp), cal._d(1.5 * exp), 0.0001, cal._dec, f" {cal._unit}",
                          value=cal._d(exp * 0.985))
cal._refresh_all()
shot("cal_2_motor_dial_entered")
cal._on_motor_add()
cal._motor.update(dir=-1, ran=False)
cal._trials["z"].add_motor(-1, -steps, exp * 0.986)
cal._refresh_all()
shot("cal_3_motor_two_trials")

cal._show_page(1)
cal._on_hw_start()
for _ in range(100):                       # one handwheel turn (200 counts), turned steadily
    hw.simulate_z_encoder(2)
    settle(1)
settle(20)
cal._on_hw_done()
settle(40)
cal._hw_dial.set_value(cal._hw_dial.value() * 0.985)
cal._refresh_all()
shot("cal_4_handwheel_captured")
cal._on_hw_add()

cal._show_page(2)
cal._bl.update(ran=True, steps=200)
cal._bl_dial.set_value(cal._d(0.02))
cal._refresh_all()
shot("cal_5_backlash_entered")
cal._on_bl_add()

cal._show_page(3)
shot("cal_6_review")
cal._btn_apply.click()
shot("cal_7_apply_confirm")
cal._trials["z"].clear()
cal._apply_armed_at = 0.0
cal._on_exit()
w._mode_sel_screen.mode_selected.emit(w._mode_sel_screen.SETTINGS_ID)
shot("05b_settings")
w.show_mode_select()

# ── Wizards (each mode drives its own screen) ─────────────────────────────────
def wizard(mode_id, screen, mode, steps, prefix):
    w._mode_sel_screen.mode_selected.emit(mode_id)
    for k, (label, prep) in enumerate(steps, 1):
        prep(mode)
        mode._notify()
        screen._refresh()
        shot(f"{prefix}_{k}_{label}")
    mode.exit()
    w._return_to_main()


st.mtr_pos_x, st.mtr_pos_z = 950, -300


def at(step, **setup):
    def prep(m):
        m.step = step
        for k, v in setup.items():
            setattr(m.setup, k, v)
    return prep


def thread_ready(m):
    st.mtr_pos_x, st.mtr_pos_z = 0, 0
    setup_thread_job(m, st, length_mm=12.0)
    st.spindle_rpm = 420


def thread_running(m):
    st.auto_motion = True
    m.step, m.setup.pass_num = 31, 3
    m._pass_begin()


def thread_done(m):
    st.auto_motion = False
    m.step, m.setup.pass_num = 40, len(m.setup.schedule)


wizard(1, w._thread_screen, w._thread_mode, [
    ("size", at(0, size_idx=8)), ("measured_od", at(6, od_meas_offset=-0.04)),
    ("touch_c391", at(8)), ("ready", thread_ready), ("running", thread_running), ("done", thread_done),
], "10_thread")


def profile_ready(m):
    st.mtr_pos_x, st.mtr_pos_z = 0, 0
    setup_profile_job(m, st)


def profile_running(m):
    st.auto_motion = True
    m.step, m.setup.pass_current = 30, 3
    m._pass_begin()


st.mtr_pos_x, st.mtr_pos_z = 950, -300
wizard(3, w._profile_screen, w._profile_mode, [
    ("touch_od", at(0)), ("points", at(7, num_points=5)), ("doc", profile_ready), ("running", profile_running),
], "20_profile")
st.auto_motion = False


def sphere_ready(m):
    st.mtr_pos_x, st.mtr_pos_z = 0, 0
    setup_sphere_job(m, st)


def sphere_running(m):
    st.auto_motion = True
    m.step, m.setup.pass_current = 30, 3
    m._pass_begin()


st.mtr_pos_x, st.mtr_pos_z = 950, -300
wizard(4, w._radius_screen, w._radius_mode, [
    ("arc_type", at(0, arc_type=1)), ("radius", at(13, arc_radius_mm=7.62)), ("centre", at(16)),
    ("doc", sphere_ready), ("running", sphere_running),
], "30_radius")
st.auto_motion = False
w.close()
if "--no-sim" not in sys.argv:
    import subprocess
    subprocess.run([sys.executable, os.path.abspath(__file__), "--sim-only"], check=False,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print("saved 40_simulator_console")
os._exit(0)
