"""
MbW Lathe System – Raspberry Pi Port
Machine Configuration  (mirrors the Arduino "User Variables" section)

Edit this file to match your specific lathe's mechanical parameters.
All distances in mm, angles in degrees, speeds in mm/min or RPM.
"""

# ── Z-Axis mechanics ────────────────────────────────────────────────────────
Z_MTR_PULLEY      = 28       # teeth on Z motor pulley
Z_SCR_PULLEY      = 28       # teeth on Z screw pulley
Z_SCR_PITCH       = 5.0      # Z lead-screw pitch (mm)
Z_HANDWHEEL       = 0.600 * 25.4   # Z carriage travel (mm) per handwheel rev = 0.600 in
Z_ENC_CNT_PER_REV = 200      # Z encoder counts per handwheel rev (from DRO 0.9622 in at 125: ~200.5)
Z_MTR_CNT_PER_REV = 800      # Z motor counts / revolution  (set in ClearPath MSP)
Z_MAX_TRAVEL_MM   = 1000     # maximum travel range (mm)
# Measured motor steps per mm of REAL carriage travel (from test/calibration_tool.py).
# None = derive from the screw pitch / pulley ratio above.
Z_STEPS_PER_MM_CAL = 660.7   # TEMPORARY from hand measurements (dial: 0.233 in real per 0.962 in DRO); redo with test/calibration_tool.py

# ── X-Axis mechanics ────────────────────────────────────────────────────────
X_MTR_PULLEY      = 24
X_SCR_PULLEY      = 24
X_SCR_PITCH       = 2.0
X_HANDWHEEL       = 0.100 * 25.4   # X travel (mm) per handwheel rev = 0.100 in
X_ENC_CNT_PER_REV = 125      # X encoder counts per handwheel rev (measured: ~125 counts/turn)
X_MTR_CNT_PER_REV = 800
# Measured motor steps per mm of REAL cross-slide travel (None = derive from above).
X_STEPS_PER_MM_CAL = 190.1   # TEMPORARY from hand measurements (dial: 0.2095 in real per 0.0996 in DRO); redo with test/calibration_tool.py

# ── Spindle limits ──────────────────────────────────────────────────────────
SPNDL_RPM_MAX     = 2060.0
SPNDL_RPM_MIN     = 240.0

# ── Feed-rate limits ────────────────────────────────────────────────────────
FEED_RATE_MIN_MM  = 12.7     # 0.5 IPM
FEED_RATE_MAX_MM  = 1270.0   # 50 IPM
# Feed knob ADC reading (0-1023) at the MIN / MAX feed; set on Calibration -> MACHINE.
POT_ADC_MIN       = 18
POT_ADC_MAX       = 1007

