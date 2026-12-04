# Mode Algorithms – Reference and Lessons Learned

Read this before changing `modes/threading_mode.py`, `profile_mode.py`,
`radius_mode.py`, `core/motion_controller.py`, `core/halfnut.py` or
`config.py` geometry.  It records how the algorithms work, where they come
from in the Arduino firmware, what was wrong, and how to verify changes.

## Ground truth

> **cnc_lathe_calibration_ui branch notes.** This branch has the corrected modes above on top of the
> `cnc_lathe` bench work: geometry comes from `X/Z_STEPS_PER_MM_CAL` (see `core/autocal.py`), not from
> the spreadsheet factors; `config.recompute_derived()` rebuilds `X_PITCH`, `Z_PITCH`, `*_STEPS_PER_MM`.
> Differences from `main`: (1) `BaseMode._check_safe(axis, sign)` also checks the *per-direction* limit
> flags, because the whole-axis `limit_x` is disabled on the bench build; (2) `LimitGuard`
> (`core/limit_guard.py`) wraps the HAL for the automatic modes as a second line of defence; (3) wizard
> +/- steps follow the DRO unit (`BaseMode._unit_step_mm`); (4) the half-nut feed sets `auto_motion`,
> stops on E-STOP, and logs `halfnut.feed`; (5) wizard screens use the shared layout in `ui/wizard.py`.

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
  The half-nut feed itself sets `auto_motion` while it runs and stops on
  the lever, E-stop, `limit_z`/`limit_z_plus` or the Z-stop target.
- `SpindleMonitor` publishes `state.spindle_index_time_us` /
  `spindle_prev_index_us` (in `hw.micros()` time).
- **Feed pacing:** `BaseMode._pace(t0, dist_mm, feed)` sleeps until the
  distance is due on an absolute schedule (the half-nut uses `next_t +=
  period`). Never `sleep(step / feed)` per step, because the HAL step time and
  loop overhead then add up and the real feed comes out slow.
- **Qt thread rule:** modes call `_notify()` from motion threads. Screens
  register `self._step_signal.emit` (a `pyqtSignal(int)`), so Qt queues the
  refresh to the GUI thread. Calling widget methods from a motion thread
  crashed the HMI silently.
