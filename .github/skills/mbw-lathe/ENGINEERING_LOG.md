# MbW Lathe – Engineering Log (bookkeeping)

**Purpose:** a running record of every behavioural / calibration change made to
`lathe_rpi/`, so a new chat (human or agent) knows what was done, why, what the
current state is, and what is still unverified.
**Rule:** append a new entry (newest at the TOP of "Change history") for every
change to calibration, motion, half-nut, HAL timing, or settings. Never delete
old entries; mark them *reverted* instead. Record real measurements in the
"Calibration data" section exactly as the operator reported them.

Git branch: `cnc_lathe` (backup of the pre-revert state: `cnc_lathe_backup`).
Pushing to GitHub needs credentials that this machine did not have.

---

## Current state (keep this section up to date)

| Item | Value | Notes |
|---|---|---|
| Z handwheel travel | `Z_HANDWHEEL = 0.600 in` | target |
| X handwheel travel | `X_HANDWHEEL = 0.100 in` | target |
| Encoder counts/rev | `X = 125`, `Z = 200` | **measured** from `CALIB seg` (124–125 / 199–200) |
| Steps/mm override | `X_STEPS_PER_MM_CAL = 183.3`, `Z_STEPS_PER_MM_CAL = 665.4` | X from 11-22 15:24 data. Z tuned 11-22 15:56 (real 0.619 vs DRO 0.5969 at 690); **Z− not yet verified**. (11-27: operator accidentally edited it to 220.4; reverted.) |
| Resulting jog | X 3.72 steps/count (466/rev), Z 50.7 steps/count (10,141/rev) | should give 0.100 / 0.600 in per rev at jog 1.0× – **verify on machine** |
| Jog sliders | X and Z **same**: `JOG_RATIO_MIN/MAX/DEFAULT = 1.0 / 4.0 / 1.0` | persisted in `user_settings.json` |
| Motor | **both axes 800 steps/rev** (`X_/Z_MTR_CNT_PER_REV = 800`, ClearPath StepsPerRev) | Z drive MSP limits: 13,333 sps, 66,667 sps², 50-step tracking (see MSP section) |
| Jog algorithm | X and Z share `_jog_axis` (whole steps per count, backlog `JOG_MAX_BACKLOG_COUNTS = 15`). Z on Pi 5 uses hardware-timed `_jog_z_hardware`: rate = owed / `JOG_SMOOTH_S` (0.10 s), ≤ `MAX_STEP_RATE_SPS` (10,000), ≤ `STEP_ACCEL_SPS2` (30,000) | X unchanged in behaviour |
| Z reversal deadband | `0.0` | code kept |
| Half-nut | active-low + inverted (engaged = switch open), Z+/Z- selector in UI | hardware-timed pulses on Pi 5 |
| Debug | `DEBUG_HAL=True`, `DEBUG_STEP_LOG=False`, `CALIB_TRACE=True` | `DEBUG_HAL` adds timing jitter; turn off for normal use |

**Root cause found (2026-11-22):** the earlier Z vibration happened because the
temporary calibration sent ~50 steps per encoder count as 25 kHz bursts and the
Z motor **lost most of those steps** (3902 steps moved only 0.230 in = 668
steps/mm, but 319 steps at a slow rate moved 0.12 in = ~106 steps/mm). Never
derive steps/mm from a run where steps may have been dropped; keep jog step
density low (now ~8 steps/count).
**CORRECTION (11-22 15:40):** Z is NOT losing steps. Data at 1×/3× all give ≈690 steps/mm (the 15:13 '105' run was an outlier). Z just needs ~53 steps/count; the vibration at 4× came from firing each count's steps as a burst (start/stop ~35×/s). Fixed with the smooth follower.
**lgpio finding:** queued `tx_pulse` entries shorter than ~10 ms cause ~20 ms pauses between entries (measured). Use ≥10 ms segments (jog and half-nut).
**Superseded – Z problem (11-22 15:24):** at 8 steps/count Z moved only 0.083–0.093 in/rev (DRO 0.600). Real Z travel/rev was ~0.09–0.12 in for 319, 1601 AND 3902 steps/rev, i.e. nearly independent of commanded steps; user confirmed **only the motors move the axes** (no mechanical handwheel link). So the Z motor loses most steps in fast bursts (≈84 % lost vs 106 steps/mm; 1–2 step bursts worked). Z steps/mm is NOT yet known reliably.
**Next:** re-test Z with pacing on; if real/DRO still ≠ 1, run `test/calibration_tool.py --axis z` (motor-only, slow steps) and check ClearPath MSP velocity/accel limits and step-input settings.
**Awaiting:** machine verification of the new calibration (1 rev should read
0.600 Z / 0.100 X on both the dial and the DRO). Z +/- differ ~12 % (backlash or
lost steps?) – re-measure with `test/calibration_tool.py` motor test.

