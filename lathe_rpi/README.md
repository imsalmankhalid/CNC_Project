
# MbW Lathe – Raspberry Pi Edition

[![lathe tests](https://github.com/imsalmankhalid/CNC_Project/actions/workflows/lathe-tests.yml/badge.svg?branch=cnc_lathe_calibration_ui)](https://github.com/imsalmankhalid/CNC_Project/actions/workflows/lathe-tests.yml)

A Machine-by-Wire (MbW) lathe controller. The handwheels are not connected to the leadscrews: two encoders read the handwheels, and two ClearPath servos drive the carriage (Z) and the cross-slide (X).

A Raspberry Pi runs the control software. It has a 7-inch 800×480 touch screen and adds automatic cycles on top of the electronic handwheels:

- **Electronic half-nut feed** with a Z stop.
- **Thread cutting** (metric and UNC/UNF), synchronised to the spindle.
- **Profile / taper** turning through up to 10 points.
- **Radius / sphere** cutting (ball or cove).
- **Calibration** of the axes against a dial indicator.
- **Simulator** that runs every job on simulated motors and checks the result.

It is a port of the Arduino Mega program `Lathe_v0.5.25_alpha0.1` by Rob Wade (WadeODesign LLC). The algorithms were compared with it line by line (see [§ 9](#9-how-the-algorithms-work)).

![Main DRO screen](docs/images/01_main_dro.png)

---

## Contents

1. [System overview](#1-system-overview)
2. [Components (bill of materials)](#2-components-bill-of-materials)
3. [Wiring and the HAT PCB](#3-wiring-and-the-hat-pcb)
4. [Software requirements and installation](#4-software-requirements-and-installation)
5. [First start and commissioning](#5-first-start-and-commissioning)
6. [The user interface](#6-the-user-interface)
7. [How to operate the lathe](#7-how-to-operate-the-lathe)
8. [Configuration and saved files](#8-configuration-and-saved-files)
9. [How the algorithms work](#9-how-the-algorithms-work)
10. [Simulator, tests and log checks](#10-simulator-tests-and-log-checks)
11. [Troubleshooting](#11-troubleshooting)
12. [Project structure](#12-project-structure)
13. [Known limitations and open items](#13-known-limitations-and-open-items)

---

## 1. System overview

```mermaid
flowchart LR
    subgraph Operator
        HWZ[Z handwheel<br/>encoder]
        HWX[X handwheel<br/>encoder]
        POT[Feed pot]
        HN[Half-nut lever]
        TS[7&quot; touch screen]
        ES[E-STOP]
    end
    subgraph Pi[Raspberry Pi + HAT]
        HAL[HAL<br/>gpiozero/lgpio or pigpio]
        MC[Motion controller<br/>handwheel follower]
        MODES[Modes<br/>thread / profile / radius]
        GUARD[LimitGuard<br/>limits + E-stop]
        UI[PyQt5 HMI]
    end
    subgraph Machine
        SZ[ClearPath Z servo]
        SX[ClearPath X servo]
        SP[Spindle index<br/>AutoTech C3]
        LIM[Limit switches]
    end
    HWZ & HWX --> HAL
    POT -->|ADS1015 I2C| HAL
    HN & LIM & SP --> HAL
    HAL --> MC --> HAL
    MODES --> GUARD --> HAL
    HAL -->|STEP/DIR/EN via 74HC245| SZ & SX
    TS <--> UI <--> MODES
    ES -->|hard-wired ENABLE cut| SZ & SX
```

- **Handwheel mode:** each encoder count makes the servo take a scaled number of steps. The scaling comes from the calibration (default 0.600 in per Z turn and 0.100 in per X turn). An on-screen JOG ratio multiplies it.
- **Automatic modes** move the servos themselves, and the handwheels are locked out while they do. Every move goes through `LimitGuard` in 25-step chunks, so a limit switch or E-STOP stops it within a fraction of a millimetre.
- **Threading** follows the spindle index pulse, one pulse per revolution. Z is placed at `revolutions × pitch`, so every pass lands in the same groove.

---

## 2. Components (bill of materials)

| Group | Part | Notes |
|---|---|---|
| Computer | **Raspberry Pi 5** (recommended) or Pi 4 B 4 GB | The Pi 5 uses the gpiozero/lgpio HAL (`hal/rpi5_interface.py`). Pi 3/4 fall back to pigpio (`hal/rpi_interface.py`). |
| Display | Elecrow 7" IPS HDMI 800×480, capacitive touch | HDMI for video, USB for touch. |
| Storage | 32 GB A1 microSD (endurance type) | |
| Pi supply | Official USB-C supply (5.1 V 3 A for Pi 4, 5 V 5 A for Pi 5) | |
| Servos | 2 × Teknic ClearPath SDSK (e.g. CPM-SDSK-2321S-RQN) | Set **800 counts/rev** and step/direction input in Teknic MSP. |
| Servo cables | CPM-CABLE-CTRL-MU120 (signal), CPM-CABLE-PWR-MS120 (power) | One of each per motor. |
| Servo supply | 70 V DC, ≥ 7 A | Shared by both drives. It does not go through the HAT. |
| Handwheel encoders | 2 × CUI AMT103-V | Quadrature, 3.3 V. Count setting: Z 200 counts/turn, X 125 counts/turn in this build. |
| Spindle sensor | AutoTech C3 single-hole index | 5 V supply, 5 V TTL output. Needs a divider to 3.3 V. |
| Feed knob | Bourns 3547S-1AA-103A 10 kΩ linear + Apem dial | Read through the ADC. |
| ADC | Adafruit ADS1015 (ADS1115 also works) | I²C address 0x48, channel A0. |
| Level shifting | 2 × 74HC245 on the HAT (U3, U4) | 3.3 V → 5 V for STEP/DIR/ENABLE. |
| Limit switches | 1 per axis fitted (Z on GPIO 16, X on GPIO 8); 2 more reserved | Fitted switches are **NC** (fail-safe). |
| Half-nut lever switch | SPST microswitch (e.g. Omron D2HW) | Configurable polarity. |
| E-STOP | Latching mushroom switch | Must cut the servo ENABLE in hardware. |
| Panel buttons | 3 × momentary (optional) | The touch screen does the same jobs. |
| HAT power | 12 V 1–2 A wall adapter, 5.5×2.1 mm centre-positive | L7805 makes 5 V. An ideal-diode OR (Q1/Q2 IRF4905) shares 5 V with the Pi. |

The HAT BOM with all reference designators is in `hat/hat.csv` on the `main` branch. That branch also has the KiCad files, Gerbers and design reviews (`hat/HAT_COMPREHENSIVE_REVIEW.md`, `hat/POWER_CIRCUIT_REVIEW_UPDATED.md`).

---

## 3. Wiring and the HAT PCB

### 3.1 GPIO assignment (BCM numbering)

`config.py` is the reference; the software uses these pins.

| Signal | GPIO | Header pin | Dir | Level / pull | Notes |
|---|---|---|---|---|---|
| X encoder A / B | 5 / 6 | 29 / 31 | in | pull-up | |
| Z encoder A / B | 13 / 19 | 33 / 35 | in | pull-up | |
| Spindle index | 12 | 32 | in | 3.3 V pulse | C3 5 V output → 10 kΩ / 20 kΩ divider |
| Z STEP / DIR / ENABLE | 17 / 27 / 22 | 11 / 13 / 15 | out | via 74HC245 → 5 V | ENABLE high = enabled |
| X STEP / DIR / ENABLE | 24 / 23 / 25 | 18 / 16 / 22 | out | via 74HC245 → 5 V | Checked against `test/enc_drive_motor.py` |
| Half-nut lever | 4 | 7 | in | pull-up, `HALFNUT_ACTIVE_LOW`, `HALFNUT_INVERT` | See § 3.4 |
| Limit Z (+) | 16 | 36 | in | pull-up, NC switch to GND | Fitted |
| Limit Z (−) | 7 | 26 | in | pull-up | Reserved |
| Limit X (+) | 8 | 24 | in | pull-up, NC switch to GND | Fitted |
| Limit X (−) | 11 | 23 | in | pull-up | Reserved |
| Buttons 1 / 2 / 3 | 26 / 20 / 21 | 37 / 38 / 40 | in | pull-up, active low | Optional |
| E-STOP sense | `GPIO_ESTOP` (suggested 18) | 12 | in | pull-up, NC contact to GND | Optional, off when `None`; open contact = E-STOP |
| I²C SDA / SCL (ADS1015) | 2 / 3 | 3 / 5 | I²C | 3.3 V | `i2cdetect -y 1` should show 0x48 |

> ⚠️ **Encoder pins:** the HAT connector notes put the Z encoder on GPIO 5/6 and X on 13/19. `config.py` (used on the machine) has **X = 5/6, Z = 13/19**. If a handwheel drives the wrong axis, swap the two encoder plugs or swap the four `GPIO_*_ENC_*` numbers in `config.py`.

### 3.2 HAT connectors

| Connector | Pins | Goes to |
|---|---|---|
| J1 | 2×20 socket | Plugs onto the Pi header |
| J2 X motor / J3 Z motor | STEP, DIR, ENABLE, GND, +5 V, HLFB | ClearPath signal cable (8-pin Molex). Motor 70 V is wired separately. |
| J4 X encoder / J5 Z encoder | +3.3 V, GND, A, B | AMT103-V pins 1, 2, 5, 6 (index unused) |
| J6 feed pot | +5 V, wiper, GND | 10 kΩ pot. Set `POT_REF_VOLTAGE` to match the supply (3.3 or 5.0). |
| J7 limits | Z+, GND, Z−, GND, X+, GND, X−, GND | One switch per signal/GND pair |
| J8 buttons | BTN1, GND, BTN2, GND, BTN3, GND | Optional panel buttons |
| Half-nut | HALF-NUT, GND | Lever switch |
| Spindle | +5 V, GND, SIGNAL | AutoTech C3 |
| J9 | Barrel jack | 12 V DC centre-positive. **Not 19 V laptop supplies.** |

> ⛔ **Open HAT issue:** in the current KiCad files, J2 and J3 are **3-pin** blocks, but the ClearPath needs 6 signals (`HAT_WIRING_VERIFICATION_REPORT.md`, `main` branch). Fix the footprint before ordering boards, or add a 6-way terminal block wired to the pads. Some DRC track-width and silkscreen fixes also need to be applied; scripts are in `hat/`.

### 3.3 Power

```mermaid
flowchart LR
    AC[Mains] --> PSU70[70 V DC 7 A] --> ZS[ClearPath Z] & XS[ClearPath X]
    AC --> PSU12[12 V DC wall adapter] --> J9[J9] --> U6[L7805 → 5 V] --> OR{{Q1/Q2 ideal-diode OR}}
    AC --> PIPSU[Pi USB-C supply] --> PI[Raspberry Pi] -->|5 V header| OR
    OR --> R5[HAT 5 V: 74HC245, ADS1015, C3 sensor, pot]
    PI -->|3.3 V| R3[Encoders]
```

### 3.4 Switches and safety wiring

- **E-STOP:** there are three layers, and the first is the one that matters most:
  1. **Hard-wired cut (required).** Use a latching mushroom switch with two NC contacts. Contact 1 is wired **in series with both ClearPath ENABLE lines**, between the HAT and the drives, or it drops a contactor on the 70 V supply. Pressing it disables the drives even if the Pi has crashed.
  2. **Sense input (optional).** Contact 2 goes from `GPIO_ESTOP` to GND. When it opens, the software latches E-STOP, so the screen, the modes and the half-nut all stop. A broken wire also counts as E-STOP.
  3. **Software drive cut.** An E-STOP from the screen or the switch makes the motion loop drop **both ENABLE outputs** within one 0.5 ms cycle, and it aborts any half-nut pulse train (`ESTOP_DISABLES_DRIVES`). The drives then dynamic-brake.
  - **RESET:** release the switch, then tap RESET on the screen. A reset is refused while the switch is still open. The drives are re-enabled and the handwheels stay locked for `DRIVE_ENABLE_SETTLE_S` (0.5 s) while the drives come ready.
  - If the slide was moving when E-STOP hit, it may coast a little while braking, so re-touch or re-zero before precise work.
- **Limit switches:** NC switches to GND are fail-safe, because a broken wire reads as "limit hit". With `LIMIT_NORMALLY_CLOSED = True`, an open contact counts as hit. Set `LIMITS_ENABLED = False` only for bench tests without switches.
- **Half-nut:** wired GPIO 4 → GND with the internal pull-up (`HALFNUT_ACTIVE_LOW = True`).
  - `HALFNUT_INVERT = True` means the switch is open when engaged.
  - In that case a feed can only start after the lever has been seen released once.
- **Spindle index:** 5 V output → divider → GPIO 12. The 10 kΩ / 20 kΩ divider gives 3.33 V.

### 3.5 ClearPath (Teknic MSP) settings

| Setting | Value |
|---|---|
| Mode | Step and direction |
| Input resolution | **800 counts / revolution** (`Z_MTR_CNT_PER_REV`, `X_MTR_CNT_PER_REV`) |
| Enable | Active high (the HAT drives ENABLE high to run); 0.5 s settle after enable |
| Max step rate used by the software | 10 kHz (`MAX_STEP_RATE_HZ`) |

The real slide travel per step (steps/mm) comes from the **Calibration** screen and is stored in `autocal.json`. Until then the values in `config.py` are used: Z 660.7 steps/mm and X 190.1 steps/mm, from hand measurements.

---

## 4. Software requirements and installation

| Item | Version |
|---|---|
| OS | Raspberry Pi OS Bookworm (64-bit, desktop) |
| Python | 3.11 or newer (the desktop tests run on 3.14) |
| GUI | PyQt5, the system package `python3-pyqt5` |
| GPIO (Pi 5) | `gpiozero` + `lgpio` (system packages) |
| GPIO (Pi 3/4) | `pigpio` + the `pigpiod` daemon |
| ADC | `adafruit-circuitpython-ads1x15` |
| Other | `numpy`; for tests `pytest`, `pytest-qt`, `pytest-mock` |

### 4.1 Install on the Pi

```bash
sudo apt update
sudo apt install -y python3-pyqt5 python3-gpiozero python3-lgpio python3-venv i2c-tools
sudo raspi-config            # Interface Options → I2C → Enable, then reboot
i2cdetect -y 1               # expect 48 (ADS1015)

cd ~/CNC_Project/lathe_rpi
python3 -m venv --system-site-packages env     # keep the apt PyQt5 / gpiozero
source env/bin/activate
pip install adafruit-circuitpython-ads1x15 numpy pytest pytest-qt pytest-mock
# Pi 3/4 only: sudo apt install pigpio && sudo systemctl enable --now pigpiod
```

### 4.2 Start

| How | Command |
|---|---|
| Terminal | `./run_lathe.sh` (activates `env`, runs `main.py` full-screen) |
| With detailed trace log | `./run_lathe.sh --debug` (sets `LATHE_DEBUG_HAL=1`) |
| Windowed (desktop) | `python main.py --windowed` |
| Desktop icon | `./install_desktop.sh` once, then double-click **MbW Lathe** |
| Keyboard | `Ctrl+Q` quits, `F11` toggles full screen |

**Auto-start on boot** (optional): add `@/home/cnc/CNC_Project/lathe_rpi/run_lathe.sh` to `~/.config/lxsession/LXDE-pi/autostart` (X11), or use a systemd user service that starts after the graphical session.

### 4.3 Run on a PC without hardware

The lathe program (`main.py` / `run_lathe.sh`) **always drives the real machine**. On a PC, or on a Pi where the GPIO or HAT can't be started, it shows why and exits. It never falls back to fake hardware. To use the program without the lathe, run the simulator, which uses simulated motors and spindle:

```bash
pip install PyQt5 numpy pytest pytest-qt pytest-mock
python sim_run.py                # full UI + simulated machine (see § 10)
python demo.py                   # self-running demo on simulated hardware
```

---

## 5. First start and commissioning

Work through this list with the **70 V supply off** until step 4.

1. **Signals.** Run `python test/gpio_read.py` (or `test/gpio_test.py`).
   - Turn each handwheel and work each switch: half-nut, limits, buttons.
   - The readings must change. Fix the polarity in `config.py` if needed.
2. **Pot.** On the DRO screen the IPM value must sweep from 0.5 to 50 as the knob turns.
3. **Spindle.** Turn the spindle by hand or at low speed; RPM must show and be steady.
4. **Motors.** Turn on 70 V, then run `python test/enc_drive_motor.py`. Each handwheel must drive its own motor in the expected direction.
5. **Main program.** Start it with `./run_lathe.sh`.
   - If a handwheel works backwards, tap **WHEEL NORMAL** for that axis on the DRO screen. It changes to **WHEEL REVERSED** and is remembered.
6. **Limits.** Touch each limit switch. The whole screen must flash red, and motion towards the switch must be blocked (see § 6.1).
7. **Calibration.** Do MODES → **Calibration** for both axes (§ 7.6). After APPLY, the DRO must match the dial.
8. **Settings.** In MODES → **Settings & Info**, check the start-up units and the C391 gauge offset. The machine panel shows the steps/mm actually in use.
9. **Dry runs.** Before cutting metal, run each automatic mode in air with the tool well clear.

---

## 6. The user interface

The screen is built for 800×480 and gloved fingers. Text is white, values are cyan, warnings are amber, and alarms are red. Screenshots below come from `python docs/make_screenshots.py`.

**Start-up:** the **RLC LATHE-O-MATIC** splash (a product of RLC Consulting) shows while the hardware starts. Turn it off with `SPLASH_ENABLED = False`; `SPLASH_MIN_S` sets how long it stays at least.

![Splash](docs/images/00_splash.png)

**Help:** every screen has a round **?** button. It opens the matching section of this README or of [CALIBRATION_GUIDE.md](CALIBRATION_GUIDE.md), with its screenshots on the right (◀ ▶ to page through them).
- The text is read from the manuals when you tap **?**, so the help always matches them.
- On the calibration screen, the help follows the page you are on.
- The topics are listed in `ui/help.py`. Keep the section headings named there when you edit the manuals; `tests/test_help.py` checks that they still exist.

![Help](docs/images/04d_help.png)

### 6.1 Main DRO screen

![Main DRO](docs/images/01_main_dro.png)

| Area | What it shows / does |
|---|---|
| **X / Z cards** | Large position read-out in the current unit (inch by default). The `M1` badge is the active memory zero. |
| **JOG slider** | Handwheel ratio ×1 … ×15 (X) and ×1 … ×4 (Z). **−** and **+** step it by 0.5. |
| **WHEEL NORMAL / REVERSED** | Reverses the handwheel direction for that axis. It turns amber when reversed and is remembered. |
| **RPM / IPM** | Spindle speed from the index pulse; feed from the knob. |
| **Alarm strip** | "LIMITS OK", or "LIMIT HIT Z+ — MOTION BLOCKED". |
| **Z-STOP** | Target where the half-nut feed stops ("Not Set" until **SET STOP**). |
| **LIMITS** | One indicator per switch. Green = OK; flashing = hit. |
| **HALF-NUT** | Lever state and feed direction (Z+ / Z−). |
| **Bottom bar** | Listed in the table below. |

| Bottom-bar button | Action |
|---|---|
| X M1 ▶ / Z M1 ▶ | Cycle that axis's memory zero (M1 → M2 → M3). |
| ZERO X / ZERO Z | Zero the active memory of that axis. |
| mm / in | Change the display unit. |
| SET STOP / CLR STOP | Set or clear the Z stop. |
| GO TO ▶ | Automatic Z move to the **Z-stop** or back to the **start of the last cut**. While the move runs the button reads **STOP MOVE**. |
| MODES ▶ | Open the mode menu. |
| EXIT | Close the program. |
| E-STOP | Stops all motion and switches both servo drives off (ENABLE low). Tap again to reset. The screen also follows the physical E-STOP switch. |

Inch or mm with a reversed wheel and a raised jog ratio:

![mm, jog x3.5, wheel reversed](docs/images/02_main_mm_jog_reversed.png)

**Limit hit:** the whole screen flashes red and the values stay readable. Motion *towards* the switch is blocked, while moving away is allowed. A sound repeats every 2 s (set it in Settings).

![Limit alarm](docs/images/03_main_limit_alarm.png)

**E-STOP:**

![E-STOP](docs/images/04_main_estop.png)

**Feed or GO TO running:** the banner shows what is moving, the percentage done, the time left and a bar.

![Feed progress](docs/images/04b_main_feed_progress.png)

**GO TO** (see § 7.1, step 4):

![GO TO](docs/images/04c_goto_dialog.png)

### 6.2 Mode menu

![Mode select](docs/images/05_mode_select.png)

Six tiles, each with a one-line description: DRO, Thread Cutting, Profile/Taper, Radius/Sphere, Calibration and Settings & Info. **Back to DRO** returns without changing anything.

### 6.3 Settings & Machine Info

![Settings](docs/images/05b_settings.png)

| Setting | Effect | Saved in |
|---|---|---|
| Start-up units | Inch or mm at the next start | `user_settings.json` |
| Limit alarm sound | On / off (default **on**; the red screen always shows) | same |
| Pass / job beeps | Short beeps when a pass ends, a job is done, or a GO TO / feed reaches its target (default on) | same |
| Thread spring passes | 0–4 full-depth clean-up passes for the next thread job | same |
| C391 gauge offset | Distance from the C391 gauge to the threading tip line (mm) | same |

The right panel shows the **values in use right now**:

- steps/mm and whether they come from `autocal.json` or `config.py`
- handwheel travel and encoder counts
- step-rate limit
- spindle and feed ranges
- the hardware back-end
- the log file

### 6.4 Wizard screens (thread, profile, radius)

All three modes use the same layout:

![Thread ready](docs/images/10_thread_4_ready.png)

| Area | Content |
|---|---|
| Title + live DRO | Mode name; current X and Z |
| Step track | Phases: done (green), current (cyan), coming (white) |
| Prompt | What to do now |
| Hero card | The value being chosen (with − / +; hold to repeat faster), the live DRO on touch-off steps, or progress and time left while running |
| Summary | Everything entered so far plus the computed plan (passes, depth, estimate) |
| Buttons | **EXIT** (left; becomes **■ STOP** while cutting) and the step action (ACCEPT / RUN PASS / START CUT) |

A refused entry shows its reason in red under the value, for example "Retract must be outside the stock" or "Points must keep going the same way along Z (no undercuts)".

### 6.5 Calibration screen

| | |
|---|---|
| ![Motor](docs/images/06_calibration_motor.png) | ![Handwheel](docs/images/07_calibration_handwheel.png) |
| ![Backlash](docs/images/08_calibration_backlash.png) | ![Review](docs/images/09_calibration_review.png) |

- At the top you choose the axis (X/Z) and the units for entries.
- There are four pages: MOTOR, HANDWHEEL, BACKLASH and REVIEW.
- Every number can be set with a slider, `−− − + ++` (hold to repeat), or by tapping it to type on a keypad.
- Moves are refused while E-STOP, a limit, the half-nut lever or the spindle is active.
- **STOP** aborts at once.

**BACKUPS page:** every save, and every start-up, keeps a numbered copy of the calibration and settings. Pick a version to see what differs from now, then tap RESTORE.

![Backups](docs/images/11_calibration_backups.png)

---

## 7. How to operate the lathe

### 7.1 Manual turning (DRO mode)

1. Zero the axes where you want them: touch off, then tap **ZERO X** or **ZERO Z**. M1–M3 hold three independent zeros per axis.
2. Turn with the handwheels. Raise **JOG** for fast moves and set ×1.0 for fine work.
3. **Power feed:**
   - Move Z to where the feed must stop, then tap **SET STOP**.
   - Go back to the start, set the feed knob, and close the **half-nut lever**.
   - Z feeds at the knob rate (ramping up from 60 mm/min) and stops at the Z stop, at a limit, at E-STOP, or when the lever is opened.
   - While the feed runs, the banner above the Z-STOP shows **FEED → Z-STOP** with the percentage done, the time left and a progress bar. A beep sounds when the stop is reached.
4. **GO TO** (automatic Z positioning):
   - **Z → Z-STOP** drives Z to the stop of the active memory.
   - **Z → START OF CUT** drives Z back to where the last half-nut feed started, ready for the next pass.
   - **Retract the tool in X first.** The move ramps up to `GOTO_RATE_MM_MIN` (600 mm/min), shows its progress in the banner, and beeps when it arrives.
   - It stops at once on **STOP MOVE**, E-STOP, or a limit switch in the direction of travel.
   - It is refused while E-STOP is on, the half-nut lever is closed, or another move is running. MODES is locked while a move or feed runs.

### 7.2 Thread cutting

| Step | Screen | What you do |
|---|---|---|
| 1 | ![](docs/images/10_thread_1_size.png) | Choose the thread size (28 metric and UNC/UNF sizes), then the material and the tool (HSS / Carbide). |
| 2 | ![](docs/images/10_thread_2_measured_od.png) | Turn the OD and enter the **measured** diameter with − / + (0.01 mm or 0.0005 in steps). |
| 3 | ![](docs/images/10_thread_3_touch_c391.png) | Touch the **C391 gauge** to the OD and press ACCEPT. Then touch the **threading tip** to the OD and press ACCEPT. Final depth is measured from the C391 touch; a touch-off that is off by more than ±50% of the thread depth is refused. |
| 4 | — | Move X out to the **retract** position, move Z to the **end** of the thread, then to the **start** (at least 5 mm away). Press ACCEPT after each. |
| 5 | ![](docs/images/10_thread_4_ready.png) | Set the spindle at or below the shown maximum. The recommended RPM comes from material × tool, capped by the step rate. Press **RUN PASS**. |
| 6 | ![](docs/images/10_thread_5_running.png) | The pass runs: approach, infeed, synchronised cut, retract, return. Press RUN PASS for each next pass (scratch → degressive passes → spring passes). |
| 7 | ![](docs/images/10_thread_6_done.png) | Done. The screen shows the **3-wire check**: best wire size and the expected reading over the wires. |

Passes follow the Arduino schedule:

- **Count:** `72·P/25.4 + 4` passes.
- **Depth:** constant chip area, with depth ∝ √(n−1) and the first pass at √0.3.
- **Flank infeed:** 27.5°.
- **Spring passes:** 2 at full depth (see Settings).

### 7.3 Profile / taper

![](docs/images/20_profile_1_touch_od.png)

1. Touch the tool to the **stock OD** and press ACCEPT. Move X out to the **retract** position (at least 1 mm outside) and press ACCEPT.
2. Choose the number of points (2–10).
   ![](docs/images/20_profile_2_points.png)
3. For each point, move the tool to the profile point with the handwheels and press **RECORD POINT**.
   - Points must go one way along Z (no undercuts).
   - The same point twice is refused.
4. Set the depth of cut (0.05 mm or 0.002 in steps). The screen shows the number of passes and the time.
   ![](docs/images/20_profile_3_doc.png)
5. Press **START CUT**.
   - **Rough passes** step down by the depth of cut and never go below the profile plus a 0.07 mm finish allowance.
   - **One finish pass** then follows the profile exactly.
   - Feed is the knob rate along the real path.
   ![](docs/images/20_profile_4_running.png)

### 7.4 Radius / sphere

| Step | What you do |
|---|---|
| Arc type | **External** (ball, convex) or **Internal** (cove, concave) ![](docs/images/30_radius_1_arc_type.png) |
| Insert | **Round** (10 mm, r = 5) or **Diamond** (nose r = 0.794 mm); confirm the size |
| Stock OD | Touch the tool to a known OD and press ACCEPT. Retract X and press ACCEPT. |
| Radius | Set R (0.5 mm or 0.025 in steps) ![](docs/images/30_radius_2_radius.png) |
| Centre | **Move the tool so the DRO reads the arc centre.** Ball on the bar end: Z = end face − R, X = 0 (the axis). Cove: Z = middle of the cove, X = at or above the surface. ![](docs/images/30_radius_3_centre.png) |
| Depth of cut | Set it; the screen shows passes, time and tool-path radius ![](docs/images/30_radius_4_doc.png) |
| Cut | **START CUT**: concentric roughing arcs from the outside in (ball) or growing (cove), then the finish arc ![](docs/images/30_radius_5_running.png) |

> The DRO is on the insert's **touch point**: OD touched from +X, face from +Z. The program adds the insert radius on both axes, so the finished ball has exactly radius R about the centre you set. Arduino does the same with `arcInsRadCnt`.

### 7.5 Stopping, faults and limits

- **■ STOP** on a running wizard aborts the motion at once (the tool stays where it is). Then use EXIT.
- **E-STOP**, or a **limit switch** during an automatic move, stops it within 25 steps. The wizard shows "STOPPED – check the machine" with the reason.
- **Threading faults:**
  - *no spindle index pulse* — the spindle is not turning or the sensor is not seen.
  - *spindle index lost* — the spindle stopped during the cut.
  - *RPM too high for this pitch* — the speed is above the step-rate limit (measured during the cut, not just from the display).

### 7.6 Calibration (dial indicator)

> **Step-by-step operator instructions with screenshots: [CALIBRATION_GUIDE.md](CALIBRATION_GUIDE.md).** Below is a summary.
>
> **Servo drive tuning:** for ClearPath auto-tune and RAS, and for matching X and Z, see [CLEARPATH_TUNING.md](CLEARPATH_TUNING.md).

1. **MOTOR**
   - Mount the dial on the slide and choose the axis.
   - Press **TAKE UP SLACK**, zero the dial, then press **RUN MOVE**.
   - Type what the dial reads and press **ADD TRIAL**. Repeat in both directions.
2. **HANDWHEEL**
   - Press **Start**, turn the handwheel exactly one turn (to a mark), press **Done**.
   - Enter the turns made and the dial reading.
3. **BACKLASH** — the slide goes out and back; enter the leftover reading. This is for information only.
4. **REVIEW**
   - Check the proposed steps/mm, counts/turn and travel/turn; SKIP any you don't want.
   - **APPLY** (tap twice) makes them live and saves `autocal.json`. **REVERT TO START** undoes it.
   - Changes larger than 50% are refused, which usually means mm and inch were mixed up.
5. **MACHINE** (both axes)
   - **Feed knob:** turn it fully down, press **SET MIN**; fully up, press **SET MAX**; then **SAVE RANGE**. The full 0.5–50 IPM range then matches the knob's real travel.
   - **C391 gauge offset:** on one turned OD, touch the C391 gauge and press **RECORD GAUGE**. Touch the threading tip and press **RECORD TIP**, then **SAVE OFFSET**. Threading uses this for the final depth.
   - **Spindle sensor:** shows the live RPM, so you can check the index sensor.

![Machine page](docs/images/10_calibration_machine.png)

**What is saved and reloaded at every start:**

| Calibration | Saved in | Used for |
|---|---|---|
| Motor steps/mm, encoder counts/turn, handwheel travel (X and Z) | `autocal.json` (APPLY) | DRO, handwheel following, all automatic moves |
| Feed knob range | `autocal.json` (SAVE RANGE) | Feed rate (half-nut, profile, radius) |
| C391 gauge offset | `user_settings.json` (SAVE OFFSET or Settings) | Thread depth |
| Backlash | `autocal.json` | **Recorded only.** The software does not compensate it. Threading takes up backlash with its approach move. |
| Every trial | `autocal_history.jsonl` | Audit trail |

Handwheel direction (WHEEL NORMAL/REVERSED) and jog ratios are saved from the DRO screen.

---

## 8. Configuration and saved files

| File | Holds | Written by |
|---|---|---|
| `config.py` | Machine defaults: geometry, pins, limits, feeds, step rate | You (text editor) |
| `autocal.json` | Calibrated steps/mm, encoder counts, handwheel travel, feed knob range and backlash. It overrides `config.py` at start-up. | Calibration screen |
| `autocal_history.jsonl` | Every calibration trial (audit trail) | Calibration screen |
| `user_settings.json` | Jog ratios, wheel directions, Settings-screen preferences | DRO and Settings screens |
| `backups/vNNNN_<date>.json` | Numbered versions of `autocal.json` + `user_settings.json`, written at every save and at start-up (newest `SETTINGS_BACKUP_KEEP` = 50 kept). Compare a version with the current values and restore it on calibration page **6 BACKUPS**. | Automatic |
| `logs/lathe.log` | Rotating log (8 MB × 3) with one-line trace records (`thread.pass …`) | The program |

Useful `config.py` entries:

- **Units and limits:** `DEFAULT_UNIT_MM`, `LIMITS_ENABLED`, `LIMIT_NORMALLY_CLOSED`.
- **Half-nut:** `HALFNUT_ACTIVE_LOW`, `HALFNUT_INVERT`, `HALFNUT_START_FEED_MM`.
- **Jog:** `JOG_*_RATIO_MAX`.
- **Motion and ADC:** `MAX_STEP_RATE_HZ`, `ADC_BACKEND`, `POT_REF_VOLTAGE`.

---

## 9. How the algorithms work

All formulas were checked against the Arduino sources (`libraries (2)/Lathe_v0.5.25_alpha0.1`).

| Mode | Algorithm | Same as Arduino? |
|---|---|---|
| **Handwheel** | Encoder counts × (travel per turn ÷ counts per turn) ÷ mm per step = servo steps. The jog ratio multiplies it. Z is ramped to ≤ 8 kHz with a backlog cap, so a fast spin never runs away. | Yes, with ramp and backlog protection added |
| **Half-nut** | Step size and pre-step to land exactly on the Z stop as in `30_HalfNut.ino`; absolute-time pacing so the real feed equals the knob setting. | Yes; E-STOP and limit checks added |
| **Thread depth** | depth = (OD_meas − OD)/2 + (OD − PD)/2 + (√3/4)·P from the measured OD; final X = C391 touch − (C391 offset + depth) | Identical |
| **Passes** | `nap = int(72P/25.4) + 4`; depth_n = total·√(n−1)/√(nap−1), first √0.3; 2 spring passes; scratch 0.025 mm | Identical |
| **Flank** | Z offset = (total − depth)·tan 27.5°. Arduino has `27.5·π·180` (wrong); Python uses radians correctly. | Bug fixed |
| **Spindle sync** | The period is measured from agreeing index pulses. Z = (revs + phase)·counts/rev. A late or early pulse is replaced by its prediction; 3 in a row re-sync. A missed pulse is bridged; 2.5 periods without a pulse = fault. | More robust than Arduino's delay-tuning loop |
| **Profile** | Rough passes at stock − k·DOC, clamped to profile + finish at every step; one finish pass on the profile; paced on the true path length; undercuts and repeated points refused. | Yes; the finish allowance is radial (Arduino offsets it along each corner's bisector) |
| **Radius** | Insert-centre path R ± r about the centre, touch-point compensated; concentric passes with step ≤ DOC; arc steps of about 1 count. | Same geometry; tangent face and extensions not ported |

Details and lessons learned: `.github/skills/mbw-lathe/MODE_ALGORITHMS.md`.

---

## 10. Simulator, tests and log checks

### 10.1 Simulator

```bash
python sim_run.py                          # all jobs on screen: HMI + simulator console
python sim_run.py --job thread_m10 cove    # thread_m10 thread_unc profile sphere cove
python sim_run.py --headless --fast        # no window, 40 kHz simulated step rate
python sim_run.py --backlash 3             # add mechanical backlash
python sim_run.py --ui-stall 20            # busy UI thread (late index pulses)
python sim_run.py --csv                    # also save each tool path as CSV
```

How a run works:

- A scripted operator uses the real screens: it taps the buttons, turns the simulated handwheels and starts the cuts.
- The simulated motors record where the tool **physically** was.
- Each job is then checked: pitch, same groove every pass, depth, flank angle, chip area, profile and arc shape, gouges, finished radius and feed rate.
- The log records are checked against a plan recomputed from first principles.

![Simulator console](docs/images/40_simulator_console.png)

The report and logs go to `logs/sim/`. The exit code is 0 only if every check passed.

### 10.2 Check a log from the real machine

```bash
./run_lathe.sh --debug              # cut the job
python sim_run.py --verify-log logs/lathe.log
```

Every thread, profile, radius and half-nut record is recomputed and compared, and any `motion.fault` or program error is listed.

**Logs to send for help:** `python log_setup.py --bundle` writes `logs/support_<time>.zip`. It contains `lathe.log*`, `config.py`, `autocal.json`, the calibration history, `user_settings.json` and the software version. `python log_setup.py logs/lathe.log thread.` prints just the thread records as JSON.

`logs/lathe.log` holds one-line trace records (`event key=value …`), written at INFO so they are kept even without `--debug`:

| Event | When | Fields |
|---|---|---|
| `session.start` / `session.hardware` / `session.end` | start, HAL chosen, exit | date, git version, Python, OS, back-end, limit and half-nut settings |
| `machine.geometry`, `calib.apply` | start, calibration | steps/mm in use |
| `mode.enter` / `mode.confirm` / `mode.exit` | every wizard button press | mode, step → next step, refusal reason, X/Z counts, all setup values |
| `thread.plan` / `thread.pass` / `thread.sync` | plan, each pass | depth schedule; infeed and offset; revs, lag, missed/late index pulses, RPM range |
| `profile.plan` / `profile.pass`, `radius.plan` / `radius.pass` | plan, each pass | levels, depth, radii, arc radius check, feed vs set |
| `halfnut.feed` | end of each power feed | set and actual feed, distance, stop reason |
| `safety.limit`, `safety.estop` | switch or E-STOP changes | all four switches, position, mode |
| `safety.drives` | E-STOP switched the servo ENABLE off or back on | enabled, position |
| `motion.fault` | an automatic move stopped | reason, position, E-STOP and limit state |
| `settings.change` | Settings screen, wheel direction | key and value |
| `system.error` | any uncaught exception, in any thread | thread, error, full traceback |

`--debug` (or `DEBUG_HAL = True`) adds per-step handwheel and HAL lines. Those are useful for wiring problems but large; set `DEBUG_HAL = False` for normal use.

### 10.3 Tests

```bash
cd lathe_rpi
QT_QPA_PLATFORM=offscreen python -m pytest tests -q --ignore=tests/test_ui_visual.py
```

There are about 410 tests and they cover **96%** of the application code. They include:

- the modes, thread sync and safety interlocks
- the real Pi HALs (gpiozero/lgpio and pigpio), run against fake GPIO modules
- every screen and button, and that every screen fits 800×480
- wizards, calibration, settings, logging and saved-file robustness
- the simulator and its command line

Coverage report: `python -m pytest tests --ignore=tests/test_ui_visual.py --cov=core --cov=hal --cov=modes --cov=sim --cov=ui --cov=log_setup --cov=sim_run --cov-report=term-missing` (needs `pip install pytest-cov`).

**HTML report.** Every run writes `logs/test_report.html` (no extra packages; turn it off with `--no-html-report`, or change the path with `--html-report=FILE`). `run_tests.bat` opens it automatically when a test fails. The page shows:

- a red or green banner with pass/fail/error/skip tiles; click a tile to filter the list
- a **Failures** table listing each failed test, its reason (the assertion message and the failing source line) and its file:line; the file:line link opens the file in VS Code
- one section per test file, opened automatically when that file has failures, with the full traceback and any captured output/log
- the 10 slowest tests

The simulator writes a matching `logs/sim/<stamp>_report.html`. It lists failed checks first, each with its expected and measured value, and links to the job's log.

**CI (GitHub Actions):** `.github/workflows/lathe-tests.yml` runs on every push and pull request, on Ubuntu with Python 3.12 and Qt offscreen.
- It runs the unit tests with coverage, then every simulator job (`sim_run.py --headless --fast`).
- The run page shows a summary: test totals, a table of **each failed test with its reason**, and the simulator verdict with any failed checks.
- The HTML test report, JUnit XML and simulator reports are attached as the artifact **lathe-test-reports**.
- The badge at the top of this README shows the state of the branch.

Timing tests allow 25 ms of desktop scheduler stalls; on a heavily loaded PC some can fail occasionally, so re-run them. `tests/test_ui_visual.py` crashes Python 3.14 + PyQt5 on Windows; skip it there.

---

## 11. Troubleshooting

### 11.1 How to debug a problem

1. **Reproduce it with full logging:** `./run_lathe.sh --debug`, or set `DEBUG_HAL = True` in `config.py`. Note the time and what you pressed.
2. **Check the log for errors:**
   ```bash
   grep -E "system.error|motion.fault|safety\." logs/lathe.log    # crashes, stopped moves, limits/E-STOP
   python sim_run.py --verify-log logs/lathe.log                  # re-checks every thread/profile/radius pass
   python log_setup.py logs/lathe.log thread.                      # just the thread records, as JSON
   ```
3. **Read the job:**
   - `mode.confirm` lines show each wizard step, the value entered and why a step was refused.
   - `*.plan` / `*.pass` / `*.sync` show what the algorithm computed and what the motors did.
4. **Hardware symptoms** (no movement, wrong axis, no RPM, IPM stuck): run the bench scripts in `test/` with the main program closed:
   - `python test/gpio_read.py`: inputs and switches
   - `python test/enc_drive_motor.py`: handwheel → motor
   - `python test/test_c3.py`: spindle sensor
   - `i2cdetect -y 1`: ADC at 0x48
5. **Try it without the machine:** `python sim_run.py --job <job>` replays a job on simulated hardware, to see whether the problem is in the software or the machine.
6. **Send it:** `python log_setup.py --bundle` and share the `logs/support_<time>.zip` with a short note: what you did, what you expected, and the time it happened.

| Symptom | Likely cause | What to do |
|---|---|---|
| "MbW Lathe – no hardware" message at start | Not on the Pi, or gpiozero/lgpio (or pigpio) missing, or the HAT/GPIO cannot be opened | The message lists each back-end's error. Install the packages (§ 4.1), check the HAT. On a PC use `python sim_run.py` |
| Nothing on the screen when running `sim_run.py` | `QT_QPA_PLATFORM=offscreen` is set in the shell | Live runs now ignore it; otherwise `Remove-Item Env:QT_QPA_PLATFORM` (PowerShell) or `unset QT_QPA_PLATFORM` |
| Handwheel drives the wrong axis | Encoder plugs vs `config.py` pins | Swap the J4/J5 plugs, or the `GPIO_*_ENC_*` numbers |
| Handwheel moves backwards | Encoder A/B or motor direction | Tap WHEEL NORMAL → REVERSED for that axis |
| Screen permanently red, "LIMIT HIT" | NC switch open or wire broken; or switches are NO while `LIMIT_NORMALLY_CLOSED = True` | Check the wiring; set the switch type in `config.py` |
| IPM stuck at 0.5 or 50 | Pot wiper or ADC | `i2cdetect -y 1` should show 0x48; check J6 and `POT_REF_VOLTAGE` |
| RPM 0 or jumping | C3 power or divider | 5 V on the sensor, ≈ 3.3 V pulses at GPIO 12 |
| Half-nut feed never starts | Lever polarity | Toggle `HALFNUT_INVERT`; the lever must be seen released first |
| "RPM too high for this pitch" | Spindle faster than steps allow | Slow the spindle to the "max" shown on the thread screen |
| DRO ≠ dial | Not calibrated | MODES → Calibration (§ 7.6) |
| Servo does not move | ENABLE, 70 V, or MSP setup | Check J2/J3 wiring (note the 3-pin footprint issue), 800 counts/rev, E-STOP released |

---

## 12. Project structure

```
lathe_rpi/
├── main.py, run_lathe.sh, install_desktop.sh, MbWLathe.desktop
├── config.py                 machine configuration
├── log_setup.py              logging + KV trace records
├── hal/                      hardware back-ends: rpi5 (gpiozero/lgpio), rpi (pigpio); mock + sim for tests/simulator only
├── core/                     motion controller, spindle, half-nut, feed, limit guard,
│                             autocal (calibration maths), settings_store, state
├── modes/                    standard, threading, profile, radius (state machines)
├── ui/                       app window, theme, jog slider, wizard base, screens/
├── sim/                      simulator: recorder, jobs (scripted operator), verify, runner, console
├── sim_run.py                simulator / log-verifier command line
├── docs/                     make_screenshots.py + images/ for this README
├── test/                     bench scripts for real hardware (gpio_read, enc_drive_motor, calibration_tool …)
├── tests/                    pytest suite (desktop, no hardware)
├── HARDWARE.md, UI_GUIDE.md, TESTING_GUIDE.md   older detailed notes
└── demo.py                   self-running demo on simulated hardware
```

---

## 13. Known limitations and open items

- **Not yet proven on the real Pi and servos.** In particular: the step rate (10 kHz assumed), thread sync lag on the Pi, and the measured finished parts. Use `--verify-log` on the first real jobs.
- **HAT:** J2/J3 need 6-pin terminals, and the DRC fixes must be applied before fabrication. The encoder pin assignment differs between the HAT notes and `config.py` (§ 3.1).
- **Heavy screen work during threading:** a UI thread that blocks Python for ≥ 20 ms freezes Z mid-cut (the simulator `--ui-stall 40` shows this). The screens are kept light, and the animated work view is off (`ANIMATION_ENABLED = False`).
- **Threading:** internal threads are not implemented (unfinished in Arduino too); there is no extra "adjust depth" pass.
- **Profile:** the finish allowance is radial only (no corner bisector offset); maximum 10 points (Arduino: 20).
- **Radius:** no tangent face, shoulder or dumbbell extensions; the arc is fixed at 90° (ball) or 180° (cove).
- **Safety:** the screen E-STOP switches the drives off through the Pi's ENABLE outputs, but that still depends on the Pi running. The hard-wired ENABLE cut (§ 3.4) is still required.

---

*Based on the original MbW lathe project by Rob Wade (WadeODesign LLC). Raspberry Pi port: MbW System Upgrade project.*