# ── Handwheel jog speed (electronic gear ratio) ──────────────────────────────
# Motor travel per handwheel turn is multiplied by the axis ratio, so higher =
# faster/longer carriage motion for the same handwheel rotation.  The operator
# adjusts X and Z live with the two JOG sliders on the main screen.
# Z needs ~4x more motor steps per encoder count than X, so its safe maximum is
# much lower: raise JOG_Z_RATIO_MAX only if the Z motor stays smooth.
JOG_RATIO_MIN       = 1.0    # slider minimum (1.0 = original 1:1 following)
JOG_RATIO_STEP      = 0.5    # slider resolution
JOG_X_RATIO_MAX     = 15.0   # X slider maximum
JOG_X_RATIO_DEFAULT = 1.0    # X value at first start-up (1.0 = calibrated 0.100 in per handwheel rev)
JOG_Z_RATIO_MAX     = 4.0    # Z slider maximum
JOG_Z_RATIO_DEFAULT = 1.0    # Z value at first start-up (1.0 = calibrated 0.600 in per handwheel rev)
# Max motor steps allowed to queue behind the handwheel.  Lower = the motor
# stops sooner after you stop turning (but may lag a very fast spin).
JOG_MAX_BACKLOG_STEPS = 40
# ...but never less than this many ENCODER counts, so an axis that needs many
# motor steps per encoder count (Z: ~50) is not truncated below one full count.
JOG_MIN_BACKLOG_COUNTS = 3.0
# Anti-dither: after moving one way, a REVERSAL must reach this many encoder
# counts before the motor follows.  Stops the motor buzzing back and forth when
# the handwheel is only touched / the encoder flickers by +-1 count.
# (Z needs it most: ~50 motor steps per count.  0 disables.)
JOG_Z_REVERSAL_DEADBAND_COUNTS = 2.0
JOG_X_REVERSAL_DEADBAND_COUNTS = 0.0
# Smooth handwheel following (core/motion_controller.py).  Wheel counts are
# turned into an even step stream by a critically damped filter with time
# constant *_SMOOTH_S (bigger = smoother, more lag; the slide trails the wheel
# by ~2x this), limited to *_MAX_RATE_SPS and *_ACCEL_SPS2.  Z needs ~50 steps
# per count; unsmoothed, that is a burst-then-stop at the count rate that makes
# the servo vibrate.  SMOOTH_S = 0 (or MAX_RATE = 0) sends counts immediately.
JOG_Z_SMOOTH_S       = 0.025    # s
JOG_Z_MAX_RATE_SPS   = 8000     # max jog step rate (steps/s)
JOG_Z_ACCEL_SPS2     = 40000    # acceleration (steps/s per second)
JOG_X_SMOOTH_S       = 0.008
JOG_X_MAX_RATE_SPS   = 16000
JOG_X_ACCEL_SPS2     = 200000
# GIL hand-over interval while the motion thread runs (Python default 5 ms).
MOTION_SWITCH_INTERVAL_S = 0.0005
# Where operator settings (the jog slider values) are saved between runs.
# Relative paths are relative to the project dir.
USER_SETTINGS_FILE = "user_settings.json"

# ── Auto-calibration screen (ui/screens/autocal_screen.py, core/autocal.py) ───
# Values applied from the screen are saved here and re-applied at every start-up
# (they override the *_STEPS_PER_MM_CAL / *_ENC_CNT_PER_REV / *_HANDWHEEL above).
AUTOCAL_FILE          = "autocal.json"
# Numbered versions of autocal.json + user_settings.json (core/settings_backup.py),
# written on every calibration/settings save and at start-up; restore on the
# calibration screen, page 6 BACKUPS.
SETTINGS_BACKUP_DIR   = "backups"
SETTINGS_BACKUP_KEEP  = 50
AUTOCAL_TEST_MM       = 5.0      # default test-move length (mm)
AUTOCAL_TEST_MM_MAX   = 25.0     # longest test move offered on the slider (mm)
AUTOCAL_RATE_SPS      = 1500     # default test-move speed (steps/s)
AUTOCAL_RATE_MAX_SPS  = 4000     # fastest test-move speed offered (steps/s)
AUTOCAL_PRELOAD_STEPS = 400      # take-up creep before each measurement (removes backlash)
AUTOCAL_MAX_CHANGE_PCT = 50.0    # refuse to apply a correction larger than this (catches mm/in mix-ups)

# ── Half-nut feed smoothing ─────────────────────────────────────────────────
# The ClearPath cannot jump instantly to full speed (it buzzes / stalls), so
# the feed ramps from HALFNUT_START_FEED_MM up to the pot's feed rate.
# Lower the accel if the motor still buzzes or stalls; raise it for a snappier start.
HALFNUT_START_FEED_MM = 60.0     # mm/min the feed starts at
HALFNUT_ACCEL_MM_MIN_PER_S = 600.0   # mm/min gained per second
# Steps are sent one at a time (even spacing).  Only if the required rate
# exceeds this (steps/s) are they grouped into batches.
HALFNUT_MAX_STEP_RATE = 8000

# GO TO moves on the DRO screen (core/goto.py): Z to the Z-stop or back to the
# start of the last half-nut feed, with a speed ramp.
GOTO_RATE_MM_MIN  = 600.0     # top speed
GOTO_START_MM_MIN = 30.0      # speed at start and end of the ramp
GOTO_ACCEL_MM_S2  = 30.0