---

## How to collect calibration data (operator procedure)

1. Run the app normally (`python main.py`). Calibration trace is on by default.
2. Press **ZERO X** (or **ZERO Z**). Put a dial indicator on the slide, zero it.
3. Turn that handwheel **exactly 1 revolution** one direction, stop, wait ~1 s.
4. Write down: the dial reading (real movement) and the DRO value shown on the UI.
5. Press ZERO again, repeat for the other direction, then the other axis.
6. Tell the agent the readings + approximate time of each run. The agent reads
   `logs/calib_trace.log` (or `grep CALIB logs/lathe.log`):
   - `CALIB config` – all calibration constants at start-up.
   - `CALIB seg axis=X dir=+ d_enc=… revs_by_enc=… d_steps=… steps_per_enc=…
     dro_shown=… dro_moved_mm=…` – one line per movement.
   - `CALIB zero axis=X dro_before=…` – each ZERO press.
7. For a full guided session use `python test/calibration_tool.py` (app closed);
   it writes `logs/calibration_<time>.log`; `--summarize <file>` prints results
   and suggested `config.py` values.

How the numbers relate:
`motor_steps = enc_counts × (jog ratio) / COUNT_ADJ_INV`, where
`COUNT_ADJ_INV = 1 / ((HANDWHEEL/ENC_CNT_PER_REV) / (PITCH/MTR_CNT_PER_REV))`;
the DRO = `motor_steps × PITCH / MTR_CNT_PER_REV`. So **encoder counts per rev**
(`revs_by_enc` should be 1.000 for one turn) and **real mm per motor step**
(`PITCH/MTR_CNT_PER_REV`, override with `*_STEPS_PER_MM_CAL`) are the two numbers
to calibrate. Real travel per handwheel rev is set by `*_HANDWHEEL`.

---

## Calibration data (operator measurements – append, never overwrite)

Targets: **Z 1 rev = 0.600 in, X 1 rev = 0.100 in.**

| Date | Config at the time | Axis/dir | UI DRO per rev | Dial (real) per rev | Encoder counts (from log) |
|---|---|---|---|---|---|
| 11-22 13:05 | X 125 cnt/rev, jog X=8.0 | X− / X+ | −0.0499 / +0.0499 | – | −125 / +124 |
| 11-22 13:31 | X 125, Z 125, 1×, HANDWHEEL 0.1/0.6 in | X+ | 0.0992 | 0.193 | ~125 |
| | | X− | 0.0999 | 0.210 | ~125 |
| | | Z+ | 0.9550 | 0.206 | ~199 |
| | | Z− | 0.9550 | 0.223 | ~199 |
| 11-22 14:21 | X 125, Z 125 (before changing Z) | X+ / X− | 0.0991 / −0.1000 | 0.208 / 0.211 | 124–125 |
| | | Z+ / Z− | 0.9646 / −0.9599 | 0.230 / 0.236 | 198–200 |

| 11-22 15:13 | **original** config (2000 cnt, 1.6 steps/cnt Z, 0.4 X), jog 1.0 | Z+ 1 rev | +0.0782 | 0.120 | +200, 319 steps |
| | | Z− 1 rev | −0.0782 | 0.110 | −199, 317 steps |
| | | Z+ 2 rev | +0.1575 | 0.260 | +400, 638 steps |
| | | Z− 2 rev | −0.1575 | 0.230 | −400, 638 steps |
| | | X+ 1 rev | +0.0048 | 0.010 | +125, 50 steps |
| | | X+ 2 rev | +0.0097 | 0.020 | +250, 99 steps |
| | | X− 1 rev | −0.0048 | 0.010 | −125, 50 steps |
| | | X− 2 rev | −0.0097 | 0.020 | −250, 99 steps |
| 11-22 15:24 | X 193 steps/mm, Z 106 | X+ 1/2 rev | 0.0991 / 0.1991 | 0.104 / 0.209 | 125/rev, 486 steps/rev |
| | | X− 1/2 rev | −0.0989 / −0.1989 | 0.104 / 0.210 | 125/rev |
| | | Z+ 1/2 rev | 0.5969 / 1.1974 | 0.093 / 0.187 | 199/rev, 1601 steps |
| | | Z− 1/2 rev | −0.6002 / −1.1971 | 0.083 / 0.174 | 199/rev |
| 11-22 15:35 | Z 106, jog 3× | Z− 1 rev | −1.7995 | 0.274 | 200, 4774 steps |
| 11-22 15:56 | Z 690, jog 1×, smooth | Z+ 1 rev | 0.5969 | 0.619 | 199, ~10,410 steps |