- **Time remaining:** each mode implements `pass_seconds(k)`:
  - Profile: path length / feed + rapids at the step rate.
  - Radius: arc length / feed + rapids.
  - Thread: Z length / counts per rev × 60 / RPM, + half a revolution of
    index wait, + rapids.

  `BaseMode.time_left_s()` sums the remaining passes and scales them by
  actual/planned of the passes timed so far (`_pass_begin` / `_pass_end`,
  clamped 0.5–3×). The screens show it in the big value line ("Pass 4 / 8 ·
  0:13 left"); the DOC step shows the estimated total. The thread estimate
  is machining time only; it excludes the operator pressing RUN between
  passes.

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
- **Synchronised cut (`_cut_synced`):** first `_measure_period()` waits for
  index pulses until two consecutive intervals agree (both whole multiples of
  the shorter one, ±`PERIOD_BAND` 5%) and starts the cut on the last one; the
  `spindle_rpm` reading is not used (it is stale or bogus right after a
  spindle restart). Then the target Z is `(revolutions since start + phase) ×
  counts per rev`. A pulse within ±5% of its predicted time re-anchors the
  phase and updates the period; a missed pulse counts as `round(elapsed /
  period)` revolutions. A pulse reported late/early (callback delayed by a
  busy CPU) is replaced by its predicted time (`glitches` in the trace), so
  it cannot stretch the pitch; `RESYNC_AFTER` (3) off-prediction pulses in a
  row are a real speed change and re-sync. `_measure_period` ignores pulse
  pairs closer than half the shortest spindle period (a late pulse catching
  up) and multiples above 3. A gentler PLL (share of each error into phase
  and period) was tried and was worse: one late pulse skewed the next
  revolution's period. The RPM limit is checked on the measured period. The phase may
  run up to 2.0 revolutions (dead-reckoning through one missed pulse); more
  than 2.5 periods without a pulse raises "spindle index lost" (2.2 gave
  false stops with a missed pulse plus normal timestamp jitter). This
  replaces the Arduino delay-correction loop (`thrdCutDelay ± 2·deltaDelay`),
  with the same goal of keeping every pass in the same groove.
- **Touch-off guard (step 11):** the final X is anchored to the C391 touch,
  so the tip-to-full-depth distance must be 0.5–1.5× the nominal thread
  depth (`DEPTH_RATIO`). Outside that, the operator must re-touch. This
  replaces the old ±2 mm C391 check, which allowed an outward infeed or
  about 3× depth.
- **Retract guard (step 20):** the retract must be outside the tip (OD).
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
  is paced on the **ideal** path length (`_pass_x_ideal`), not the 1-count
  stair steps, which are up to ~40% longer (radius mode likewise paces on
  `rp·t`). Pacing on the stair steps made the real arc feed 84% of the set
  value, found by the simulator.
- **DOC guard:** the rough DOC must stay greater than the finish DOC
  (`select_prev`), as in Arduino `01_Buttons.ino`.
- **Point guard (step 10):** a repeated point is refused, and Z must keep one
  direction once it has moved (a step back is an undercut the tool can't
  reach), as Arduino `50_Profile.ino` checks against `tprCutDir`.
- **Not yet ported:**
  - Arduino `TprOffsetCalc` offsets the finish allowance along each corner's
    angle bisector; here the allowance is radial only.
  - `cut_direction` is unused.

## Radius / sphere (`60_Radius.ino` → `radius_mode.py`)

- **Tool-path radius:** `R + r_insert` external (convex), `R − r_insert`
  internal (cove), as in Arduino `arcRadDisp`. If the internal path radius
  is ≤ 0, the wizard returns to step 13 with a fault.
- **Tool reference:** the DRO is on the insert's *touch point* (OD touched
  from +X, face from +Z), so the insert centre is the DRO + r on both axes.
  The recorded centre is the real arc centre; the commanded path runs about
  `(cz − r, cx − r)` (`_path_centre`), like Arduino `arcRadCntrX =
  arcTngOdRad ± cut` with `arcInsRadCntX`. Before Nov 2026 the path ran about
  `(cz, cx)`: a ball "centred on the axis" came out r (5 mm with the round
  insert) off-axis and r long. The simulator models a point tool, so it could
  not see this; `test_dro_touch_point_lands_on_the_finished_ball` does.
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
| half-nut | Feed delay divided by 60 instead of multiplying (Arduino `30_HalfNut.ino:42`), so it fed at full HAL speed regardless of the pot | Compare trace `feed` with `feed_set` |
| half-nut | Handwheel could step Z mid-feed (overwritten at the end); no E-stop or `limit_z` check | Every automatic Z mover sets `auto_motion` |
| threading | Phase capped at 1.0, so one missed index pulse froze Z for a whole revolution (`max_lag` ≈ 1 rev) | Dead-reckon through one pulse, fault after 2.2 |
| threading | ±2 mm C391 tolerance allowed an outward or about 3× infeed | Check the derived quantity (depth ratio), not the raw input |
| feed pacing | Per-step `sleep(d / feed)` plus HAL time made the real feed about 70 % of the set value at 300 mm/min | Pace to an absolute schedule; check trace `feed` against `feed_set` |
| UI | Modes refreshed screens from motion threads; the HMI died after the first thread pass once the view painted continuously | Widgets only on the GUI thread; use a signal |
| UI | Main screen needed 950 px (one-line button labels), so on the 800×480 panel the right side, including E-STOP, was cut off. Every desktop screenshot was 950 px wide, which hid it | `tests/test_layout_eta.py` checks every screen fits `DISPLAY_WIDTH`×`DISPLAY_HEIGHT`. Measure with real fonts: offscreen Qt without fonts gives wrong sizes, so set `QT_QPA_FONTDIR` |
| feed pacing | Profile/radius paced on the 1-count stair-step length: real arc feed 84% of set (trace `feed` said 100%) | Measure feed from the physical tool path (simulator), not from the mode's own bookkeeping |
| threading | First period from `spindle_rpm`; after a spindle restart that was 6 rpm (first pulse after a long gap), so pass 1 lagged a full revolution. One late index timestamp (UI repaint holding the GIL) became the period and stretched the pitch 3% | Measure the period from agreeing pulses; trust the prediction over a late timestamp |