# ── Threading parameters ────────────────────────────────────────────────────
THRD_C391         = 13.860   # C391 tool offset (mm)
THRD_ANG          = 27.5     # Modified thread infeed angle (deg)
THRD_AUTO_SPRING  = 2        # Number of automatic spring passes

# ── Motor timing constants ───────────────────────────────────────────────────
MTR_MIN_DELAY_US  = 600      # ClearPath minimum inter-step delay (µs)

# ── Derived Z constants (do not edit) ───────────────────────────────────────
# (built by recompute_derived() below, which the auto-calibration screen also calls)

# ── Derived X constants (do not edit) ───────────────────────────────────────
# (built by recompute_derived() below)

# ── Handwheel velocity limits (mm/min) used for step-size banding ───────────
Z_VEL_LIMIT_A     = 20
Z_VEL_LIMIT_B     = 100
Z_VEL_LIMIT_C     = 800
Z_VEL_LIMIT_D     = 2000

Z_MAX_HW_VEL      = 5.0      # max physical HW rotation (rev/s)
Z_BUF_MULT        = 0.3      # buffer fraction  (~1/3 of enc counts/rev)


def recompute_derived() -> None:
    """Rebuild every constant derived from the *_STEPS_PER_MM_CAL, *_ENC_CNT_PER_REV
    and *_HANDWHEEL values.  Call it after changing any of them at run time."""
    global Z_PITCH, Z_COUNT_ADJUST, Z_COUNT_ADJ_INV, Z_MAX_MTR_CNT, Z_STEPS_PER_MM
    global X_PITCH, X_COUNT_ADJUST, X_COUNT_ADJ_INV, X_STEPS_PER_MM, Z_MAX_ENC_BUF, Z_MAX_VEL

    # Effective mm of travel per motor rev: from the measurement when set.
    Z_PITCH = (Z_MTR_CNT_PER_REV / Z_STEPS_PER_MM_CAL if Z_STEPS_PER_MM_CAL
               else Z_SCR_PITCH * (Z_MTR_PULLEY / Z_SCR_PULLEY))
    Z_COUNT_ADJUST = (Z_HANDWHEEL / Z_ENC_CNT_PER_REV) / (Z_PITCH / Z_MTR_CNT_PER_REV)
    Z_COUNT_ADJ_INV = 1.0 / Z_COUNT_ADJUST   # enc counts per motor count
    Z_MAX_MTR_CNT = int(Z_MAX_TRAVEL_MM / (Z_PITCH / Z_MTR_CNT_PER_REV))

    X_PITCH = (X_MTR_CNT_PER_REV / X_STEPS_PER_MM_CAL if X_STEPS_PER_MM_CAL
               else X_SCR_PITCH * (X_MTR_PULLEY / X_SCR_PULLEY))
    X_COUNT_ADJUST = (X_HANDWHEEL / X_ENC_CNT_PER_REV) / (X_PITCH / X_MTR_CNT_PER_REV)
    X_COUNT_ADJ_INV = 1.0 / X_COUNT_ADJUST

    Z_MAX_ENC_BUF = Z_BUF_MULT * Z_ENC_CNT_PER_REV
    Z_STEPS_PER_MM = Z_MTR_CNT_PER_REV / Z_PITCH     # derived; *_STEPS_PER_MM_CAL is the input
    X_STEPS_PER_MM = X_MTR_CNT_PER_REV / X_PITCH
    Z_MAX_VEL = Z_MAX_HW_VEL * Z_HANDWHEEL * 60.0   # mm/min


recompute_derived()

# Highest STEP rate the Pi 5 software-timed output sustains (50 µs pulse + 50 µs gap).
MAX_STEP_RATE_HZ  = 10_000

# ── Live work view (ui/work_view.py) on the thread / profile / radius screens ──
# False = the view is not created at all (module not even imported): zero CPU/RAM.
# True  = shown; tap it to pause (stops its timer, frees its image).  It also pauses
# itself if frames exceed ANIMATION_MAX_FRAME_MS while the machine moves (GIL shared
# with the motion threads).  Decide on the Pi with `python demo.py --bench`.
ANIMATION_ENABLED     = False
ANIMATION_FPS         = 10
ANIMATION_MAX_FRAME_MS = 8.0

