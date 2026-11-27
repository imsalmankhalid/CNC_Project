"""
MbW Lathe System – Raspberry Pi Port
Machine Configuration  (mirrors the Arduino "User Variables" section)

Edit this file to match your specific lathe's mechanical parameters.
All distances in mm, angles in degrees, speeds in mm/min or RPM.
"""

# ── Z ClearPath drive: raw values from "Z Motor..xml" (ClearPath-MSP export) ─
# Re-export from MSP and update these if the drive is re-configured.  The motor
# step count and all step-rate limits used below are DERIVED from them, so the
# software and the drive cannot drift apart.
Z_DRV_STEPS_PER_REV    = 800            # StepsPerRev (Step Input Resolution)
Z_DRV_ENC_CNTS_PER_REV = 12_800         # EncDens (drive's own encoder)
Z_DRV_VEL_LIM_CNTS     = 213_333.3449   # VelLim, cnts/s   (= 1000 rpm)
Z_DRV_ACC_LIM_CNTS     = 1_066_676.30   # AccLim, cnts/s^2
Z_DRV_TRK_ERR_LIM_CNTS = 800            # TrkErrLim: following error that trips the drive

# ── Z-Axis mechanics ────────────────────────────────────────────────────────
Z_MTR_PULLEY      = 28       # teeth on Z motor pulley
Z_SCR_PULLEY      = 28       # teeth on Z screw pulley
Z_SCR_PITCH       = 5.0      # Z lead-screw pitch (mm)
Z_HANDWHEEL       = 0.600 * 25.4   # Z carriage travel (mm) per handwheel rev = 0.600 in (target)
Z_ENC_CNT_PER_REV = 200      # measured 11-22 15:13: 199-200 counts per handwheel rev
Z_MTR_CNT_PER_REV = Z_DRV_STEPS_PER_REV   # Z motor steps / revolution = drive StepsPerRev (MSP)
Z_MAX_TRAVEL_MM   = 1000     # maximum travel range (mm)
# Measured motor steps per mm of REAL carriage travel (from test/calibration_tool.py).
# None = derive from the screw pitch / pulley ratio above.
Z_STEPS_PER_MM_CAL = 665.4   # tuned 11-22 15:56 (real 0.619 in vs DRO 0.5969 at 690); 11-27 accidental edit to 220.4 reverted

# ── X-Axis mechanics ────────────────────────────────────────────────────────
X_MTR_PULLEY      = 24
X_SCR_PULLEY      = 24
X_SCR_PITCH       = 2.0
X_HANDWHEEL       = 0.100 * 25.4   # X travel (mm) per handwheel rev = 0.100 in (target)
X_ENC_CNT_PER_REV = 125      # measured 11-22 15:13: 124-125 counts per handwheel rev
X_MTR_CNT_PER_REV = 800
# Measured motor steps per mm of REAL cross-slide travel (None = derive from above).
X_STEPS_PER_MM_CAL = 183.3   # measured 11-22 15:24 (dial vs logged steps, 182-184); X now ~99%

# ── Spindle limits ──────────────────────────────────────────────────────────
SPNDL_RPM_MAX     = 2060.0
SPNDL_RPM_MIN     = 240.0

# ── Feed-rate limits ────────────────────────────────────────────────────────
FEED_RATE_MIN_MM  = 12.7     # 0.5 IPM
FEED_RATE_MAX_MM  = 1270.0   # 50 IPM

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
JOG_MIN_BACKLOG_COUNTS = 25.0
# Anti-dither: after moving one way, a REVERSAL must reach this many encoder
# counts before the motor follows.  Stops the motor buzzing back and forth when
# the handwheel is only touched / the encoder flickers by +-1 count.
# (Z needs it most: ~50 motor steps per count.  0 disables.)
JOG_Z_REVERSAL_DEADBAND_COUNTS = 0.0
JOG_X_REVERSAL_DEADBAND_COUNTS = 0.0
# Jog step pacing (Z).  With the calibrated Z (~50 motor steps per encoder
# count) an unpaced jog fires each count as a 25 kHz burst from standstill, which
# makes the ClearPath buzz instead of move.  Steps are instead issued with a
# ramp: start slow, accelerate up to the max rate, and restart slow after a pause.
# Lower MAX/ACCEL if Z still buzzes; raise them for faster jogging.  0 = unpaced.
JOG_Z_MAX_RATE_SPS   = 3000     # max jog step rate (steps/s); 0 = unpaced
JOG_Z_START_RATE_SPS = 800      # step rate when starting from rest
JOG_Z_ACCEL_SPS2     = 20000    # acceleration (steps/s per second)
JOG_PACE_RESTART_S   = 0.03     # idle longer than this -> ramp restarts from slow
# Smooth Z jog (Pi 5 only, hardware-timed pulses).  Instead of firing each
# encoder count's ~50 steps as a burst (start/stop ~35x per second = vibration),
# the step RATE follows the handwheel smoothly with an acceleration limit.
JOG_Z_SMOOTH          = True
JOG_Z_SMOOTH_MAX_SPS  = 12000    # max Z jog step rate (steps/s)
JOG_Z_SMOOTH_ACCEL    = 60000    # acceleration limit (steps/s per second)
JOG_Z_SMOOTH_MIN_SPS  = 400      # slowest step rate used when creeping
JOG_Z_FOLLOW_S        = 0.03     # how quickly the motor catches up (lag, s)
JOG_Z_LOOKAHEAD_S     = 0.025    # pulses queued ahead of time (s)
JOG_Z_SEGMENT_S       = 0.010    # queued segment length (s); <10 ms makes lgpio pause ~20 ms between segments
JOG_Z_MAX_BACKLOG_STEPS = 600    # max steps owed; excess dropped (stops within ~50 ms)
# Where operator settings (the jog slider values) are saved between runs.
# Relative paths are relative to the project dir.
USER_SETTINGS_FILE = "user_settings.json"