## Debug trace (for hardware debugging)

Trace records are logged at INFO, so they are always in the log. `cfg.DEBUG_HAL = True` or
`LATHE_DEBUG_HAL=1` adds the per-step handwheel/HAL lines. Besides the table below there are
`session.start/hardware/end`, `mode.enter/confirm/exit` (every wizard press with the setup
values), `safety.limit`, `safety.estop`, `settings.change` and `system.error` (uncaught
exceptions with traceback). `python log_setup.py --bundle` zips logs + config + calibration
for a bug report; `python sim_run.py --verify-log` checks the algorithm records. Output goes to the console and to
`lathe_rpi/logs/lathe.log`. Each record is one line, `event key=value ...`,
written as `log.debug(KV("event", k=v))` (`log_setup.KV`). Formatting only
happens if the level is enabled. Spaces in values become `_`. Read records
back with `log_setup.parse_kv(line) -> (event, {key: str})`.

To extract the trace from a log (one JSON object per record):
`python log_setup.py [logs/lathe.log] [event-prefix]`, for example
`python log_setup.py logs/lathe.log thread.sync`. From code:
`log_setup.iter_traces(lines, prefix)`. Per-step handwheel logs from
`core.motion` and `hal.rpi5` are skipped (they are much noisier). Note that
test runs also write to `logs/lathe.log`, so look at the timestamps or clear
the file before a hardware session.

| Event | When | Key fields → what to look for |
|---|---|---|
| `machine.geometry` | logging start | `z_steps_mm x_steps_mm z_factor x_factor max_step_hz`: the scale used to convert every count below |
| `calib.apply` | calibration applied or loaded | new steps/mm and factors; `persist=False` means loaded at start |
| `motion.fault` (WARNING) | any automatic stop | `mode reason z x estop lim_z lim_x`: where and why it stopped |
| `profile.plan` | points recorded / DOC changed | `stock retract floor doc fin passes pts=[[z,x],...]` |
| `profile.pass` | end of each pass | `level` (or `profile` for the finish) `x_lo depth_mm mm s feed feed_set`. Depth must step by ≤ DOC. `feed` well below `feed_set` means the HAL or Python is too slow |
| `radius.plan` | centre set / DOC changed | `type R ins rp doc stock_above centre radii=[...]` |
| `radius.pass` | end of each pass | `rp steps r_mid r_end end_mm=[z,x] feed feed_set`. `r_mid`/`r_end` ≠ `rp` means a path or scale bug |
| `thread.plan` | tip set | `size pitch od pitch_dia depth_nom_mm c391 tip total nap rpm_rec rpm_max cpr sched=[[infeed,offset],...]` |
| `thread.pass` | before each cut | `n of label rpm x infeed z_from offset len` |
| `thread.sync` | after each cut | `revs moved cpr max_lag lag_ms missed glitches start_lat_us rpm_lo rpm_hi s`. `glitches` = index pulses reported off their predicted time (bridged). `lag_ms` is the worst time Z was behind the spindle: on the Pi it should be ~1 ms or less; tens of ms means the step rate or the CPU can't keep up. `missed` > 0 means index pulses are being lost. A wide `rpm_lo..rpm_hi` means the spindle speed is unstable |
| `halfnut.feed` | end of each feed | `feed_set step period_us target moved s stop=lever/estop/limit/target/abort feed` |
| `ui.anim` | every 100 frames / when auto-disabled (WARNING) | `kind frames avg_ms max_ms` or `disabled=...`. Compare with `thread.sync lag_ms` at the same time |

Tests assert on these records through the `trace` fixture
(`tests/conftest.py`: `trace("thread.sync") -> [dict]`). If you add an
event, add an assertion so the trace can't silently drift from the code.

