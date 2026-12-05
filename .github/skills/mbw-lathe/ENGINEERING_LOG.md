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
| Encoder counts/rev | `X = 125`, `Z = 200` | measured (Z: 198 on 12-05) |
| Steps/mm override | `X_STEPS_PER_MM_CAL = 183.3`, `Z_STEPS_PER_MM_CAL = 168.0` | X verified 11-25. **Z VERIFIED 12-05 10:43: one full turn, display 0.5966 in, dial 0.5968 in (2,532 steps = 167.0 steps/mm).** 168.0 is an operator edit of my 166.0 (within 0.6 %) |
| Resulting jog | X 3.7 steps/count (466/rev), Z 12.8 steps/count (2,560/rev) | |
| Jog sliders | X and Z **same**: `JOG_RATIO_MIN/MAX/DEFAULT = 1.0 / 4.0 / 1.0` | persisted in `user_settings.json` |
| Motor | **both axes 800 steps/rev** (`X_/Z_MTR_CNT_PER_REV = 800`, ClearPath StepsPerRev) | Z drive MSP limits: 13,333 sps, 66,667 sps², 50-step tracking (see MSP section) |
| Jog algorithm | **X and Z identical** (11-27→12-05): both use `_jog_hardware(ax)` – hardware-timed lgpio pulse train, rate = min(owed / `JOG_SMOOTH_S` 0.10 s, stopping-distance limit, `MAX_STEP_RATE_SPS` 8000), accel ≤ `STEP_ACCEL_SPS2` 20000, 10 ms segments, 50 ms look-ahead, backlog `JOG_MAX_BACKLOG_REVS` = 1 turn, same pulse width `STEP_PULSE_US` 20 µs. Software `_jog_axis` is only the fallback for HALs without pulse trains (mock/pigpio) | |
| Z reversal deadband | `0.0` | code kept |
| Half-nut | active-low + inverted (engaged = switch open), Z+/Z- selector in UI | hardware-timed pulses on Pi 5 |
| Limits | `LimitGuard` hard stop on all motion paths (X and Z); blocks direction of travel, back-off allowed; `LIMIT_RELEASE_S = 0.10` | added 11-27, not yet machine-tested |
| Debug | `DEBUG_HAL=False`, `LOG_LEVEL=INFO`, `DEBUG_STEP_LOG=False`, `CALIB_TRACE=True` | diagnostics = `CALIB seg` + `VIB seg` lines in `logs/calib_trace.log` |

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

### 2026-12-05 11:30 – Z calibration verified  *(not committed; no tests run)*
- Complete 1 rev, ZERO first: display 0.5966 in, dial 0.5968 in; trace: 2,532 steps, ~12.7 steps/count → 167.0 steps/mm. Agrees with turns #4/#5 (166.4, 166.1) and with the mechanical 160 within 4 %.
- Config (`Z_STEPS_PER_MM_CAL` 168.0, operator edit) left unchanged. Earlier 118–135 steps/mm turns were not reproduced → dial/zero artefacts, not lost steps (see 11:15 entry).
- Remaining to verify: Z in the − direction repeats (this turn was −), jog 2–4×, half-nut feed rate at 50 IPM (≈ 2,800 steps/s now), and X/Z shared follower feel on the machine.

### 2026-12-05 11:15 – Z turn #5 (dial 0.49) agrees with #4 → 166 steps/mm  *(not committed; no tests run)*
- Operator cleared the logs (10:32), so `logs/*.log` start at 10:32. Turn #5 (10:33, 2,067 steps, display 0.6001 in, dial 0.49 in) = **166.1 steps/mm**; turn #4 (10:27) = 166.4 steps/mm – agree within 0.2 %.
- This is within 4 % of the mechanical value (5 mm lead ÷ 800 steps/rev, 28:28 pulleys = **160 steps/mm**, 6.25 µm/step). The earlier turns (118–135 steps/mm, 7.4–8.5 µm/step) would exceed
  the mechanical distance per step, which the carriage cannot do → they are suspect (dial reading / indicator setup / zero), not evidence of lost steps. **This supersedes the 11:00 "Z loses steps" entry**
  unless the next turns drift again.
