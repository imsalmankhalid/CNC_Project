"""
Main Application Window
=======================
QStackedWidget containing all screens.  Owns the motion controller,
spindle monitor, and half-nut controller lifecycle.
Selects real vs. mock hardware backend based on platform detection.
"""

from __future__ import annotations

import sys
import logging
import platform

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QMessageBox, QStackedWidget, QWidget,
)
from PyQt5.QtGui import QKeySequence
from PyQt5.QtWidgets import QShortcut

import config as cfg
from ui.theme import STYLESHEET
from ui.screens.main_screen import MainScreen
from ui.screens.mode_select_screen import ModeSelectScreen
from ui.screens.thread_screen import ThreadScreen
from ui.screens.profile_screen import ProfileScreen
from ui.screens.radius_screen import RadiusScreen
from ui.screens.autocal_screen import AutoCalScreen
from ui.screens.settings_screen import SettingsScreen

from core import autocal, settings_store
from core.state_manager import get_state
from core.motion_controller import MotionController
from core.spindle import SpindleMonitor
from core.halfnut import HalfNutController
from core.limit_guard import LimitGuard
from core.feed_calculator import FeedCalculator

from modes.standard_mode import StandardMode
from modes.threading_mode import ThreadingMode
from modes.profile_mode import ProfileMode
from modes.radius_mode import RadiusMode
from log_setup import KV

log = logging.getLogger("ui.app")


class HardwareUnavailable(RuntimeError):
    """The lathe hardware could not be started; the program must not run without it."""


def _create_hardware():
    """Start the real lathe hardware (Pi GPIO).  Never falls back to a mock: running the
    HMI without the machine would show a DRO that moves nothing.  Simulated hardware is
    only used by the simulator and the demo, which pass it in explicitly."""
    is_rpi = (
        platform.system() == "Linux"
        and platform.machine().startswith(("arm", "aarch"))
    )
    if not is_rpi:
        raise HardwareUnavailable(
            f"This computer ({platform.system()} {platform.machine()}) is not the lathe's "
            "Raspberry Pi, so there is no hardware to control.\n\n"
            "To try the program without the machine use the simulator:  python sim_run.py")
    # Auto-enable fullscreen on RPi unless already overridden
    if cfg.FULLSCREEN is False and "--windowed" not in sys.argv:
        cfg.FULLSCREEN = True
    # gpiozero/lgpio is the path validated on the machine (test/enc_drive_motor.py) and the
    # only one that works on the Pi 5's RP1; pigpio is for older Pis.  Both drive the real pins.
    errors = []
    for module, cls in (("hal.rpi5_interface", "Rpi5Interface"), ("hal.rpi_interface", "RpiInterface")):
        try:
            hw = getattr(__import__(module, fromlist=[cls]), cls)()
            hw.initialise()
            return hw
        except Exception as exc:
            log.warning(KV("session.hardware_failed", backend=cls, error=str(exc)))
            errors.append(f"{cls}: {exc}")
    raise HardwareUnavailable("The lathe hardware could not be started:\n\n" + "\n".join(errors) +
                              "\n\nCheck that gpiozero/lgpio are installed and the HAT is fitted "
                              "(see README § 4 and § 11).")


