# MbW Lathe – Calibration Guide

This guide explains, step by step, how to calibrate the lathe with the **Calibration** screen on the touch panel. It is written for the machine operator. No computer knowledge is needed, and every step is done on the touch screen.

Calibration makes three things true:

1. **The DRO tells the truth.** When the display says the carriage moved 1.000 in, it really moved 1.000 in.
2. **The handwheels feel right.** One turn of a handwheel moves the slide by the amount you expect.
3. **The automatic modes cut to size.** Threads, profiles and spheres depend on the first two points. The feed knob range and the threading gauge offset are calibrated here too.

Everything you calibrate is **saved automatically** and used again every time the lathe is switched on.

---

## Contents

1. [When to calibrate](#1-when-to-calibrate)
2. [What you need](#2-what-you-need)
3. [Before you start](#3-before-you-start)
4. [Opening the Calibration screen](#4-opening-the-calibration-screen)
5. [Using the controls](#5-using-the-controls)
6. [Step 1 – MOTOR test (most important)](#6-step-1--motor-test-most-important)
7. [Step 2 – HANDWHEEL test](#7-step-2--handwheel-test)
8. [Step 3 – BACKLASH test (optional)](#8-step-3--backlash-test-optional)
9. [Step 4 – REVIEW and APPLY](#9-step-4--review-and-apply)
10. [Step 5 – Check the result](#10-step-5--check-the-result)
11. [Repeat for the other axis](#11-repeat-for-the-other-axis)
12. [Step 6 – MACHINE page: feed knob, threading gauge, spindle sensor](#12-step-6--machine-page-feed-knob-threading-gauge-spindle-sensor)
13. [What is saved, and how to undo](#13-what-is-saved-and-how-to-undo)
14. [Messages and what to do](#14-messages-and-what-to-do)
15. [Quick checklist](#15-quick-checklist)

---

## 1. When to calibrate

Calibrate:

- the **first time** the lathe is set up with this controller
- after changing anything in the drive: motor, belt, pulley, leadscrew, ballscrew, coupling, or the ClearPath motor settings
- when a part measured with a micrometer disagrees with the DRO
- when a handwheel turn no longer moves the slide the amount you expect
- after replacing the feed knob or the threading (C391) gauge tool

You do **not** need to calibrate after a normal restart. The saved values are loaded automatically.

---

## 2. What you need

| Item | Notes |
|---|---|
| **Dial indicator** | 0.01 mm or 0.0005 in resolution or better. The longer its travel, the better (25 mm / 1 in is ideal). |
| **Magnetic base** (or clamp) | Rigid. Any wobble shows up as error. |
| **Marker** or a piece of tape | To mark the handwheel rim and a fixed point beside it. |
| **Micrometer** or calipers | Only for checking a part afterwards, and for the C391 gauge step. |
| **A turned bar in the chuck** | Only for the C391 gauge step (page 5). |

---

## 3. Before you start

**Safety:**

- The spindle must be **stopped**. The screen refuses to move while it turns.
- The **half-nut lever must be released**.
- **E-STOP** must be reset, and no limit switch may be pressed.
- During a test the machine moves the slide **by itself**. Keep hands and tools clear. The red **STOP** button on the screen stops the move at once.

**Preparation:**

1. Clean the ways and the leadscrew. Swarf under the dial tip gives false readings.
2. Make sure the slide has free travel of at least **25 mm (1 in)** in both directions from where you start.
3. Mount the dial indicator:
   - **Z axis (carriage):** base on the bed or the tailstock, dial tip touching the carriage, stem **parallel to the bed**.
   - **X axis (cross-slide):** base on the carriage saddle, dial tip touching the cross-slide (or the tool post), stem **parallel to the cross-slide travel**.
   - Preload the dial by about half its travel so it can read both ways.

   > A dial at an angle to the motion reads short. Keep it in line with the axis.
4. Decide your measuring unit. The screen can take readings in **inch or mm**; pick the unit your dial shows (see § 5).

---

## 4. Opening the Calibration screen

1. On the main DRO screen tap **MODES ▶**.
2. Tap the **Calibration** tile.

![Mode menu](docs/images/05_mode_select.png)

The Calibration screen opens on page **1 MOTOR**:

![Calibration screen](docs/images/cal_1_motor_ready.png)

| Part of the screen | What it is |
|---|---|
| **X AXIS / Z AXIS** (top) | Which axis you are calibrating. Do one axis completely, then the other. |
| **UNITS: inch / mm** | Unit for everything you type. Set it to match your dial. |
| **X … Z … in** (top right) | Live DRO, so you can watch the slide. |
| **1 MOTOR … 5 MACHINE** | The pages. Work through them in order. |
| Bottom-left text | Tells you what to do next. Green = done, amber = warning, red = problem. |
| **STOP** | Stops any calibration move immediately. |
| **← EXIT** | Leaves calibration. Moves are stopped and the handwheel jog ratio goes back to what it was. |

> While this screen is open, the handwheel **JOG ratio is set to ×1** so the measurements are exact. Your own setting comes back when you leave.

---

## 5. Using the controls

Every number on this screen can be set three ways:

| Control | Use |
|---|---|
| **Slider** | Drag for a quick rough value. |
| **− / +** | Small step. **Hold** to repeat; it speeds up. |
| **−− / ++** | Big step. |
| **Tap the number** | A keypad opens. Type the exact value and press OK. |

The **UNITS** button changes all entries between inch and mm. The test distances are converted; enter dial readings again after changing units.

---

## 6. Step 1 – MOTOR test (most important)

This test teaches the controller how far the slide really moves for a given number of motor steps. It corrects the DRO.

![Motor page](docs/images/cal_1_motor_ready.png)

**Left card – A: MACHINE MOVES THE SLIDE**

1. Choose **+ direction** or **− direction**. Start with **+**.
2. Set **Distance**. Use as long a move as your dial can read:
   - 5–10 mm (0.2–0.4 in) for a 10 mm dial
   - up to 25 mm (1 in) for a 25 mm dial

   Longer moves give better accuracy. The line below shows the motor steps and what the DRO will display.
3. Leave **Speed** at 1500 sps. Lower it if the motor ever stalls.
4. Press **1 TAKE UP SLACK**. The slide creeps a little in the chosen direction to take the play out of the screw. Wait for **"Slack taken up"**.
5. **Zero the dial indicator** now: turn its bezel to 0.
6. Press **2 RUN MOVE**. The slide moves the set distance and stops.

**Right card – B: READ THE DIAL**

7. Read the dial and enter the reading in **Dial reads**: slider, − / +, or tap to type.

   The card now compares the two:

   ![Dial reading entered](docs/images/cal_2_motor_dial_entered.png)

   - **DRO shows** – what the controller thinks it moved.
   - **DRO is x.xx% off** – green when within 0.5%, amber when larger.
   - **This trial: … steps/mm (now …)** – the corrected value this trial suggests.
8. Press **ADD TRIAL** to keep the measurement.

**Repeat for a reliable result:**

9. Do at least **one more trial in the other direction**: select **− direction**, **TAKE UP SLACK**, zero the dial, **RUN MOVE**, enter, **ADD TRIAL**.
10. A third trial in each direction is better. The summary line shows the number of trials, the average and the **spread**. The spread should be under 2%.

![Two trials](docs/images/cal_3_motor_two_trials.png)

> **Tips**
> - Always press **TAKE UP SLACK** before zeroing the dial. The screen won't run the move until you have taken up the slack in that direction.
> - If a reading looks wrong (dial bumped, number mistyped), press **CLEAR** and redo the trials.

---

## 7. Step 2 – HANDWHEEL test

This test counts how many encoder pulses one handwheel turn gives. It also checks that the slide follows the handwheel without losing steps.

![Handwheel page](docs/images/07_calibration_handwheel.png)

**Left card – A: TURN THE HANDWHEEL**

1. Put a **mark** on the handwheel rim and a matching mark on a fixed part next to it.
2. **Zero the dial indicator.**
3. Press **1 START**. The screen now counts encoder pulses and motor steps live.
4. Turn the handwheel **slowly and steadily**, exactly **one full turn**, and stop **exactly on the mark**.
   - You may turn more or less than one turn, but you must know exactly how much (see step 6).
   - Turn in one direction only and don't go past the mark and back.
5. Press **2 DONE**. The screen waits a moment for the motor to finish and then freezes the numbers.
6. Set **Turns made**: 1.00 if you stopped exactly on the mark after one turn, 0.50 for half a turn, and so on.

**Right card – B: READ THE DIAL**

7. Enter the dial reading in **Dial reads**. The card shows:

   ![Handwheel captured](docs/images/cal_4_handwheel_captured.png)

   - **counts per turn** – the measured encoder resolution
   - **Real … per turn** – how far the slide actually moved per turn
   - **DRO vs dial** – the same check as the motor test, done by hand
8. Press **ADD TRIAL**.
9. Repeat with a turn **the other way**. Two to three trials are enough.

> If the screen says **"The encoder or the motor did not move"**, the handwheel or its cable is not being read. Check the connection, then press START again.

---

## 8. Step 3 – BACKLASH test (optional)

Measures the play in the screw: how much the handwheel or motor turns before the slide starts moving back. The value is **saved for your information**. The controller does not compensate it automatically, but it tells you when the screw or nut needs adjusting.

![Backlash page](docs/images/cal_5_backlash_entered.png)

1. Choose a direction and set **Distance** (1 mm / 0.04 in is fine).
2. Press **1 TAKE UP SLACK**.
3. **Zero the dial.**
4. Press **2 OUT AND BACK**. The slide moves out, pauses, and comes back by exactly the same number of steps.
5. Read how far the needle is from zero and enter it in **Left over** (0 if it is back exactly on zero).
6. Press **ADD TRIAL**. Do two or three trials.

Typical values with ballscrews are 0.00–0.03 mm (0.000–0.001 in). A much larger value means a loose belt, coupling or nut.

---

## 9. Step 4 – REVIEW and APPLY

Open page **4 REVIEW**. The controller works out new values from all your trials for this axis:

![Review](docs/images/cal_6_review.png)

| Row | Meaning | Normally |
|---|---|---|
| **Motor steps per mm** | From the MOTOR trials. Corrects the DRO. | **USE** |
| **Encoder counts per turn** | From the HANDWHEEL trials. | **USE** if it changed; SKIP if it is the same |
| **Handwheel travel per turn** | How far the slide moves per handwheel turn at jog ×1. **This is your choice, not a measurement.** The factory setting is 0.600 in for Z and 0.100 in for X. | Leave it, unless you want the handwheel to move more or less per turn |

For each row:

- **NOW** – the value in use now.
- **NEW** – the proposed value. You can change it with − / + or by tapping it.
- **CHANGE** – the difference in %. Amber means it changes.
- **USE / SKIP** – tap to choose whether that row is applied. A row is set to USE automatically when the change is worth applying (0.2% or more).

The line under the table shows the resulting **motor steps per encoder count** and the **backlash** you measured.

Below that, **notes** may appear:

- **"No problems found."** – go ahead.
- **▲ amber warnings** – the measurements disagree; read § 14 and usually repeat the trials.
- **✕ red errors** – APPLY is blocked; read the message.

**To apply:**

1. Press **✓ APPLY**. The button changes to **TAP AGAIN TO CONFIRM**.

   ![Apply confirm](docs/images/cal_7_apply_confirm.png)

2. Tap it again within 4 seconds. The bottom line says **"Z calibration applied and saved."**

The new values work immediately for the DRO, the handwheel and all automatic modes. They are **saved** and loaded again at every start.

Other buttons:

- **REVERT TO START** – puts back the values that were in use when you opened the Calibration screen, and saves them.
- **DISCARD TRIALS** – throws away the trials (not the applied values) so you can start this axis again.

---

## 10. Step 5 – Check the result

Always check after APPLY:

1. Go back to **1 MOTOR**.
2. Do one more trial: **TAKE UP SLACK**, zero the dial, **RUN MOVE**, enter the reading.
3. The card should now show **DRO is within ±0.5%**, in green. You don't need to ADD this trial.

If it is still off, repeat steps 6–9 with more trials and longer moves.

**Final check on a part (recommended):** turn a test diameter and measure it with a micrometer, then compare with the DRO. Also check a Z length against calipers or the dial.

---

## 11. Repeat for the other axis

Tap **X AXIS** (or **Z AXIS**) at the top and do steps 1 to 5 again for that axis. Each axis has its own trials and its own APPLY.

> For the X axis the dial measures the cross-slide movement directly, so enter what the dial shows. Don't double it for diameter.

---

## 12. Step 6 – MACHINE page: feed knob, threading gauge, spindle sensor

Page **5 MACHINE** covers the whole machine, so it does not matter which axis is selected. Each **SAVE** is kept for the next start.

![Machine page](docs/images/10_calibration_machine.png)

### 12.1 Feed knob range

Makes the feed knob cover the full feed range (0.5 to 50 IPM) over its real travel.

1. Turn the feed knob **fully down** (minimum) and press **SET MIN**.
2. Turn it **fully up** (maximum) and press **SET MAX**.
3. Press **SAVE RANGE**.

The line **Knob now: … → … IPM** shows the live reading so you can see it change. A range that is too small is refused, because it usually means a wiring problem.

### 12.2 C391 gauge offset (for threading)

The threading cycle measures the thread depth from where the C391 gauge touches the work. This step measures the exact distance between the gauge and the threading tip.

1. Put a bar in the chuck and turn a short clean diameter. Leave it in the chuck.
2. Mount the **C391 gauge**. With the X handwheel, bring it gently to **touch the turned diameter**.
3. Press **RECORD GAUGE**.
4. Back off, change to the **threading tool**, and bring its tip gently to **touch the same diameter**.
5. Press **RECORD TIP**.
6. The card shows the **measured** offset next to the one **in use**. Press **SAVE OFFSET**.

Values outside 5–30 mm are refused, because that usually means a touch was missed. The saved value also appears on the **Settings & Info** screen, where it can be fine-tuned by hand.

### 12.3 Spindle sensor check

Turn the spindle by hand or run it slowly. The line **Spindle sensor: … rpm** must show a steady speed. If it says **no pulses**, check the spindle sensor and its cable before threading.

---

## 13. What is saved, and how to undo

| What | Saved when | Kept in |
|---|---|---|
| Motor steps per mm, encoder counts per turn, handwheel travel (each axis) | **APPLY** (second tap) | `autocal.json` |
| Backlash (each axis) | **APPLY**, if you did backlash trials | `autocal.json` (information only) |
| Feed knob range | **SAVE RANGE** | `autocal.json` |
| C391 gauge offset | **SAVE OFFSET** (or the Settings screen) | `user_settings.json` |
| Every trial and every change, with date and time | automatically | `autocal_history.jsonl` |
| A numbered **version** of all of the above plus the Settings-screen values | automatically, at every save and at start-up | `backups/v0001_<date>.json` … (newest 50 kept) |

All of these are loaded automatically at every start. The **Settings & Info** screen (MODES → Settings & Info) shows the values in use and whether they come from calibration.

**To undo:**

- **Just now:** press **REVERT TO START** on page 4. This restores the values from when you opened the screen.
- **To any earlier version:** open page **6 BACKUPS**.
  1. The left list shows every version, newest first, with the date and what made it ("calibration saved", "setting THRD_C391", "start-up", "manual backup").
  2. Tap a version. The right table lists every value that differs: **Version** (amber) is the value in that backup, **Now** is the value in use. *default* means the value is not in that file, so the `config.py` value applies.
  3. Tap **RESTORE** and confirm. The current settings are saved as a new version first, so a restore can itself be undone.
  4. The restored values apply at once, with no restart needed.
  - **BACKUP NOW** saves a version on demand, for example before you start a new calibration.
- **Completely, back to the factory values:** delete the file `autocal.json` from the lathe program folder, or ask whoever maintains the machine to do it. Then restart the program. The history file and `backups/` keep a record of the old values if you need them back.

---

## 14. Messages and what to do

| Message | Meaning | What to do |
|---|---|---|
| **Stop the spindle first** | The spindle is turning | Stop it and wait until the RPM shows 0 |
| **Release the half-nut lever first** | The half-nut is engaged | Disengage it |
| **E-STOP is active – reset it first** | E-STOP is pressed | Release the E-STOP and reset it on the DRO screen |
| **A limit switch is hit – back off first** | The slide is on a limit switch | Leave calibration, move away with the handwheel, come back |
| **Take up the slack in this direction first** | You changed direction | Press **1 TAKE UP SLACK** before **RUN MOVE** |
| **Run the move first** | ADD TRIAL was pressed before a move | Run the move, then enter the dial |
| **Press START first** / **Capture a turn first** | Handwheel test out of order | START → turn → DONE → enter → ADD TRIAL |
| **The encoder or the motor did not move** | The handwheel was not read | Check the handwheel cable, then try again |
| **▲ Motor trials differ by x%** | Trials disagree | Re-zero the dial, make sure it is rigid and in line, take up the slack, repeat |
| **▲ + and − directions disagree** | Slack or slipping in one direction | Check the belt tension and couplings, take up the slack before every trial |
| **▲ Handwheel test implies … steps/mm but the motor test gave …** | Steps are lost or added while following the handwheel | Turn the handwheel more slowly; check the encoder cable |
| **▲ Following issued x× the expected steps** | The slide could not keep up with the handwheel | Turn more slowly during the handwheel test |
| **▲ Encoder counts per turn vary** | Turns were not exact | Stop exactly on the mark each time |
| **▲ … changes by x%** (more than 10%) | A big correction | Double-check the dial reading and the units |
| **✕ … would change x% (limit 50%)** | Almost certainly a mistake | Check **UNITS** (inch vs mm) and the dial reading |
| **✕ … is outside …** | Impossible value | Same as above |
| **knob range … is too small** | The knob hardly changes the reading | Check the feed knob wiring |
| **Record both touches first; the offset must be 5 … 30 mm** | C391 step incomplete or a touch missed | Record both touches on the same diameter |

---

## 15. Quick checklist

```
□ Spindle stopped, half-nut released, E-STOP reset
□ Dial indicator rigid, in line with the axis, preloaded
□ MODES ▶ → Calibration → choose Z AXIS, set UNITS to your dial
□ 1 MOTOR:  TAKE UP SLACK → zero dial → RUN MOVE → enter dial → ADD TRIAL
            repeat in − direction (2–3 trials each way), spread < 2 %
□ 2 HANDWHEEL: zero dial, mark wheel → START → 1 turn → DONE → turns + dial → ADD TRIAL (×2)
□ 3 BACKLASH (optional): TAKE UP SLACK → zero → OUT AND BACK → enter left over → ADD TRIAL
□ 4 REVIEW: check USE / SKIP, no red errors → APPLY → TAP AGAIN TO CONFIRM
□ Check: 1 MOTOR again → DRO within ±0.5 % (green)
□ Repeat everything for X AXIS
□ 5 MACHINE: knob SET MIN / SET MAX / SAVE RANGE
             C391: RECORD GAUGE / RECORD TIP / SAVE OFFSET
             spindle sensor shows rpm
□ Turn and measure a test part
```