- `Z_STEPS_PER_MM_CAL` 136.0 → **166.0** → 12.6 steps/count, 2,530 steps/rev, predicted 0.600 in/rev. Next: 2–3 more turns in both directions; if they stay at 160–170, set 160 (mechanical) or keep 166.

### 2026-12-05 11:00 – Z turn #4 (dial 0.503) – scatter growing; calibration set to mean 136  *(not committed; no tests run)*
- Operator had hand-edited `Z_STEPS_PER_MM_CAL` 125.5 → 140. Turn #4 (ZERO 10:27:18, 2,126 steps at 10.6 steps/count): display 0.6001, dial **0.503** → 166.4 steps/mm.
- All one-turn runs, same direction, config-independent (commanded steps vs dial): 2,404→0.767 (123.4, 8.10 µm/step) · 1,862→0.621 (118.0, 8.47) · 1,835→0.534 (135.3, 7.39) · 2,126→0.503 (166.4, 6.01).
  Mean 135.8; real distance per step has fallen 26 % in 20 min (10:07→10:27) with nothing changed in the algorithm.
- Physics: the carriage cannot move MORE than the commanded steps, so the largest µm/step ever seen (≈10 µm, 97–105 steps/mm, 11-22 single-step, ~50–90 sps) is the best estimate of the true
  value and every smaller reading is lost steps. Lost fraction vs step rate: ~45–90 sps ≈ 0 %, 270–450 sps ≈ 15–35 %, ≥ 1000 sps ≈ 85 %. A mechanical slip (coupling/set-screw/belt) or drive trip
  (Critical Tracking, TrkErrLim 50 steps; Critical RMS alerts) both fit; a pure calibration error does not. Set `Z_STEPS_PER_MM_CAL = 136.0` (mean) only as a stopgap.
- Do before more calibration: (1) mark the Z motor shaft and the screw/pinion; command 800 steps – does the shaft make exactly 1 rev and the carriage move the matching distance?
  (2) check coupling/belt set screws and carriage gib/lead-screw binding; (3) MSP: watch Tracking Error while jogging; (4) `calibration_tool.py --axis z --rate-test`.

### 2026-12-05 10:40 – Z re-check: scatter, not calibration  *(not committed; no tests run)*
- Turn T3 (ZERO 10:13:36, 4 segments, 198 counts, 1,835 steps = 9.27 steps/count): display 0.5971, dial **0.534** → 135.3 steps/mm.
  Three one-turn runs in the SAME direction (−): 2,404 steps → 0.767 in (123.4), 1,862 → 0.621 (118.1), 1,835 → 0.534 (135.3).
  Real µm per commanded step: 8.10 / 8.47 / 7.39 (±7 %); T2 and T3 had nearly equal steps but the dial differs by 0.087 in (2.2 mm).
- **Encoder re-check:** counts per turn are 198 / 199 / 198 (11-22: 199–200) → ~200 PPR, user stops ≈ 0.5 % short; `Z_ENC_CNT_PER_REV = 200` stays. It only sets steps/count, not the scatter.
- **Backlash is not the explanation:** T2 started after a reversal (should read low) yet reads higher than T3, which started with no reversal.
- Likelihood: the Z motor/drive loses (or adds) a few hundred steps at random during these 200–550 sps moves (T3 ≈ 330 steps ≈ 18 % short of 8.4 µm/step). Consistent with the vibration,
  Z's `Critical Tracking` alert history (TrkErrLim = 50 steps) and Z's higher gains vs X (X is repeatable). NOT a config error.
- `Z_STEPS_PER_MM_CAL` 121.0 → **125.5** (mean of 3). Predicted 0.600 in/rev on average, individual turns ±7 %.
- **Next (operator):** in MSP watch Tracking Error / velocity while jogging Z; try X's gains on Z or AutoTune Z; or run `test/calibration_tool.py --axis z --rate-test`
  (same open-loop steps at several rates: shows whether steps are lost without the hand-wheel in the loop). Also mechanically: dial base/plunger rigidity, motor coupling set screw.