# ── Half-nut feed smoothing ─────────────────────────────────────────────────
# The ClearPath cannot jump instantly to full speed (it buzzes / stalls), so
# the feed ramps from HALFNUT_START_FEED_MM up to the pot's feed rate.
# Lower the accel if the motor still buzzes or stalls; raise it for a snappier start.
HALFNUT_START_FEED_MM = 60.0     # mm/min the feed starts at
HALFNUT_ACCEL_MM_MIN_PER_S = 600.0   # mm/min gained per second
# Steps are sent one at a time (even spacing).  Only if the required rate
# exceeds this (steps/s) are they grouped into batches.
HALFNUT_MAX_STEP_RATE = 8000

# ── Threading parameters ────────────────────────────────────────────────────
THRD_C391         = 13.860   # C391 tool offset (mm)
THRD_ANG          = 27.5     # Modified thread infeed angle (deg)
THRD_AUTO_SPRING  = 2        # Number of automatic spring passes

# ── Motor timing constants ───────────────────────────────────────────────────
MTR_MIN_DELAY_US  = 600      # ClearPath minimum inter-step delay (µs)

# ── Derived Z constants (do not edit) ───────────────────────────────────────
Z_PITCH           = Z_SCR_PITCH * (Z_MTR_PULLEY / Z_SCR_PULLEY)
if Z_STEPS_PER_MM_CAL:   # effective mm of travel per motor rev, from the measurement
    Z_PITCH       = Z_MTR_CNT_PER_REV / Z_STEPS_PER_MM_CAL
Z_COUNT_ADJUST    = (Z_HANDWHEEL / Z_ENC_CNT_PER_REV) / (Z_PITCH / Z_MTR_CNT_PER_REV)
Z_COUNT_ADJ_INV   = 1.0 / Z_COUNT_ADJUST   # enc counts per motor count
Z_MAX_MTR_CNT     = int(Z_MAX_TRAVEL_MM / (Z_PITCH / Z_MTR_CNT_PER_REV))

# ── Derived X constants (do not edit) ───────────────────────────────────────
X_PITCH           = X_SCR_PITCH * (X_MTR_PULLEY / X_SCR_PULLEY)
if X_STEPS_PER_MM_CAL:
    X_PITCH       = X_MTR_CNT_PER_REV / X_STEPS_PER_MM_CAL
X_COUNT_ADJUST    = (X_HANDWHEEL / X_ENC_CNT_PER_REV) / (X_PITCH / X_MTR_CNT_PER_REV)
X_COUNT_ADJ_INV   = 1.0 / X_COUNT_ADJUST

# ── Handwheel velocity limits (mm/min) used for step-size banding ───────────
Z_VEL_LIMIT_A     = 20
Z_VEL_LIMIT_B     = 100
Z_VEL_LIMIT_C     = 800
Z_VEL_LIMIT_D     = 2000

Z_MAX_HW_VEL      = 5.0      # max physical HW rotation (rev/s)
Z_BUF_MULT        = 0.3      # buffer fraction  (~1/3 of enc counts/rev)
Z_MAX_ENC_BUF     = Z_BUF_MULT * Z_ENC_CNT_PER_REV
Z_MAX_VEL         = Z_MAX_HW_VEL * Z_HANDWHEEL * 60.0   # mm/min

# ── Z drive limits in STEP units (derived from the raw MSP values above) ────
_Z_CNTS_PER_STEP          = Z_DRV_ENC_CNTS_PER_REV / Z_DRV_STEPS_PER_REV   # 16
Z_DRIVE_MAX_SPS           = Z_DRV_VEL_LIM_CNTS / _Z_CNTS_PER_STEP          # ~13,333
Z_DRIVE_MAX_ACCEL_SPS2    = Z_DRV_ACC_LIM_CNTS / _Z_CNTS_PER_STEP          # ~66,667
Z_DRIVE_TRACK_LIMIT_STEPS = Z_DRV_TRK_ERR_LIM_CNTS / _Z_CNTS_PER_STEP      # 50
Z_DRIVE_MARGIN            = 0.90     # stay at 90 % of the drive's limits
# Never ask the drive for more than it can follow (it buzzes / stalls / trips):
JOG_Z_SMOOTH_MAX_SPS = min(JOG_Z_SMOOTH_MAX_SPS, Z_DRIVE_MAX_SPS * Z_DRIVE_MARGIN)
JOG_Z_SMOOTH_ACCEL   = min(JOG_Z_SMOOTH_ACCEL, Z_DRIVE_MAX_ACCEL_SPS2 * Z_DRIVE_MARGIN)
FEED_RATE_MAX_MM     = min(
    FEED_RATE_MAX_MM,
    Z_DRIVE_MAX_SPS * Z_DRIVE_MARGIN * 60.0 / (Z_MTR_CNT_PER_REV / Z_PITCH))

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

# ── Calibration trace (core/calib_log.py) ───────────────────────────────────
# One "CALIB seg ..." line per handwheel movement (encoder counts, motor steps,
# what the DRO shows) plus "CALIB zero ..." when ZERO X/Z is pressed.  Written
# to the normal log AND to its own file so debug noise can't bury it.
CALIB_TRACE      = True
CALIB_TRACE_FILE = "logs/calib_trace.log"
CALIB_IDLE_S     = 1.0     # no encoder change for this long = movement finished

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
