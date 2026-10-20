# Mode Algorithms – Reference and Lessons Learned

Read this before changing `modes/threading_mode.py`, `profile_mode.py`,
`radius_mode.py`, `core/motion_controller.py`, `core/halfnut.py` or
`config.py` geometry.  It records how the algorithms work, where they come
from in the Arduino firmware, what was wrong, and how to verify changes.

## Ground truth

- **Arduino firmware is the reference**:
  `libraries (2)/Lathe_v0.5.25_alpha0.1/Lathe_v0.5.25_alpha0.1/`.
  Tables and constants are in `Lathe_v0.5.25_alpha0.1.ino` (around lines
  237–400). The algorithms are in `40_Thread.ino`, `50_Profile.ino` and
  `60_Radius.ino`. Defaults reset in `70_Mode.ino`.
- **Machine geometry is set by `CNC_Lathe_Servo_Calibration.xlsx`** (repo
  root), not by the Arduino constants. The Arduino used 800 counts/rev with
  5 mm / 2 mm leads. The real machine is:

  | Axis | Pulleys (motor/screw) | Lead | Pulses/rev | Steps/mm |
  |---|---|---|---|---|
  | Z | 24 / 60 | 4 mm | 900 | 562.5 |
  | X | 24 / 24 | 4 mm | 900 | 225 |

- **Never hard-code counts.** Use `cfg.Z_PITCH`, `cfg.X_PITCH`,
  `cfg.*_MTR_CNT_PER_REV` or `cfg.*_STEPS_PER_MM`. These are recomputed at
  runtime when calibration is applied (`config.recompute_derived()`), so
  read them at call time and don't cache them at import.
- The Arduino's `xPitch/zPitch` shortcut assumes equal counts/rev on both
  axes. Port it as an mm conversion instead: X counts → mm (÷ X counts/mm),
  then mm → Z counts (× Z counts/mm).

## Coordinate conventions

- Positions are motor counts in `MachineState.mtr_pos_z` / `mtr_pos_x`.
- **X grows outward** (larger radius). "Infeed" is negative X.
- X is **radius**, not diameter; there is no diameter mode yet.
- All recorded wizard positions (stock OD, tip, centre, retract) are the
  tool position as touched.

## Shared motion infrastructure (`modes/base_mode.py`)

Every automatic move must go through these helpers:

| Helper | Purpose |
|---|---|
| `with self._auto_motion():` | Sets `state.auto_motion` (locks out handwheels and half-nut), turns a `MotionFault` into `self.fault` and always clears the flag |
| `self._move(axis, counts)` / `self._move_to(axis, target)` | Moves in 50-count chunks (`MOVE_CHUNK`) and calls `_check_safe` before each chunk |
| `self._check_safe(axis)` | Raises `MotionFault` on abort, `state.estop` or that axis's limit (`limit_z` / `limit_x`) |
| `self._step(axis, n)` | One HAL call plus a locked position update; use only inside loops that already call `_check_safe` |

After a run, set `self.step = 50 if self.fault else 40`. The screens show
`mode.fault`.

Interlocks elsewhere:
- `MotionController._handwheel_cycle()` follows handwheels in modes 0, 1, 3
  and 4 unless E-stop is set or `auto_motion` is true. Otherwise it calls
  `_discard_handwheel()`, which resyncs the encoder baseline so rotation is
  dropped, not replayed afterwards.
- `HalfNutController.poll()` only acts in mode 0 with no `auto_motion`.
- `SpindleMonitor` publishes `state.spindle_index_time_us` /
  `spindle_prev_index_us` (in `hw.micros()` time).

## Threading (`40_Thread.ino` → `threading_mode.py`)

- **Table:** 28 entries built from the verbatim Arduino arrays (`_NOM`,
  `_PITCH`, `_OD_NOM`, `_OD_TOL`, `_OD_PITCH_NOM`). Tuple layout: `(name,
  pitch, od_nom, od_tol, pitch_dia)`.
- **Recommended RPM:** `SFM × tool_factor × 4 / (OD in inches)`. It is
  clamped to 105 % of the spindle minimum, 80 % of the spindle maximum, and
  `max_rpm_for_step_rate()` (`MAX_STEP_RATE_HZ × 0.8 × 60 / counts per
  spindle rev`).
- **Full depth** (from the C391 touch): `C391 + odMeas/2 + OD/2 −
  pitchDia/2 + (√3/2·P)/2` mm. `infeed_total = x_depth_pos − tip_pos`
  (negative counts).
- **Number of passes:** `nap = int(72·P/25.4) + 4`.
- **Depth of pass N** (constant chip area): pass 1 is `total·√0.3/√(nap−1)`;
  pass N is `total·√(N−1)/√(nap−1)`. The depth is **absolute from the tip**,
  not relative to the previous pass.
- **Flank offset:** `(total − depth_N)·tan(27.5°)` converted X → Z counts.
  It is negative (start behind `z_start`), and 0 at full depth.
- **Schedule:** a scratch pass (0.025 mm) first, then `nap` passes, then
  `THRD_AUTO_SPRING` spring passes at full depth.
- **One pass:**
  1. X to retract.
  2. Z to `start + offset − 0.5 mm` (in the cutting direction), then to
     `start + offset`, which takes up backlash.
  3. X to `tip + depth`.
  4. Synchronised cut.
  5. X to retract, then Z back to start.