### 2026-12-05 10:25 – Z fine tune: 123.4 → 121.0 steps/mm  *(not committed; no tests run)*
- ZERO pressed, one turn (4 segments, 199 counts, ~1,870 steps incl. 9.4 steps/count): display 0.5966 in, dial 0.621 in → 118.6 steps/mm
  (previous turn: 123.4). Mean **121.0** (±2 % each way) → 9.2 steps/count, 1,845 steps/rev, predicted 0.600 in/rev.
- Dial reading and DRO both differ ~±4 % between turns; further tuning below ~2 % is within run-to-run noise.

### 2026-12-05 10:15 – Z re-calibrated (123.4 steps/mm, 200 counts/rev)  *(not committed; no tests run)*
- Operator had uncommitted-edited `Z_ENC_CNT_PER_REV 200→125` and `Z_STEPS_PER_MM_CAL 256→100`; with those 1 rev showed DRO 0.9504 in, dial 0.767 in.
- Trace (5 segments = one turn, shared X/Z follower, 200–487 sps): 198 encoder counts, 2,404 steps → dial 0.767 in = **123.4 steps/mm**; encoder ≈ 198–200 counts/rev
  (the 0.9504 was just 198 counts ÷ 125). Set `Z_ENC_CNT_PER_REV = 200`, `Z_STEPS_PER_MM_CAL = 123.4` → 9.4 steps/count, 1,881 steps/rev, predicted 0.600 in.
- **Discrepancy:** 11-27 13:36 verified 256 steps/mm; now 123 (≈ 2.07×) with `Z Motor..xml` StepsPerRev still 800 (file last exported 11-27 13:09). Something
  changed: drive step setting changed after that export (re-export `Z Motor..xml`), mechanical change (belt/gear/lead), or the new shared follower loses/doubles steps at low rate
  (VIB shows 8–10 underruns of up to 23 ms per movement at 200–487 sps). If Z is again off after this, run `--axis z --rate-test`.
- `git push` of commit `5f286b8` (X/Z shared algorithm) succeeded: `origin/cnc_lathe` = `5f286b8`.

