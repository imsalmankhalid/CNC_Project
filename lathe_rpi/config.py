"""
MbW Lathe System – Raspberry Pi Port
Machine Configuration  (mirrors the Arduino "User Variables" section)

Edit this file to match your specific lathe's mechanical parameters.
All distances in mm, angles in degrees, speeds in mm/min or RPM.
"""

import json as _json
import logging as _logging
from pathlib import Path as _Path

_log = _logging.getLogger(__name__)

# ── Z-Axis mechanics ────────────────────────────────────────────────────────
# Geometry per CNC_Lathe_Servo_Calibration.xlsx (ball screw 2504, 4 mm lead).
Z_MTR_PULLEY      = 24       # teeth on Z motor pulley
Z_SCR_PULLEY      = 60       # teeth on Z screw pulley
Z_SCR_PITCH       = 4.0      # Z lead-screw pitch (mm)
Z_HANDWHEEL       = 20.0     # Z linear motion (mm) per handwheel revolution
Z_ENC_CNT_PER_REV = 2000     # Z encoder counts / revolution  (4× if quadrature)
Z_MTR_CNT_PER_REV = 900      # Z motor counts / revolution  (set in ClearPath MSP)
Z_MAX_TRAVEL_MM   = 1000     # maximum travel range (mm)

# ── X-Axis mechanics ────────────────────────────────────────────────────────
# Geometry per CNC_Lathe_Servo_Calibration.xlsx (ball screw 1204, 4 mm lead).
X_MTR_PULLEY      = 24
X_SCR_PULLEY      = 24
X_SCR_PITCH       = 4.0
X_HANDWHEEL       = 2.0
X_ENC_CNT_PER_REV = 2000
X_MTR_CNT_PER_REV = 900

# ── Spindle limits ──────────────────────────────────────────────────────────
SPNDL_RPM_MAX     = 2060.0
SPNDL_RPM_MIN     = 240.0

# ── Feed-rate limits ────────────────────────────────────────────────────────
FEED_RATE_MIN_MM  = 12.7     # 0.5 IPM
FEED_RATE_MAX_MM  = 1270.0   # 50 IPM

# ── Threading parameters ────────────────────────────────────────────────────
THRD_C391         = 13.860   # C391 tool offset (mm)
THRD_ANG          = 27.5     # Modified thread infeed angle (deg)
THRD_AUTO_SPRING  = 2        # Number of automatic spring passes

# ── Motor timing constants ───────────────────────────────────────────────────
MTR_MIN_DELAY_US  = 600      # ClearPath minimum inter-step delay (µs)

# ── Measured-travel calibration ─────────────────────────────────────────────
# Correction factor scales steps/mm (new = old × commanded / measured), per the
# "Measured-travel calibration" block of CNC_Lathe_Servo_Calibration.xlsx.
# The geometry values above and these factors are overridden at import time by
# calibration.json, which the HMI calibration page writes via apply_calibration().
Z_CAL_FACTOR      = 1.0
X_CAL_FACTOR      = 1.0
CAL_FACTOR_MIN    = 0.90     # a larger error means wrong geometry, not scale drift
CAL_FACTOR_MAX    = 1.10

# Highest STEP rate the Pi 5 software-timed output sustains (50 µs pulse + 50 µs gap).
MAX_STEP_RATE_HZ  = 10_000

CALIBRATION_FILE  = _Path(__file__).with_name("calibration.json")

# calibration.json key -> config suffix (prefixed with Z_ / X_)
_CAL_FIELDS = {
    "mtr_teeth":  "MTR_PULLEY",
    "scr_teeth":  "SCR_PULLEY",
    "lead_mm":    "SCR_PITCH",
    "counts_rev": "MTR_CNT_PER_REV",
    "factor":     "CAL_FACTOR",
}
_INT_FIELDS = ("mtr_teeth", "scr_teeth", "counts_rev")