(Dial resolution on X was 0.010 in ⇒ ±5 % on X; "2 rev" = two consecutive 1-rev turns without re-zeroing.)

Conclusions so far (derived, **not yet verified with the calibration tool**):
- **Superseded:** the 14:21 rows' implied Z steps/mm (≈661) was wrong – steps were being lost.
- X encoder ≈ 125 counts/rev; Z encoder ≈ 199–200 counts/rev (Z DRO was 1.6× high at 125).
- Real/DRO ≈ 2.0× on X and ≈ 0.24× on Z ⇒ implied real steps/mm ≈ **190** (X) and
  ≈ **661** (Z) versus the config's 400 and 160. Unclear whether the cause is the
  ClearPath motor step setting, pulley/screw ratio, or both – needs
  `test/calibration_tool.py` open-loop motor test.
- + vs − differ by ~0.017 in on both axes (possible backlash).

---

## Z ClearPath drive settings (from `Z Motor..xml`, ClearPath-MSP V2.0.23 export, 2026-11-27)

File: `/home/cnc/CNC_Project/Z Motor..xml` (untracked; 500 KB). Drive `CPM-SDSK-2331S-RLN-2-0-D`.
- Mode: **Step + Direction**, Direction Flip OFF, Input Filter Normal, `StepsPerRev = 800`
  (matches `Z_MTR_CNT_PER_REV`), max step input rate 700 kHz, encoder 12,800 cnts/rev
  (**16 encoder counts per step**).
- `VelLim` 213,333 cnts/s = **13,333 steps/s (1000 rpm)**; `AccLim` 1,066,676 cnts/s² =
  **66,667 steps/s²**; `TrkErrLim` 800 cnts = **50 steps (22.5°)** following error limit.
- Current: `RMSlim` 4 A, `TrqLim` 20 A, `Imax` 20 A, move-done foldback 1 A / 200 ms, `PosnFollowInFilt` 10 ms.
- `AlertAccum` (accumulated alerts) has **Critical Tracking**, **Critical RMS**, Bus Low, Link Watchdog,
  User Stop set → the drive has, at some point, been asked to move faster than it could follow / drawn high RMS current.
- Insight: the old unpaced jog bursts (20 µs + 20 µs pulses = **25,000 steps/s = 187 % of VelLim**, 24–32 steps
  per encoder count vs a 50-step tracking limit) exceeded the drive's speed limit → following error → vibration / lost steps.
  The smooth follower (≤ 12,000 sps, ≤ 60,000 sps² = 90 % of limits) is inside the envelope.
- If Z still buzzes at speed: raise `TrkErrLim` in MSP (e.g. 3200 cnts = 200 steps) or lower the jog/feed rates.
  Do not change MSP motor settings without recording it here.

### X drive (`XMOTOR..xml`, added 2026-11-27) vs Z drive
- Same part number (CPM-SDSK-2331S-RLN-2-0-D), Step+Direction, StepsPerRev 800, **identical** VelLim / AccLim /
  TrkErrLim / input settings → motion limits are the same for X and Z; software limits are shared.