## How to verify a change

- Windows: `lathe_rpi\run_tests.bat` (about 25 s; extra arguments go to
  pytest, e.g. `run_tests.bat -k thread`). On the Pi or any OS:
  `cd lathe_rpi; python -m pytest tests/ -q --ignore=tests/test_ui_visual.py`.
  - `tests/test_sim_realism.py`: runs the modes on `SimInterface` (below)
    with the real `SpindleMonitor` and judges them through the trace.
  - `tests/test_work_model.py`: the live work view's model, fed coarse
    snapshots during real runs, must reproduce the sphere (√(R²−z²)), the
    profile and the thread depth/pitch.
  - `tests/test_mode_wizards.py`: drives each wizard through `confirm()` /
    `select_*()` like the touch screen, runs the background motion thread to
    completion, and aborts mid-run with EXIT.
  - Timing tests allow `HOST_STALL_MS` (25 ms) of desktop scheduler stall;
    real sync bugs lag a whole revolution (100 ms at 600 rpm).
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

## Simulated machine (`hal/sim_interface.py`)

`SimInterface` is a drop-in `MockInterface` with real-world costs:
`step_us` per step (blocks the caller, like the Pi 5 HAL), backlash per axis
(`physical[axis]` is where the carriage really is), limit switches at
physical positions (`limits={("X", "+"): counts}`), and
`start_spindle(rpm, jitter_us, rpm_noise, drop_every)`, which drives the real
`SpindleMonitor` callback. Its waits yield the GIL (`sleep(0)`) like the real
HAL; a pure busy-spin delayed other threads' timestamps by about 5 ms.

The tests can't model servo following error, cutting forces or the Pi CPU.
For those, run the suite and the benchmark **on the Pi**, then compare the
hardware trace (`lag_ms`, `feed`) and measured parts.

## Simulator with verification (`sim/`, `sim_run.py`)

Runs whole jobs on the real HMI (`MainWindow`) with `RecordingSim` motors and
spindle and a scripted operator that presses the wizard buttons and turns the
handwheels (so the follower moves the motors). Then it checks the result.

- `python sim_run.py` all jobs live (HMI + "MbW Simulator" console window);
  `--job thread_m10 thread_unc profile sphere cove`, `--headless`, `--fast`
  (40 kHz), `--backlash N`, `--ui-stall MS` (UI thread holds the GIL MS every
  0.25 s), `--csv` (tool path per job), `--close S`. Exit code 0 = all PASS.
  Logs, `*_report.txt` and `*_report.json` go to `lathe_rpi/logs/sim/`.
- `python sim_run.py --verify-log logs/lathe.log` runs only the **log**
  checks on a log from the real machine (needs `LATHE_DEBUG_HAL=1`).
- **Path checks** (`sim/verify.py`, physical carriage positions vs the true
  spindle angle): thread pitch (regression of Z on revolutions), every pass
  in the same groove (phase spread), following error, infeed X per pass,
  final depth from the C391 touch, chip area law (0.3, 0.7, 1, 1 …), flank
  angle 27.5°, run-out to Z end; profile gouge, rough levels / DOC / finish
  allowance, finish pass vs polyline, diameters at the points, feed;
  arc radius per pass, end points, finished R, never inside the ball /
  beyond the cove, feed.
- **Log checks** recompute each plan from first principles (passes, depth
  formula, C391 depth, degressive schedule, flank offsets) and check every
  pass/sync record (x = tip + infeed, moved = len, missed pulses, `lag_ms`
  ≤ 20, spindle steady; profile pass depths; arc `r_mid/r_end`; feeds;
  any `motion.fault` fails).