def recompute_derived() -> None:
    """Rebuild every constant derived from the axis geometry and cal factors."""
    global Z_PITCH, Z_COUNT_ADJUST, Z_COUNT_ADJ_INV, Z_MAX_MTR_CNT, Z_STEPS_PER_MM
    global X_PITCH, X_COUNT_ADJUST, X_COUNT_ADJ_INV, X_STEPS_PER_MM

    Z_PITCH         = Z_SCR_PITCH * (Z_MTR_PULLEY / Z_SCR_PULLEY) / Z_CAL_FACTOR
    Z_COUNT_ADJUST  = (Z_HANDWHEEL / Z_ENC_CNT_PER_REV) / (Z_PITCH / Z_MTR_CNT_PER_REV)
    Z_COUNT_ADJ_INV = 1.0 / Z_COUNT_ADJUST   # enc counts per motor count
    Z_MAX_MTR_CNT   = int(Z_MAX_TRAVEL_MM / (Z_PITCH / Z_MTR_CNT_PER_REV))
    Z_STEPS_PER_MM  = Z_MTR_CNT_PER_REV / Z_PITCH

    X_PITCH         = X_SCR_PITCH * (X_MTR_PULLEY / X_SCR_PULLEY) / X_CAL_FACTOR
    X_COUNT_ADJUST  = (X_HANDWHEEL / X_ENC_CNT_PER_REV) / (X_PITCH / X_MTR_CNT_PER_REV)
    X_COUNT_ADJ_INV = 1.0 / X_COUNT_ADJUST
    X_STEPS_PER_MM  = X_MTR_CNT_PER_REV / X_PITCH


def get_calibration() -> dict:
    """Currently active calibration values, {"Z": {...}, "X": {...}}."""
    g = globals()
    return {ax: {key: g[f"{ax}_{name}"] for key, name in _CAL_FIELDS.items()} for ax in "ZX"}


def apply_calibration(values: dict, persist: bool = True) -> None:
    """Make `values` live immediately and (optionally) write calibration.json.

    Callers must validate first (see core/calibration.py).  Raises OSError if
    the file cannot be written; the new values are still live in that case.
    """
    g = globals()
    for ax in "ZX":
        for key, name in _CAL_FIELDS.items():
            value = values[ax][key]
            g[f"{ax}_{name}"] = int(round(value)) if key in _INT_FIELDS else float(value)
    recompute_derived()
    _log.info("calib.apply z_steps_mm=%.6g x_steps_mm=%.6g z_factor=%.6g x_factor=%.6g persist=%s",
              Z_STEPS_PER_MM, X_STEPS_PER_MM, Z_CAL_FACTOR, X_CAL_FACTOR, persist)
    if persist:
        tmp = CALIBRATION_FILE.with_suffix(".tmp")
        tmp.write_text(_json.dumps(get_calibration(), indent=2))
        tmp.replace(CALIBRATION_FILE)   # atomic: a power cut never leaves half a file


def _load_calibration() -> None:
    try:
        data = _json.loads(CALIBRATION_FILE.read_text())
    except FileNotFoundError:
        return
    except (OSError, ValueError):
        _log.warning("Ignoring unreadable %s", CALIBRATION_FILE)
        return
    try:
        for ax in "ZX":
            for key in _CAL_FIELDS:
                value = data[ax][key]
                if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
                    raise ValueError(f"{ax}.{key}={value!r}")
            if not CAL_FACTOR_MIN <= data[ax]["factor"] <= CAL_FACTOR_MAX:
                raise ValueError(f"{ax}.factor out of range")
    except (KeyError, TypeError, ValueError) as exc:
        # A bad file must never silently rescale the machine.
        _log.warning("Ignoring invalid %s (%s)", CALIBRATION_FILE, exc)
        return
    apply_calibration(data, persist=False)


recompute_derived()
_load_calibration()

# ── Handwheel velocity limits (mm/min) used for step-size banding ───────────
Z_VEL_LIMIT_A     = 20
Z_VEL_LIMIT_B     = 100
Z_VEL_LIMIT_C     = 800
Z_VEL_LIMIT_D     = 2000

Z_MAX_HW_VEL      = 5.0      # max physical HW rotation (rev/s)
Z_BUF_MULT        = 0.3      # buffer fraction  (~1/3 of enc counts/rev)
Z_MAX_ENC_BUF     = Z_BUF_MULT * Z_ENC_CNT_PER_REV
Z_MAX_VEL         = Z_MAX_HW_VEL * Z_HANDWHEEL * 60.0   # mm/min

# ── GPIO pin assignments (BCM numbering) ────────────────────────────────────
# Encoders (must be on interrupt-capable pins)
GPIO_Z_ENC_A  = 5
GPIO_Z_ENC_B  = 6
GPIO_X_ENC_A  = 13
GPIO_X_ENC_B  = 19

# Spindle index pulse
GPIO_SPINDLE  = 12

# Z-axis servo
GPIO_Z_STEP   = 17
GPIO_Z_DIR    = 27
GPIO_Z_ENABLE = 22

# X-axis servo
# NOTE: STEP/DIR verified against test/enc_drive_motor.py (validated on real
# hardware): X STEP=24, DIR=23.  Keep these in sync with that test.
GPIO_X_STEP   = 24
GPIO_X_DIR    = 23
GPIO_X_ENABLE = 25