- Only the **tuning** differs: Z has higher integral gains (`Ki-out` 14,141 vs X 8,230; `Ki-zero` 9,355 vs 4,538;
  `Kp-out` 59,545 vs 54,942), jerk feed-forward `Kfj` 6,522 (X: 0), `Kfv` 95 (X: 348), `CfgTune` 0x21 (X: 0x100821).
  X runs smoothly, Z vibrates → **open lead:** Z's higher Ki / jerk FF may cause hunting at standstill; try re-running
  AutoTune on Z in MSP (or compare with X's gains). Do not change MSP without recording it here.

## Change history (newest first)

### 2026-11-27 12:40 – Simplify: X and Z share one parameter set and one jog routine
- Operator: Z vibrates too much; make X/Z the same, drop extra Z parameters; Z = 800 steps/rev, 1 handwheel rev = 0.6 in.
- **Removed** (config + code + tests): `Z_DRV_*`, `Z_DRIVE_*`, `JOG_Z_*` (pacing, smooth flags, lookahead/segment,
  backlog), `JOG_PACE_RESTART_S`, `JOG_MIN_BACKLOG_COUNTS`, `JOG_*_REVERSAL_DEADBAND_COUNTS`, `JOG_MAX_BACKLOG_STEPS`,
  separate `JOG_X_/JOG_Z_RATIO_MAX/DEFAULT` (now `JOG_RATIO_MIN/MAX/DEFAULT`, both 1–4×), `_pace_z_step`, per-axis
  duplicated jog code (now `_jog_axis('x'|'z')`).
- **Kept / new shared params:** `JOG_RATIO_*`, `JOG_MAX_BACKLOG_COUNTS = 15`, and for Z's hardware-timed path
  `JOG_SMOOTH_S = 0.10`, `MAX_STEP_RATE_SPS = 10000`, `STEP_ACCEL_SPS2 = 30000`. `FEED_RATE_MAX_MM` clamped so the
  half-nut never needs more than `MAX_STEP_RATE_SPS` (→ 902 mm/min = **35.5 IPM** max feed at 665.4 steps/mm).
  `Z_MTR_CNT_PER_REV = 800` (= MSP StepsPerRev), `Z_STEPS_PER_MM_CAL = 665.4` → 10,141 steps/rev = 0.6000 in.
- **Why Z vibrated (analysis):** Z needs 50.7 steps/count (X 3.7). The old follower used a 30 ms catch-up, so each
  encoder count produced a short burst then a stop (start/stop ~20–40×/s), and it allowed up to 60,000 sps²/12,000 sps
  against a drive that trips at a 50-step following error. Now the rate tracks a 100 ms catch-up (continuous
  motion) with a 30,000 sps² limit (45 % of AccLim) and 10,000 sps cap (75 % of VelLim).
- **Measured on the Pi 5 pulse hardware (spare pins, simulated handwheel):** steps exact; commanded rate steady
  (ripple 0.0–1.4 % at ≥ 0.5 rev/s, 4–13 % at 0.1–0.2 rev/s), step-to-step change ≤ 300 sps / 10 ms, no gaps > 12 ms.
  Trade-off: motor keeps moving ~0.15–0.4 s after the handwheel stops (≤ 15 counts ≈ 0.76 mm owed). Tune `JOG_SMOOTH_S`
  (0.06 → 19 % ripple at 0.1 rev/s, stops in 0.11 s; 0.2 → 8 % ripple, 0.8 s).
- Not verified on the machine. Z−, jog 2–4× and half-nut feed still need a real test.

### 2026-11-27 11:15 – Config tied to the Z drive settings; 220.4 reverted
- Operator confirmed `Z_STEPS_PER_MM_CAL = 220.4` was an **accidental edit** → restored **665.4**.
- `config.py`: raw MSP values stored as `Z_DRV_STEPS_PER_REV/ENC_CNTS_PER_REV/VEL_LIM_CNTS/ACC_LIM_CNTS/TRK_ERR_LIM_CNTS`;
  `Z_MTR_CNT_PER_REV = Z_DRV_STEPS_PER_REV`; `Z_DRIVE_MAX_SPS`, `Z_DRIVE_MAX_ACCEL_SPS2`,
  `Z_DRIVE_TRACK_LIMIT_STEPS` are derived (13,333 / 66,667 / 50) so software and drive cannot drift apart.
  If the drive is reconfigured in MSP: re-export the XML, update the `Z_DRV_*` lines, and add an entry here.
- Resulting Z: 1.50 µm/step, 50.7 steps/count, 10,141 steps/rev; jog ≤ 12,000 sps (1.18 rev/s at 1×);
  max feed 1082 mm/min (42.6 IPM = 12,000 sps = 90 % of VelLim); half-nut ramp 6,654 sps² (10 % of AccLim).

### 2026-11-27 – Align tuning to the Z drive limits
- Added `Z_DRIVE_MAX_SPS=13333`, `Z_DRIVE_MAX_ACCEL_SPS2=66667`, `Z_DRIVE_TRACK_LIMIT_STEPS=50`,
  `Z_DRIVE_MARGIN=0.90` in `config.py` and clamp `JOG_Z_SMOOTH_MAX_SPS`, `JOG_Z_SMOOTH_ACCEL`
  and `FEED_RATE_MAX_MM` to 90 % of them (guard-rail; no effect at 220.4 steps/mm; at 665.4
  steps/mm it would cap the half-nut at 42.6 IPM instead of 50). Test: `TestZDriveLimits`.
- Found uncommitted operator edit `Z_STEPS_PER_MM_CAL 665.4 → 220.4` (accidental; reverted in the next entry).

### 2026-11-22 15:56 – Z fine tune
- Data: Z+ 1 rev at 1× (smooth jog): real 0.619 in, DRO 0.5969 (trace: 199 counts, ~10,410 steps).
- `Z_STEPS_PER_MM_CAL` 690 → **665.4** (= 690 × 0.5969 / 0.619). Expected 1 rev = 0.600 in real and on DRO.

### 2026-11-22 15:45 – Z calibration corrected + smooth Z jog + lgpio hole fix
- Data: jog Z 3×, 1 rev Z−: DRO −1.7995, real 0.274 in; trace 200 counts / 4774 steps
  (24 steps/count = no software loss) → 686 steps/mm. With earlier runs → `Z_STEPS_PER_MM_CAL = 690`.
  4× made Z vibrate (32-step bursts per count).
- `core/motion_controller.py`: `_process_z_smooth` – rate follows owed steps
  (owed / `JOG_Z_FOLLOW_S`), accel-limited, reverses only when the train is idle,
  backlog cap, yields to half-nut (`state.halfnut_feeding`), aborts on limit.
- Found lgpio pauses ~20 ms between short (<10 ms) queue entries → jog and half-nut
  segments now 10 ms, lookahead 25 ms. Spare-pin check: jog 40/150 counts/s → 2122/8086
  sps, no holes; half-nut 50 IPM (now 14.6k sps) p99 106 µs, no holes.
- Expected now: Z 1 rev at 1× = 0.600 in (≈2.2× faster than the old 3×). **Verify.**

### 2026-11-22 15:30 – X fixed, Z pacing re-enabled
- Data (dial vs DRO, CALIB seg confirmed 125 enc/rev X, 200 Z, steps = enc × 3.89 X / 8.04 Z):
  X+ 1/2 rev real 0.104/0.209 vs DRO 0.0991/0.1991; X− 0.104/0.210 vs 0.0989/0.1989
  (real/DRO 1.05) → `X_STEPS_PER_MM_CAL` 193 → **183.3**.
  Z+ 1/2 rev real 0.093/0.187 vs DRO 0.5969/1.1974; Z− 0.083/0.174 vs 0.6002/1.1971
  (real/DRO ≈ 0.15) → Z cannot be fixed by scaling; steps are being lost.
- Config: `X_STEPS_PER_MM_CAL=183.3`; Z pacing on (800/3000 sps, accel 20000);
  `JOG_MIN_BACKLOG_COUNTS=25` so the pacing ramp isn't truncated.

### 2026-11-22 15:15 – Calibration from measured data (applied)
- Input: operator dial readings + `CALIB seg` lines (see data table below).
  Encoder: X 125, Z 200 counts/rev (consistent across all runs, 1 and 2 rev).
  steps/mm = logged motor steps / dial travel: X 195–197 (earlier run 190) → **193**;
  Z 97–114 (mean 106) → **106**.
- Config: `X_/Z_ENC_CNT_PER_REV`, `X_/Z_HANDWHEEL` (0.1 / 0.6 in), `X_/Z_STEPS_PER_MM_CAL`.
  Z pacing/deadband left off (step density is now only ~8/count).
- Predicted (not yet verified): 1 rev → 0.100 in X, 0.600 in Z on dial and DRO.
- Half-nut max feed now ≈ 2244 steps/s on Z (was 14000 in the failed attempt).

### 2026-11-22 – Calibration trace logging  *(this entry)*
- Added `core/calib_log.py` (`CALIB config / seg / zero` lines), hooked into
  `MotionController` (per-loop tick) and the ZERO X/Z handlers in
  `ui/screens/main_screen.py`. Config: `CALIB_TRACE`, `CALIB_TRACE_FILE`
  (`logs/calib_trace.log`), `CALIB_IDLE_S`. Tests: `TestCalibTrace`.
- Added this log and agent instructions (`SKILL.md`, `.github/copilot-instructions.md`).

### 2026-11-22 – REVERTED temporary calibration (commit `ac96f81`)
- Reason: after the temporary values Z vibrated and did not move.
- Restored: `Z_HANDWHEEL=20`, `X_HANDWHEEL=2`, both `ENC_CNT_PER_REV=2000`,
  `*_STEPS_PER_MM_CAL=None`, Z pacing off, Z deadband 0, `JOG_MIN_BACKLOG_COUNTS=0`.
  Deleted `user_settings.json`. Code kept; tests now follow the config.
- The reverted values live in branch `cnc_lathe_backup` (`Z_ENC=200`,
  `X_ENC=125`, `Z_STEPS_PER_MM_CAL=660.7`, `X_STEPS_PER_MM_CAL=190.1`,
  `Z_HANDWHEEL=0.600 in`, `X_HANDWHEEL=0.100 in`).

### 2026-11-22 – Z jog pacing attempt (reverted values, code kept)
- Added `_pace_z_step` ramp (`JOG_Z_START_RATE_SPS/MAX/ACCEL`, `JOG_PACE_RESTART_S`).
  Bug fixed during testing: ramp did not accelerate (measured dt before the wait).
- Did **not** fix the vibration on hardware (user report).

### 2026-11-22 – Temporary measurement-based calibration (reverted)
- Set encoder counts from the log (X 125, Z 200) and steps/mm from dial readings
  (X 190.1, Z 660.7). Verified arithmetic only; Z then buzzed (≈50 steps/count).

### 2026-11-22 – Guided calibration tool
- `test/calibration_tool.py`: step-by-step console tool (handwheel / motor /
  backlash tests, dial-indicator answers, writes `logs/calibration_*.log`,
  prints suggested config). Rewritten for non-software users; console debug
  logging is suppressed while it runs. **NOTE:** the file was repeatedly found
  deleted from the working folder by something outside the agent; restore with
  `git checkout -- lathe_rpi/test/calibration_tool.py`.
- Added `X_/Z_STEPS_PER_MM_CAL` hooks in `config.py`.

### 2026-11-22 – Calibration attempt #1 (partly superseded)
- `Z_HANDWHEEL=0.600 in`, `X_HANDWHEEL=0.100 in`; X/Z encoder counts set to 125;
  jog defaults 1.0. Finding: X DRO ≈ right, real motion 2× – so the DRO/real
  mismatch is in motor-step → mm, not the encoder.

### 2026-11-22 – Half-nut direction selector
- Z+/Z- toggle in UI (`state.halfnut_dir`); per-direction limit and Z-stop;
  `z_train_queue(count, period_us, forward)` in HAL.

### 2026-11-22 – Half-nut buzzing at high feed → hardware-timed pulses
- Python-timed steps were disturbed by GIL stalls. Pi 5 HAL now queues pulses
  with `lgpio.tx_pulse` (look-ahead 8 ms); software path kept for mock/pigpio.
- Half-nut engaged/released flipped (`HALFNUT_INVERT=True`); feed only arms
  after the lever has been seen released. Labels made white / larger.

### 2026-11-21 – Half-nut feed
- Fixed feed delay formula (delay was 0: ran flat out regardless of pot).
- Ramped start, single steps, DRO updates during feed.
- Switch wiring: `HALFNUT_ACTIVE_LOW` (switch to GND). Half-nut indicator tile in UI.
- Limit tiles enlarged/filled. X+ limit seen HIGH on GPIO8 = real hardware
  (open/missing wire), not software.

### 2026-11-21 – Handwheel jog speed
- Pot only controls feed rate (half-nut / profile / radius), **not** handwheel jog.
- Added per-axis jog ratio sliders (JOG X / JOG Z), persisted in
  `user_settings.json` (`core/settings_store.py`); separate X/Z limits because Z
  needs ~4× more steps per count.
- Step generator was the real speed limit (`time.sleep` ≈110 µs): now busy-wait
  pulses (`STEP_PULSE_US/STEP_GAP_US`), DIR only on change, step logging off,
  backlog cap `JOG_MAX_BACKLOG_STEPS` so the motor stops when the wheel stops.

---

## Gotchas for agents

- Repo files use **CRLF** line endings; preserve them (a Python rewrite that
  writes LF produces a huge diff).
- Tests: `cd lathe_rpi && QT_QPA_PLATFORM=offscreen env/bin/python -m pytest tests -q`
  (use the `env/` venv). Two tests used to fail only because `LIMITS_ENABLED=False`
  was set for the bench; currently all pass.
- Pi 5 GPIO tests: never drive motor pins; use spare pins (GPIO 18/15) for timing experiments.
- Debug logging (`DEBUG_HAL=True`) floods the console/log and adds jitter.