# ── GPIO pin assignments (BCM numbering) ────────────────────────────────────
# Encoders (must be on interrupt-capable pins)
GPIO_X_ENC_A  = 5
GPIO_X_ENC_B  = 6
GPIO_Z_ENC_A  = 13
GPIO_Z_ENC_B  = 19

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

# Half-nut lever switch.
#   HALFNUT_ACTIVE_LOW = True  : switch wired GPIO4 -> GND (internal pull-up);
#                                engaged = contact closed = pin LOW.  An
#                                unwired / broken wire reads "released" (safe).
#   HALFNUT_ACTIVE_LOW = False : switch wired 3.3V -> GPIO4 (internal
#                                pull-down); engaged = pin HIGH.
GPIO_HALFNUT  = 4
HALFNUT_ACTIVE_LOW = True
# Flip the sense of the lever.  True = the switch is OPEN when the half-nut is
# engaged (closed to GND when released), i.e. engaged reads as the opposite of
# the levels above.  Note a broken wire then reads "engaged", so a feed can only
# start after the lever has first been seen released.
HALFNUT_INVERT = True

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
# Physical E-STOP sense contact: NC to GND with pull-up, so an open contact or a
# broken wire reads as E-STOP.  None = not wired (suggested: GPIO 18, header pin 12).
GPIO_ESTOP = None
# E-STOP (screen or switch) drops both ClearPath ENABLE lines; the drives then
# dynamic-brake.  On RESET they are re-enabled and given this long to come ready.
ESTOP_DISABLES_DRIVES = True
DRIVE_ENABLE_SETTLE_S = 0.5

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
LIMIT_SOUND_FILE = "assets/sounds/995.wav"
# While a limit stays hit, replay the alarm this often (seconds); 0 = play once.
LIMIT_SOUND_REPEAT_S = 2.0
# Short beeps when a pass ends, a job finishes and a GO TO / feed reaches its target
# (ui/sounds.py; WAVs are generated into assets/sounds/).  LATHE_MUTE=1 silences all.
SOUND_EVENTS = True

# ADC (MCP3208 via SPI  –  or ADS1015/ADS1115 via I2C)
# The validated hardware (test/enc_drive_motor.py) uses an ADS1015 on A0.
ADC_BACKEND     = "ads1015"   # "mcp3208" | "ads1015" | "ads1115" | "mock"
ADC_POT_CHANNEL = 0           # channel on the ADC chip
POT_REF_VOLTAGE = 3.3         # pot reference voltage (5.0 if wired to 5V rail)

# ── Step pulse timing (Pi 5 HAL) ─────────────────────────────────────────────
# Busy-wait step pulse high/low times in microseconds.  Shorter = higher max
# step rate (max ≈ 1e6 / (HIGH + LOW + overhead) steps/s).  Raise these if the
# ClearPath drive ever misses steps; the sleep()-based timing used previously
# cost ~110 µs per edge and capped jogging at ~1 kHz.
STEP_PULSE_US   = 20
STEP_GAP_US     = 20
DIR_SETTLE_US   = 50         # wait after a direction change before stepping

# ── Debug / diagnostics ─────────────────────────────────────────────────────
# When True the Pi 5 HAL emits debug logs (encoder/pot/step/button activity)
# so hardware wiring can be verified against the display.  Can also be enabled
# at runtime with the environment variable  LATHE_DEBUG_HAL=1
DEBUG_HAL       = True
# Per-step log lines (every STEP pulse / motor count).  Very slow at jog speeds,
# so leave False unless you are debugging individual steps.
DEBUG_STEP_LOG  = False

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
DEFAULT_UNIT_MM = False       # DRO unit at start-up: False = inch, True = mm
FULLSCREEN      = True        # True = fills touchscreen on RPi; use 'python main.py --windowed' for desktop
# Start-up splash (ui/splash.py) while the hardware and screens come up.
SPLASH_ENABLED  = True
SPLASH_MIN_S    = 1.5         # shown at least this long