# Buttons (active LOW – input pull-up)
GPIO_BTN_1    = 26
GPIO_BTN_2    = 20
GPIO_BTN_3    = 21

# Half-nut lever switch (active HIGH when engaged)
GPIO_HALFNUT  = 4

# Limit switches (active LOW = triggered, NO switch wired to GND, pull-up).
#
# Hardware fitted: ONE limit switch per axis.
#   * Z-axis limit  →  GPIO 16   (GPIO_LIM_Z_PLUS)
#   * X-axis limit  →  GPIO 8    (GPIO_LIM_X_PLUS)
# The MINUS pins below are reserved for a future second switch per axis and can
# be left unwired (they read "not triggered" thanks to the internal pull-up).
# A single switch on GPIO 16 / GPIO 8 therefore raises the whole-axis limit.
GPIO_LIM_Z_PLUS  = 16   # Z-axis limit switch
GPIO_LIM_Z_MINUS = 7    # reserved (unwired)
GPIO_LIM_X_PLUS  = 8    # X-axis limit switch
GPIO_LIM_X_MINUS = 11   # reserved (unwired)

# Master enable for limit switches.  Set to False for bench testing when no
# limit switches are wired – otherwise a floating / NC / triggered limit pin
# will silently block motion (e.g. a stuck Z limit blocks all Z jog).
# When False, all limit reads return "not triggered".
LIMITS_ENABLED   = True

# Limit switch contact type:
#   True  = Normally-Closed (NC) – closed (to GND) at rest, OPENS when hit.
#           This is fail-safe: a broken wire reads as "limit hit".
#   False = Normally-Open (NO)  – open at rest, CLOSES (to GND) when hit.
# The fitted switches on this machine are NC.
LIMIT_NORMALLY_CLOSED = True

# Audible alert when a limit switch is hit (best-effort; needs a working audio
# output on the Pi).  The on-screen red flashing warning always shows.
LIMIT_SOUND      = True
# WAV file played on a limit hit (relative to the project dir, or absolute).
# Regenerate with: python assets/sounds/generate_alarm.py
LIMIT_SOUND_FILE = "assets/sounds/limit_alarm.wav"
# While a limit stays hit, replay the alarm this often (seconds); 0 = play once.
LIMIT_SOUND_REPEAT_S = 2.0

# ADC (MCP3208 via SPI  –  or ADS1015/ADS1115 via I2C)
# The validated hardware (test/enc_drive_motor.py) uses an ADS1015 on A0.
ADC_BACKEND     = "ads1015"   # "mcp3208" | "ads1015" | "ads1115" | "mock"
ADC_POT_CHANNEL = 0           # channel on the ADC chip
POT_REF_VOLTAGE = 3.3         # pot reference voltage (5.0 if wired to 5V rail)

# ── Debug / diagnostics ─────────────────────────────────────────────────────
# When True the Pi 5 HAL emits debug logs (encoder/pot/step/button activity)
# so hardware wiring can be verified against the display.  Can also be enabled
# at runtime with the environment variable  LATHE_DEBUG_HAL=1
DEBUG_HAL       = True

# ── Logging ─────────────────────────────────────────────────────────────────
# Diagnostic logs can be sent to the terminal (console) and/or a rotating log
# file for later analysis.  Configure both independently here.
LOG_TO_CONSOLE  = True                 # echo logs to the terminal / stderr
LOG_TO_FILE     = True                 # also write logs to LOG_FILE
LOG_FILE        = "logs/lathe.log"     # path (relative to project dir) or absolute
LOG_LEVEL       = "DEBUG"               # "DEBUG" | "INFO" | "WARNING" | "ERROR"
                                       # (forced to DEBUG when DEBUG_HAL/env is on)
LOG_MAX_BYTES   = 8_000_000            # rotate the log file after ~8 MB
LOG_BACKUP_COUNT = 3                   # keep this many rotated log files

# ── Display ────────────────────────────────────────────────────────────────
DISPLAY_WIDTH   = 800
DISPLAY_HEIGHT  = 480
FULLSCREEN      = True        # True = fills touchscreen on RPi; use 'python main.py --windowed' for desktop
# Live work view (animated part / tool) on the thread, profile and radius screens.
# False = the view is not created at all (module not even imported): zero CPU/RAM.
# True  = shown; tap it to pause (stops its timer, frees its image).  It also pauses
# itself if frames exceed ANIMATION_MAX_FRAME_MS while the machine moves (GIL shared
# with the motion threads).  Decide on the Pi with `python demo.py --bench`.
ANIMATION_ENABLED     = True
ANIMATION_FPS         = 10
ANIMATION_MAX_FRAME_MS = 8.0