class MainWindow(QMainWindow):
    """Top-level window for the MbW Lathe HMI."""

    # Screen index constants
    IDX_MAIN    = 0
    IDX_MODESEL = 1
    IDX_THREAD  = 2
    IDX_PROFILE = 3
    IDX_RADIUS  = 4
    IDX_AUTOCAL = 5
    IDX_SETTINGS = 6

    def __init__(self, hw=None) -> None:
        super().__init__()
        self.setWindowTitle("MbW Lathe Control System")
        self.setStyleSheet(STYLESHEET)

        if cfg.FULLSCREEN:
            self.showFullScreen()
        else:
            self.resize(cfg.DISPLAY_WIDTH, cfg.DISPLAY_HEIGHT)

        # Hardware – accept injected interface (for testing/demo) or auto-detect
        self._hw = hw if hw is not None else _create_hardware()
        log.info(KV("session.hardware", backend=type(self._hw).__name__, limits=cfg.LIMITS_ENABLED,
                    limit_nc=cfg.LIMIT_NORMALLY_CLOSED, halfnut_invert=cfg.HALFNUT_INVERT, adc=cfg.ADC_BACKEND))

        # Calibration saved from the auto-calibration screen overrides config.py
        autocal.load_and_apply()
        # Settings-screen preferences override config.py too
        settings_store.apply_prefs()
        from core import settings_backup
        settings_backup.snapshot("start-up")

        # Core services
        self._state    = get_state()
        self._state.unit_mm = cfg.DEFAULT_UNIT_MM
        self._motion   = MotionController(self._hw)
        self._spindle  = SpindleMonitor(self._hw)
        self._halfnut  = HalfNutController(self._hw)
        self._feed_calc = FeedCalculator(self._hw)

        # Automatic modes step through this wrapper so they stop at a limit switch / E-STOP
        self._guarded_hw = LimitGuard(self._hw)

        # Modes
        self._std_mode     = StandardMode(self._hw)
        self._thread_mode  = ThreadingMode(self._guarded_hw)
        self._profile_mode = ProfileMode(self._guarded_hw)
        self._radius_mode  = RadiusMode(self._guarded_hw)

        # Screens
        self._stack = QStackedWidget()
        self.setCentralWidget(self._stack)

        self._main_screen    = MainScreen(self._std_mode)
        self._mode_sel_screen = ModeSelectScreen()
        self._thread_screen  = ThreadScreen(self._thread_mode)
        self._profile_screen = ProfileScreen(self._profile_mode)
        self._radius_screen  = RadiusScreen(self._radius_mode)
        self._autocal_screen = AutoCalScreen(self._hw)

        self._stack.addWidget(self._main_screen)     # 0
        self._stack.addWidget(self._mode_sel_screen) # 1
        self._stack.addWidget(self._thread_screen)   # 2
        self._stack.addWidget(self._profile_screen)  # 3
        self._stack.addWidget(self._radius_screen)   # 4
        self._stack.addWidget(self._autocal_screen)  # 5
        self._settings_screen = SettingsScreen(self._hw)
        self._stack.addWidget(self._settings_screen)  # 6

        # Wire navigation
        self._std_mode.register_mode_select_callback(self.show_mode_select)
        self._main_screen.show_mode_select = self.show_mode_select   # type: ignore[attr-defined]
        # Let the on-screen EXIT button close the window.
        self._main_screen.request_close = self.close   # type: ignore[attr-defined]
        self._mode_sel_screen.mode_selected.connect(self._on_mode_selected)
        self._thread_screen.exit_requested.connect(self._return_to_main)
        self._profile_screen.exit_requested.connect(self._return_to_main)
        self._radius_screen.exit_requested.connect(self._return_to_main)
        self._autocal_screen.exit_requested.connect(self.show_mode_select)
        self._settings_screen.exit_requested.connect(self.show_mode_select)

        # Keyboard shortcuts (handy on a desktop / with a keyboard attached):
        #   Ctrl+Q  → quit the application
        #   F11     → toggle fullscreen (useful when debugging on a monitor)
        QShortcut(QKeySequence("Ctrl+Q"), self, activated=self.close)
        QShortcut(QKeySequence("F11"), self, activated=self._toggle_fullscreen)

        # Start core services
        self._spindle.start()
        self._motion.start()
        self._feed_calc.start()
        self._std_mode.enter()

        # Half-nut poll timer (10 ms)
        self._hn_timer = QTimer(self)
        self._hn_timer.timeout.connect(self._halfnut.poll)
        self._hn_timer.start(10)

        # Standard mode tick timer (50 ms)
        self._std_timer = QTimer(self)
        self._std_timer.timeout.connect(self._std_mode.tick)
        self._std_timer.start(50)

        self._stack.setCurrentIndex(self.IDX_MAIN)

    # ── Navigation ────────────────────────────────────────────────────────────

    def show_mode_select(self) -> None:
        self._stack.setCurrentIndex(self.IDX_MODESEL)

    def _return_to_main(self) -> None:
        log.info(KV("mode.enter", mode="DRO"))
        self._std_mode.enter()
        self._stack.setCurrentIndex(self.IDX_MAIN)

    def _toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showNormal()
            self.resize(cfg.DISPLAY_WIDTH, cfg.DISPLAY_HEIGHT)
        else:
            self.showFullScreen()

    def _on_mode_selected(self, mode_id: int) -> None:
        if mode_id == -1 or mode_id == 0:
            self._return_to_main()
            return
        log.info(KV("mode.enter", mode={1: "Threading", 3: "Profile", 4: "Radius", 90: "Calibration",
                                         91: "Settings"}.get(mode_id, mode_id)))
        if mode_id == 1:
            self._thread_mode.enter()
            self._stack.setCurrentIndex(self.IDX_THREAD)
        elif mode_id == 3:
            self._profile_mode.enter()
            self._stack.setCurrentIndex(self.IDX_PROFILE)
        elif mode_id == 4:
            self._radius_mode.enter()
            self._stack.setCurrentIndex(self.IDX_RADIUS)
        elif mode_id == self._mode_sel_screen.AUTOCAL_ID:
            self._stack.setCurrentIndex(self.IDX_AUTOCAL)
        elif mode_id == self._mode_sel_screen.SETTINGS_ID:
            self._stack.setCurrentIndex(self.IDX_SETTINGS)

    # ── Shutdown ──────────────────────────────────────────────────────────────

    def closeEvent(self, event) -> None:
        log.info(KV("session.end"))
        self._autocal_screen.leave()
        self._hn_timer.stop()
        self._std_timer.stop()
        self._motion.stop()
        self._feed_calc.stop()
        self._main_screen.save_settings()
        try:
            self._hw.shutdown()
        except Exception:
            pass
        event.accept()


def run_app() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("MbW Lathe")
    splash = None
    if cfg.SPLASH_ENABLED:
        from ui.splash import Splash
        splash = Splash(app)

    try:
        hw = _create_hardware()
    except HardwareUnavailable as exc:
        if splash:
            splash.widget.close()
        log.error(KV("system.error", thread="main", error=str(exc).splitlines()[0]))
        QMessageBox.critical(None, "MbW Lathe - no hardware", str(exc))
        sys.exit(2)

    # Hide cursor on RPi touchscreen
    if cfg.FULLSCREEN:
        app.setOverrideCursor(Qt.BlankCursor)

    window = MainWindow(hw=hw)
    if splash:
        splash.finish(window)
    window.show()
    sys.exit(app.exec_())