- Results on this desktop (10 kHz, Nov 2026): all 5 jobs, 92/92 checks
  PASS. Groove spread ~0.001 mm, pitch within 0.05%, following error
  ~0.006 mm (p95), feed 100%, arcs within 0.0035 mm. `--backlash 3` fails
  path checks while all log checks pass (the log can't see lost motion).
  `--ui-stall 10` passes; `--ui-stall 40` fails on following error/lag:
  a UI thread blocking the GIL ≥ ~20 ms freezes Z mid-cut. Keep heavy UI
  work off the GIL during threading on the Pi.
- `tests/test_simulator.py`: short jobs pass, and sabotage (pitch ×1.02,
  finish 20 counts deep, backlash, tampered log) is detected.

## Live work view (`ui/work_model.py`, `ui/work_view.py`)

- **What it draws:** the part being turned as a shaded cylinder silhouette
  in the empty area of the thread, profile and radius screens.
  - Profile and radius: the part is carved from the tool positions (a
    400-bin envelope; for radius mode the insert circle is subtracted).
  - Threading: drawn analytically as a 60° thread at the real pitch and the
    depth reached so far. The helix rotates with the spindle RPM.
  - Also drawn: the finished outline (dashed), the tool, the chuck, a Z
    ruler in mm, flat diameters (profile), radius leader (sphere) and the
    thread length bracket.
  - **Data panel** on the right: label/value rows from `WorkModel.hud()`
    (job data white, progress cyan, tool Z/Ø amber). No grey text anywhere
    in the mode screens.
- **Data source:** `WorkModel` is Qt-free and tested. It polls
  `MachineState` from the UI thread at `cfg.ANIMATION_FPS`. It only carves
  while `auto_motion` is set, and it only interpolates between snapshots
  inside the stock, so retract chords don't cut.
- **Config:** `cfg.ANIMATION_ENABLED = False` means the view is never
  created: `ui/work_view_slot.add_work_view()` adds a plain stretch and
  `ui.work_view` / `ui.work_model` are not even imported (zero CPU and RAM).
  When enabled, tapping the view pauses all views: the timer stops and the
  cached image is released.
- **Self-protection:** 3 consecutive frames over `ANIMATION_MAX_FRAME_MS`
  during motion pause all views (`ui.anim disabled=...`). This only acts
  where frames are timed as CPU time (`thread_time`, Linux/Pi). On Windows,
  wall time includes GIL waits, so there frame stats are only logged (it was
  falsely pausing the profile demo).
- **Tests:** `tests/test_work_view.py` renders the real widget offscreen
  (`QT_QPA_PLATFORM=offscreen`; simple Qt tests work in pytest, unlike
  `test_ui_visual.py`). It checks that a disabled config creates and imports
  nothing (in a subprocess), pause/resume and the timer lifecycle, sphere
  pixels (ball drawn, cut-away corner empty), that the thread helix moves
  with the spindle phase, and auto-pause on slow CPU frames only.
  `tests/test_work_model.py` checks the geometry and every data panel value.
- **Benchmark:** `python demo.py --bench` runs threading passes on
  `SimInterface` with the view off and on (alternating, several rounds) and
  prints KEEP or DISABLE. On this Windows desktop it measured +0.6 ms median
  sync lag and 1.5 ms average frames (KEEP). **Run it on the Pi**: that is the
  number that decides.
- **Demo:** `python demo.py --job thread|sphere|profile [--shot DIR]` runs a
  real job on `SimInterface` in the full HMI.

## Still open

- Nothing has been run on the real Pi and servos.
- The Z step-rate ceiling (`MAX_STEP_RATE_HZ`, assumed 10 kHz) limits
  threading RPM, for example to about 568 RPM for M10×1.5. The Pi 5 HAL makes
  two `sleep(50 µs)` calls per step, and Linux sleep overshoot could make
  that closer to 5 kHz. Measure it, or use hardware-timed pulses.
- With `DEBUG_HAL = True` the Pi 5 HAL logs every step batch. That costs
  motion timing; turn it off for production cuts.
- In the full HMI on Windows, thread-sync `lag_ms` reached 16–90 ms (GIL
  contention between the UI, the 500 µs motion poll and the spindle
  thread). It is not caused by the work view (benchmark: +0.6 ms). Check it
  on the Pi.
- Profile corner offsets, the radius face/diameter workflow, diameter mode,
  backlash compensation and handwheel velocity banding (`motion_controller`
  TEMPORARY block) are not done.