- **Synchronised cut (`_cut_synced`):** wait for a new index pulse (fault
  after 3 s). Then the target Z is `(revolutions since start + phase) ×
  counts per rev`. The period is re-measured on every pulse, and a missed
  pulse is counted as `round(elapsed / period)` revolutions. This replaces
  the Arduino delay-correction loop (`thrdCutDelay ± 2·deltaDelay`), with
  the same goal of keeping every pass in the same groove.
- **Wizard steps:** 0 size, 2 material, 4 tool, 6 measured OD (±0.01 mm),
  8 C391, 11 tip (checks C391-to-tip ≈ 13.86 ± 2 mm), 20 retract, 22 Z end,
  24 Z start (≥ 5 mm from the end), 30/31 run next pass, 40 done.

## Profile / taper (`50_Profile.ino` → `profile_mode.py`)

- **Passes:** `rough = ceil((stock − (deepest point + finish)) / DOC)`, plus
  one finish pass.
- **Rough pass k:** X target = `max(stock − k·DOC, profile(z) + finish)`.
  Use `max`, never `min`, because larger X stays outside the profile.
  Apply it at **every interpolation step**, not only at segment end points.
- **Finish pass:** follows the profile exactly.
- **Interpolation:** 1 count on the longer axis of each segment. The feed
  delay comes from the actual move length.
- **DOC guard:** the rough DOC must stay greater than the finish DOC
  (`select_prev`), as in Arduino `01_Buttons.ino`.
- **Not yet ported:**
  - Arduino `TprOffsetCalc` offsets the finish allowance along each corner's
    angle bisector; here the allowance is radial only.
  - `cut_direction` is unused.

## Radius / sphere (`60_Radius.ino` → `radius_mode.py`)

- **Tool-path radius:** `R + r_insert` external (convex), `R − r_insert`
  internal (cove), as in Arduino `arcRadDisp`. If the internal path radius
  is ≤ 0, the wizard returns to step 13 with a fault.
- **External path:** `x = cx + rp·sin t`, t = 0..90°. Roughing goes **outside
  in**, from `hypot(rp, stock − cx)` down to `rp`. This assumes the stock face
  is at the ball tip.
- **Internal path:** `x = cx − rp·sin t`, t = 0..180°. Roughing grows from
  just past the gap between the centre and the stock up to `rp`.
- **Step size:** chosen so that each axis moves about 1 count per step. Use
  `t = span·i/n` so the end angle is hit exactly. Never use a float
  accumulator.
- **Not yet ported:** the Arduino workflow (tangent face, min/max diameter,
  Z/X extensions, the 45° X/Z hand-off using the circle equation).

## Bugs fixed (Oct 2026) – check for these patterns again

| Area | Bug | Lesson |
|---|---|---|
| config | File started with `b"""`, so nothing could import it | Run the test suite after every edit; a collection error means everything is broken |
| geometry | 28/28 pulleys, 5/2 mm leads, 800 counts were stale Arduino values | The geometry comes from the calibration spreadsheet |
| safety | Handwheel stepped motors during profile/radius auto moves | Always use `_auto_motion()` |
| safety | No E-stop or limit checks in auto loops; one huge blocking HAL call | Always use `_move()` chunks |
| threading | Index wait never fired (listener never registered) | Test synchronisation against a simulated spindle |
| threading | Infeed relative to retract, so passes never got deeper | Target **absolute** positions |
| threading | Step 31 had no `confirm()` branch | Every screen step with a button needs a mode branch |
| profile | `min()` clamp gave a full-depth first pass | Decide which direction is "outside" first, then choose min or max |
| radius | Same insert sign for both arc types; negative radii; cove bulged outward | Check the sign for **both** arc types in tests |
| radius screen | `* 2.0 / 800` hard-coded | Never hard-code counts |

## How to verify a change

- Unit tests (about 5 s): `cd lathe_rpi; python -m pytest tests/ -q
  --ignore=tests/test_ui_visual.py`
  - `tests/test_auto_motion.py`: interlocks and `_move` faults.
  - `tests/test_profile_mode.py`, `tests/test_radius_mode.py`: record every
    tool position by spying on `mode._step` and assert the geometry.
    Monkeypatch `modes.<mode>.time.sleep` to keep the tests fast.
  - `tests/test_threading_passes.py`: the `Spindle` helper thread publishes
    index pulses. Monkeypatch `cfg.MAX_STEP_RATE_HZ` for fast spindles, and
    check sync against the **actual** pulse times, not the nominal period.
- `tests/test_ui_visual.py` crashes the interpreter on Windows with Python
  3.14 + PyQt5. This happened before this work. Smoke-test screens instead
  by building `MainWindow(hw=MockInterface())`, setting `mode.step` to each
  value, calling `screen._refresh()` and saving `win.grab()`.
- Run timing-sensitive tests several times
  (`1..5 | % { python -m pytest ... }`).

## Still open

- Nothing has been run on the real Pi and servos.
- The Z step-rate ceiling (`MAX_STEP_RATE_HZ`, about 10 kHz with software
  timing) limits threading RPM, for example to about 568 RPM for M10×1.5.
  It needs a bench measurement, or hardware-timed pulses.
- Profile corner offsets, the radius face/diameter workflow, diameter mode,
  backlash compensation and handwheel velocity banding (`motion_controller`
  TEMPORARY block) are not done.
- Screen callbacks are fired from motion threads (`_notify()`). They should
  be marshalled to the Qt thread with signals.
