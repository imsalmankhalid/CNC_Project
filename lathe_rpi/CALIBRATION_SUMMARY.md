# Servo Calibration Page – Summary and Open Items

## What was done

The supplied `CNC_Lathe_Servo_Calibration.xlsx` was compared with the project and turned into a working feature.

1. **Geometry corrected from the spreadsheet** (`config.py`). The committed values did not match the real machine, so DRO, half-nut feed, threading, profile and radius maths were off.

   | | Spreadsheet (real) | Previous `config.py` |
   |---|---|---|
   | Z pulleys (motor/screw) | 24 / 60 | 28 / 28 |
   | Z lead | 4 mm | 5 mm |
   | X lead | 4 mm | 2 mm |
   | Pulses per motor rev | 900 | 800 |
   | Z steps/mm | 562.5 | 160 |
   | X steps/mm | 225 | 400 |

2. **Runtime calibration** (`config.py`): `apply_calibration()` changes the scale live and saves `calibration.json`. It is reloaded at startup, and an invalid file is ignored.
3. **Calibration model** (`core/calibration.py`): draft, validate and apply logic with no Qt dependency, covered by `tests/test_calibration.py`.
4. **New touch screen** (`ui/screens/calibration_screen.py`), reached from Mode Select via **Calibrate**:
   - *Geometry tab*: −/+ steppers (hold to repeat) for pulley teeth, lead and pulses/rev, per axis.
   - *Measure tab*: commanded vs measured travel with stepper and slider, giving the correction factor (spreadsheet rows 15–23).
   - Loads the live values on open, two-tap APPLY, REVERT, BACK.
5. **Bug fix**: `config.py` began with `b"""`, a syntax error that stopped the app and tests from importing it.

### Safety checks and inter-dependencies

- Hard limits (APPLY disabled): teeth 10–200, pulley ratio 0.25–6, lead 0.5–25 mm, pulses/rev 200–25600, correction factor 0.90–1.10.
- Changing geometry locks the Measure tab and resets the old correction to 1.0, because an old measurement is invalid for new pulleys.
- Corrections compound: new factor = live factor × commanded ÷ measured.
- Warnings (not blocking): correction over ±2 %, test travel under 1 in, resolution too coarse for ±0.001 in, Z step rate above the Pi output limit.
- APPLY is blocked while the half-nut is feeding or a machining mode is active.

## Screenshots (mock hardware, 800×480)

Captured with `MockInterface`. The Measure shots (07–09) come after an earlier mock apply of Z lead 4.15 mm, so their "Live" steps/in differ from the spreadsheet.

| | |
|---|---|
| ![](docs/calibration/01_mode_select_calibrate_button.png) Mode Select with new Calibrate button | ![](docs/calibration/02_geometry_live_values.png) Geometry tab, live values loaded |
| ![](docs/calibration/03_geometry_edited_warning.png) Edited value, warning shown | ![](docs/calibration/04_apply_confirm_tap.png) First tap on APPLY asks for confirmation |
| ![](docs/calibration/05_applied_and_saved.png) Applied and saved | ![](docs/calibration/06_invalid_blocked.png) Invalid geometry, APPLY disabled |
| ![](docs/calibration/07_measure_travel.png) Measure tab, Z reads 0.004 in long | ![](docs/calibration/08_measure_applied.png) Measured correction applied |
| ![](docs/calibration/09_measure_locked_geometry_pending.png) Measure locked while geometry is pending | ![](docs/calibration/10_apply_blocked_machining_mode.png) APPLY blocked in a machining mode |

## Open items and difficulties (need work)

### Needs real data or hardware
- **Measured-travel cells in the spreadsheet are blank**, so every correction factor is currently 1.0. A 1 in test move per axis has to be measured (one direction, backlash taken up).
- **4 mm lead is an assumption** (the spreadsheet footnote says so). It should be verified against the ball-screw datasheets (2504, 1204).
- **Nothing has been run on the real Pi and servos.** Only mock hardware and offscreen or desktop rendering were used. Touch size, hold-to-repeat timing and fonts on the 7" panel are unchecked.

### Motion and performance
- **Z cannot reach full feed.** At 562.5 steps/mm, 50 IPM needs about 11.9 kHz of step pulses, but the Pi 5 software-timed output (50 µs pulse + 50 µs gap) manages about 10 kHz, so feed tops out near 42 IPM. The 10 kHz figure (`MAX_STEP_RATE_HZ`) is derived from the timing constants, not measured. It is specific to the gpiozero backend, and the pigpio backend is hardware-timed and would differ. Needs a bench test, and probably hardware-timed pulse generation.
- **Z handwheel velocity banding is disabled** (marked TEMPORARY in `motion_controller.py`). Z jogs at one step per count, which limits rapid traverse with the higher steps/mm.
- **Backlash is not compensated.** The calibration corrects scale only, as the spreadsheet itself notes.

### Functional gaps
- **X DRO shows radius, with no diameter mode.** The spreadsheet warns that 0.001 in on the slide is 0.002 in on diameter. The page shows the diameter error, but the main DRO does not.
- **Hard-coded 800 counts in `radius_screen.py` line 127** (`doc = s.cut_depth_cnt * 2.0 / 800`). This is now wrong for 900 counts and 4 mm pitch and should use `cfg`.
- **Geometry changes rescale the DRO.** Position counts are kept, so Z-stops and memory zeros change physical meaning. There is no prompt to re-zero.
- **Handwheel ratio and encoder counts are not on the page**, because the spreadsheet does not cover them.
- **APPLY blocks only on half-nut feed or an active mode.** It does not check whether the handwheel is being turned at that moment.
- **Mode setups cached at `enter()`** (profile/radius cut depth in counts) are only refreshed on re-entry. This is hidden by the mode check, but fragile.

### Process and housekeeping
- `calibration.json` is machine-specific and not in `.gitignore`. On the Pi it also needs a writable path, which matters if the app runs as root for SCHED_FIFO.
- `tests/test_ui_visual.py` passes its assertions but crashes the interpreter at Qt teardown (PyQt5 with Python 3.14). This predates this work. It was excluded from the last test run, so the UI wiring is not covered by an automated UI test yet.
- The repo-wide docs (`UI_GUIDE.md`, `README.md`, the lathe skill file) do not mention the new screen or `calibration.json`.