### 2026-12-05 – X and Z now use the same step algorithm  *(not committed; no test suite run, per operator)*
- Request: analyse X vs Z drive algorithms and make them the same (same step commands / pulse settings).
- **Analysis (before):** pulse width (`STEP_PULSE_US` 20 µs) and direction setup (`_set_dir`, 50 µs settle) were already shared. Everything else differed:
  X = Python busy-wait steps (`x_step`, one step per call) in the motion thread, each encoder count fired as a burst (3.7 steps at 25 kHz,
  above the drive's 13,333 sps VelLim), no speed/accel shaping, limit checked every 16 steps, direction toggle applied per step;
  Z = lgpio hardware-timed pulse train with the smooth velocity follower (≤ 8000 sps, ≤ 20,000 sps², stopping-distance planning, 10 ms segments).
  Both drives have identical VelLim/AccLim/TrkErrLim/StepsPerRev; only the gains differ.
- **Change:** HAL has generic per-axis pulse train (`Rpi5Interface._train_*(ax)`; public `z_train_*` unchanged, new `x_train_*`, flags `supports_x_pulse_train`);
  `LimitGuard.x_train_queue` applies the X direction toggle and the limit block (and aborts the X train on a hit, like Z);
  `MotionController._jog_hardware(ax)` replaces `_jog_z_hardware` (per-axis state `_HwJog`, per-axis `VIB seg axis=X|Z` trace);
  software `_send_steps` now waits for an active train on the same pin so two pulse sources never mix;
  calibration-tool rate test uses the shared pulse path for X too (`--axis x --rate-test`). Half-nut stays Z-only (X has none).
- **Verified (spare pins GPIO 18/15 – real lgpio hardware, simulated handwheel, not the motor pins):** 1 turn X = 465 steps = 0.0999 in, Z = 3901 steps = 0.5999 in
  at 0.3 / 1 / 4 turns/s; X toggle flips the pulse direction; Z max accel change ≤ 24,000 sps² (limit 20,000 + 10 ms rounding), peak ≤ 8000 sps.
- **Not yet machine-tested.** X behaviour changes (it was a software-burst path that worked well): watch for X feel – a catch-up lag of ~0.1 s and
  a 200 steps/s minimum creep rate. If X feels worse, set `JOG_SMOOTH_S` lower (0.06) – it is shared, so Z changes too.
- Existing tests use fake HALs that only define `z_train_*` (X stays on the software path there); run the suite when the operator asks.

### 2026-11-27 14:40 – X motor direction toggle  *(not committed; previous work committed as "Limit hard stop on all motion paths …")*
- Operator: "add a toggle switch to flip X axis motor direction when needed … in the X axis box under the value display".
- `state.x_dir_invert` (default `cfg.X_DIR_INVERT = False`), button **X MOTOR DIR: NORMAL / REVERSED** (amber when reversed) under the X
  DRO value in `ui/screens/main_screen.py`; saved immediately to `user_settings.json` (`x_dir_invert`) and restored at start-up.
- The flip is applied in `LimitGuard.x_step` (`_x_raw`): only the physical motor sense is reversed. The DRO (`mtr_pos_x`), limit-direction
  logic and handwheel sense stay logical, so after flipping the DRO still counts up when the handwheel turns up. Z is untouched.
  All X paths (jog, threading/profile/radius) go through the guard. The calibration tool talks to the HAL directly and is not affected.
- After flipping, the carriage position no longer matches the DRO: press ZERO X.
- Tests: `TestXDirectionFlip` (test_motion.py), `TestXDirectionToggle` (test_ui_visual.py). Not run (operator rule); UI rendered offscreen and checked by eye.

### 2026-11-27 14:15 – Fix: Z limit crashed the motion thread; half-nut UI restored  *(not committed)*
- Operator (verbatim): "halfnut engaged/release and the direction of halfnut is no more available on UI", "the X limits swicth works
  fine, like it's hit the motor stopped and when released the station is back on", "with Z when they hit the UI keeps on informing
  limit hit even if the actual limit swicth is reset (both for z+ and Z-)", "the Z vibration is little bit smoother but still present",
  "i gave a faster and slow wheel movement".
- **Z limit cause** (`~/.xsession-errors`, where the desktop launcher's stderr goes): `LimitGuard` aborted the pulse train on every new Z hit,
  and `lgpio.tx_pulse(h, pin, 0,0,0,0)` raises `'bad PWM micros'` when the queue is idle (verified on spare GPIO 18: raises when idle,
  returns 0 when busy). The exception killed the `MotionControl` thread, so limits/jog froze and the UI kept showing the old hit.
  Fix: `Rpi5Interface.z_train_abort` returns if not busy and swallows `lgpio.error`; `_motion_loop` now logs any exception
  (`motion loop error` in lathe.log) and keeps running.
- **Half-nut UI**: `ui/screens/main_screen.py` had been replaced in the working tree by an older version before commit f98f727
  (lost: half-nut indicator + Z+/Z- selector, JOG sliders, `save_settings` → AttributeError on close, `log_zero` CALIB zero lines).
  Not changed by the agent. Restored from f43ae1d (`git checkout HEAD~1 -- ui/screens/main_screen.py`). WAV fallback is in both versions.
- Vibration data, all `VIB seg` lines today (after the planned-decel change): 5 Z moves, hand up to 9,674 sps, rate up to 8,000 sps,
  **hard_stops 0, underruns 0** (one 11.6 ms gap on a slow 12 s turn), loop_max ≤ 5.5 ms. So the step stream has no stop-start any more.
  The remaining vibration is pulse jitter, Z drive tuning or mechanics. Pulse jitter was not measured (no GPIO 18 → 15 loopback jumper fitted).

### 2026-11-27 14:00 – Limit hard stop on every motion path  *(not committed; operator will run the tests)*
- Operator: "the machine should hard stop when it hits any limit … the motors should also stop whenever limit switch is hit"
  (on-screen warning already worked, motion did not always stop).
- Gaps found: half-nut feed only checked the switch for its own direction, but there is ONE switch per axis on the `+` pin, so a
  **Z− feed never stopped**; threading/profile/radius modes call `z_step`/`x_step` directly with **no limit check**; **X limit was
  disabled** (`st.limit_x = …` commented out since 909f39e); Z jog blocked both directions (**no way to back off**, since only the
  motors move the axes).
- New `core/limit_guard.py` `LimitGuard` wraps the HAL (in `ui/app.py`, and automatically inside `MotionController`). On a new hit it
  aborts the Z pulse train, latches `state.limit_block_z/x` = the direction last driven (2 = both, if the axis had not moved yet), and
  logs `LIMIT Z hit …` (WARNING in `lathe.log`). `z_step`/`x_step` are sent in 16-step chunks, re-reading the switches between chunks.
  Steps and queued pulses toward the blocked direction are refused; the opposite direction (back-off) is allowed. The block clears once
  the switch has been released for `LIMIT_RELEASE_S = 0.10` s (bounce cannot unblock it).
- Jog (X and Z), the Z hardware follower and the half-nut (both paths) now use `state.limit_blocks(axis, dir)`. The Z follower takes the
  discarded queued pulses off the DRO (≤ 50 ms of pulses). Limits are polled at the **start** of each motion-loop pass (was the end).
- **X limit now active.** If the X switch (GPIO 8) is open or unwired, X is blocked in both directions at start-up → fix the wiring or set
  `LIMITS_ENABLED = False` for bench work.
- Tests: `TestLimitHardStop` (5 tests); half-nut limit tests changed to `limit_block_z` (`test_reverse_uses_minus_limit_only` →
  `test_reverse_feed_allowed_when_only_plus_is_blocked`). Not run yet (operator will run them).

### 2026-11-27 13:45 – Z vibration on fast turns: planned decel, 50 ms lookahead, VIB trace, quiet logs  *(not committed – operator: no commits until asked; last commit = calibration checkpoint)*
- Operator (verbatim): "now the z axis runs 0.6 on displaly and on actual dial", "z still vibrates if i turn whee too fast",
  "now the calibration is just fine". Config at the time: `Z_STEPS_PER_MM_CAL = 256.0` (19.5 steps/count, 3,901 steps/rev).
- Analysis (virtual-clock simulation of `_jog_z_hardware`, `/tmp/vibsim.py`, not on the machine):
  1. **Hard stop at the end of every fast turn (bug).** The rate target was owed/τ, but decel is accel-limited (200 sps per 10 ms),
     so the motor reached the target still at speed and stopped dead: from **3,370 sps** (1.5 rev/s steady), **4,400–5,600 sps**
     (fast uneven hand), **5,800 sps** (0.3 s flick). With the drive's 10 ms input filter that is about 10× AccLim. This likely explains
     the **Critical Tracking** alert in the MSP history and the clunk/vibration on fast turns.
  2. **Queue starvation on Python stalls.** With a 25 ms lookahead, a 40 ms motion-loop stall (GIL / UI / logging) left 9–13 ms gaps
     at ~6,000 sps, then resumed at full rate (stop-start mid-move). `DEBUG_HAL` logging (≈2,000 pot + 1,900 encoder lines per
     session) runs inside the motion thread, which makes stalls more likely.
  3. Surging (not a bug): an uneven hand (±90 % at 2.5 Hz ≈ 86,000 sps²) is faster than the 20,000 sps² limit allows, so the motor
     rate swings 4,000–8,000 sps, out of phase with the hand. It is smooth (accel-limited). Above ~2.05 rev/s the hand outruns 8,000 sps.
- Changes: `_jog_z_hardware` rate also ≤ v_stop = a·(√(T² + 2·owed/a) − T) (this segment plus braking must fit in owed);
  `_LOOKAHEAD_S` 0.025 → **0.050**; `DEBUG_HAL` True → **False**, `LOG_LEVEL` DEBUG → **INFO**; new `ZJogTrace` → one
  `VIB seg` line per Z move (hand_peak_sps, rate_peak_sps, at_max_s, owed_max, dropped, stops, hard_stops (>1000 sps), last_stop_sps,
  underruns, underrun_max_ms, loop_max_ms, reversals) in `calib_trace.log`.
- Simulated result: all scenarios end at 200 sps (0 hard stops), 0 gaps with 40 ms stalls, step counts exact (3,901 / 11,704 / 15,605).
  Lines 13:42–13:43 in `calib_trace.log` came from the simulation, not the machine.
- Test suite not run (operator rule). **Next:** operator turns Z fast. If it still vibrates, read the `VIB seg` line:
  hard_stops > 0 or underruns > 0 → software; both 0 → drive tuning/mechanics (Z Ki / Kfj vs X, AutoTune, TrkErrLim).

### 2026-11-27 13:15 – Z 290 steps/mm (mean of 3 slow turns); drive settings unchanged  *(not committed, no test runs per operator)*
- Run C (13:10, ZERO pressed, 198 counts, 4,574 steps at 23.1 steps/count): display 0.5939 in, dial 0.689 in → 261 steps/mm. Runs A/B: 322 / 286.
  Real mm per commanded step differs 20 % between near-identical slow turns (0.122 / 0.138 / 0.151 mil per step) → erratic Z motion, consistent with the vibration.
- `Z Motor..xml` was re-exported at 13:09: **all 29 checked values identical** to the 10:56 export (same OnTime) – no MSP change yet.
- `Z_STEPS_PER_MM_CAL` 304 → **290**. Z motor still vibrates (reported while turning fast).
- Suggested decisive checks (no software): (1) in MSP move Z with the drive's own Jog / Move-Distance (e.g. 1 rev = 800 cnts): vibration?
  dial distance consistent? → separates the drive/mechanics from our pulses. (2) MSP scope/monitor of Tracking Error + Velocity while jogging from the Pi.
  (3) Z mechanics: motor pulley/coupling set screws, belt/rack mesh, carriage gib tightness. (4) copy X's gains to Z in MSP (Kp-out 54,942, Ki-out 8,230, Kfv 348, Kfj 0) or AutoTune Z.

### 2026-11-27 13:10 – Z provisional 304 steps/mm from two clean slow turns  *(not committed; operator: do NOT run the test suite after each change while tuning – only on request)*
- Data (ZERO pressed, ~1 rev, slow/stop-and-go): run A 6,713 steps, display 0.6000, dial 0.821 → 322 steps/mm;
  run B 13:07 (≈10-count bursts, 195 counts, 6,568 steps), display 0.5850, dial 0.903 → 286 steps/mm.
- `Z_STEPS_PER_MM_CAL` 441.0 → **304.0** (mean) → 23.2 steps/count, 4,633 steps/rev, predicted display 0.600 in/rev.
- X/Z AutoTune values (`ATmaxAcc` −87.03, `ATmaxVel`) are identical in both drives – not the cause of the Z vibration. Gains still differ (Z Ki 14,141 vs X 8,230, Kfj 6,522 vs 0).
- Operator removed `Z Motor..xml` from the project folder at 13:05 (values are recorded in the MSP section above); `XMOTOR..xml` remains.
- Open: Z real distance per step depends on speed (665–686 steps/mm at ≥1000 steps/s vs 286–322 on slow turns). High-rate use (half-nut feed, fast jog) may
  therefore be off until the speed test explains it.

### 2026-11-27 13:20 – Z: real distance per step is NOT constant (speed-dependent?) → speed test added  *(not committed)*
- Operator: Z 1 rev still vibrates; screen 0.6000 in, dial 0.821 in. Clean run (13:00, ZERO pressed, exactly 200 counts, 6,713 steps,
  33.6 steps/count, slow hand turn ~25 s) → **322 steps/mm**. Commanded steps are exactly as configured in the trace; drive files unchanged since 10:56.
- All Z measurements (commanded steps vs dial) – real steps/mm is not a single number:

| run | steps | dial in | steps/mm | avg step rate |
|---|---|---|---|---|
| 11-22 original cfg 1 rev | 319 / 638 | 0.120 / 0.260 | 105 / 97 | ~50–90 sps |
| 11-22 8 steps/count 1× (25 kHz bursts) | 1,601 | 0.093 | 678 | ~250 sps |
| 11-22 3× jog | 4,774 | 0.274 | 686 | ~1000 sps |
| 11-22 smooth hardware path | 10,410 | 0.619 | 662 | ~2500 sps |
| 11-27 12:51 slow turn | 9,469 | 0.845 | 441 | ~400 sps |
| 11-27 13:00 slow turn (clean) | 6,713 | 0.821 | 322 | ~270 sps |

  Pattern: fast / large step rates → ~665–686 steps/mm (consistent); slow rates → 100–440. Real motion cannot exceed commanded steps, so
  either the drive **loses steps at high rate** (then the true value is the slow one, ~100–320 steps/mm and the ~670 results were
  mostly lost steps, which would also explain the vibration and the Critical Tracking alert) or the dial/mechanics changed between sessions.
- **No config change made** (Z_STEPS_PER_MM_CAL stays 441.0 provisional; 665.4 and 322 are both wrong in some regime). Do NOT calibrate from handwheel runs until the speed test is done.
- Added `python test/calibration_tool.py --axis z --rate-test` (and `--axis x`): the same 3,000 steps (X 1,000) at 300 / 1500 steps/s via
  software pulses and at 300 / 1000 / 3000 / 8000 steps/s via the hardware pulse train; operator gives dial reading + "did it vibrate?";
  the summary flags a > 10 % spread as "drive losing/adding steps – not a calibration problem". Tests: `TestRateTest`.
- Suspects if the speed test shows loss: step signal integrity (3.3 V → 5 V shifter / cabling; X drive already logged **Step Noise**),
  Z drive tuning (higher Ki / jerk FF than X; Critical Tracking alert), too-high step rate/accel for the load.

### 2026-11-27 13:10 – Z recalibrated (provisional), no step loss on fast turns, lower rates  *(NOT committed – operator asked for no commits until requested)*
- Operator report: Z still vibrates when the handwheel is turned fast; "1 rev": screen 0.472 in, dial 0.845 in (medium speed 2–3 s/turn; vibrates while turning fast).
- Trace (`calib_trace.log`, 12:49–12:51): the 0.472 was the DRO's absolute value (no ZERO pressed); the turn was 187 counts
  (0.935 rev) = 9,469 steps = DRO +0.561 in, dial 0.845 in → **441 steps/mm** (11-22 value was 665.4 ⇒ real mm/step
  changed ~1.5×; likely drive/MSP settings changed after 11-22). `Z_STEPS_PER_MM_CAL` 665.4 → **441.0** (6,721 steps/rev = 33.6/count).
- Found the 12:49:34 run lost 16 % of steps (42.6 steps/count vs 50.7) because the old backlog cap was 15 counts.
  `JOG_MAX_BACKLOG_COUNTS = 15` → **`JOG_MAX_BACKLOG_REVS = 1.0`** (a whole turn can be owed; X 125 counts, Z 200).
  Pulse-hardware check (spare pins, simulated handwheel): 1 turn in 3 s / 1 s / 0.5 s and 3 turns in 3 s → 6,720 / 6,720 / 6,720 / 20,162 steps
  (want 6,721 / 20,163) = DRO 0.5999 / 1.8000 in, peak 8,000 sps, step-rate change ≤ 25,000 sps² (limit 20,000 + rounding).
- Vibration while turning fast: precaution only (cause not confirmed): `MAX_STEP_RATE_SPS` 10,000 → **8,000**, `STEP_ACCEL_SPS2` 30,000 → **20,000**
  (half-nut max feed now 42.9 IPM). Drive alert history shows **Critical Tracking** on both X and Z drives, and **Step Noise** on X
  (`XMOTOR..xml`) → possible noisy/ringing step signal (3.3 V → 5 V level shifter, cable shielding) – check if it still vibrates
  at lower rates. If vibration persists at low speed, suspect Z drive tuning (higher Ki / jerk FF than X) → AutoTune Z in MSP.
- **Next:** operator to press ZERO Z, turn exactly 1 rev slowly (≥ 5 s), then give DRO + dial readings (both directions);
  then fine-tune `Z_STEPS_PER_MM_CAL`.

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
