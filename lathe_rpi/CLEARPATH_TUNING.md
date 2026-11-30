# ClearPath Tuning: Matching the X and Z Drives

This guide makes the Z drive's tuning and RAS match the X drive. It covers:

- what the two configuration exports show
- what to change in ClearPath MSP
- how to check the result

The two drives are the same model, **CPM-SDSK-2331S-RLN** (step and direction mode, 800 steps/rev).

> Before changing anything, back up both drives: in MSP, save each configuration to a file.
> Use **File > Save Config** or the equivalent in your MSP version. Keep the files next to `Z Motor..xml` / `XMOTOR..xml`.

---

## 1. Current state (exports from 27 Nov 2026)

Compare the two exports at any time with:

```
python test/clearpath_compare.py "Z Motor.xml" "XMOTOR.xml"        # tuning-relevant settings
python test/clearpath_compare.py "Z Motor.xml" "XMOTOR.xml" --all  # every differing parameter
```

### Settings that already match

| Setting | Value (both) |
|---|---|
| Mode | Step and Direction |
| Step input resolution / positioning resolution | 800 / 800 counts per rev |
| Encoder density | 12,800 counts per rev |
| **RAS** (`CmdTuneReg`, `PosnFollowRAS`) | same setting, Auto-Selected RAS = **Auto-med** |
| Fine tuning slider | 19 |
| Input A/B filter | 20 ms |
| Tracking limit / torque limit | 800 counts / 20 A |
| Anti-hunt (fuzz / hysteresis / holdoff) | 1 / 1 / 50 ms |
| Application and hardware configuration words | identical |

### Settings that differ

| Setting | **Z** | **X** | Meaning |
|---|---|---|---|
| Tuning source | **Factory Tuned Unloaded Motor** | **Auto-Tuned** | Z has never been tuned on the lathe |
| Fine tuning | OFF | ON | |
| Kp-out / Kp-zero | 59,545 / 49,210 | 54,942 / 41,278 | position gains |
| Ki-out / Ki-zero | 14,141 / 9,355 | 8,230 / 4,538 | Z integral gain about 2x higher |
| Kfv (velocity feed-forward) | 95 | 348 | |
| **Kfj (jerk feed-forward)** | **6,522** | **0** | Z amplifies every abrupt step command |
| Knv | 3,172 | 4,460 | |
| Kip / Kii (current loop) | 3,800 / 3,900 | 3,060 / 3,330 | |
| RMS torque peak (status) | **73 %** of shutdown | 1 % | Z has seen large torque spikes |
| Holding torque at rest | −0.32 A | 0 A | Z is loaded or preloaded while stopped |
| Alerts accumulated | Critical Tracking, Critical RMS, Bus Low, Link Watchdog, User Stop | Critical Tracking, Critical RMS, Step Noise, Bus Low | |

Some values are **expected to differ** and should be left alone: serial number, hardware revision (Z P3, X S1), firmware build (8202 / 8204), factory calibration (Ir/Is/Vbus cal, accuracy enhancement), vector offset and positions.

The Z gains are the factory values for a motor running with **no load**. They do not account for the Z carriage, the lead screw, the gear train and its inertia. That mismatch, plus a large jerk feed-forward, is a typical cause of vibration or buzz. X runs smoothly with gains auto-tuned on the machine.

---

## 2. What to change

The goal is for Z to be tuned the same way as X. Both drives should end up **auto-tuned on the machine, with fine tuning on**, using the **same RAS** setting.

The gains themselves are **not supposed to match**: each axis has its own inertia and friction. Never copy X's gains into Z.

### 2.1 Prepare the lathe

1. Stop the spindle and disengage the half nut. Remove the tool from the work.
2. Move the Z carriage to the **middle** of its travel, with at least 50 mm of free travel each way.
3. Check the drive train by hand with the Z motor disabled. The lead screw should turn evenly, with no tight spots. Check belt tension, gear mesh and the coupling. Fix any mechanical problem **first**: auto-tune will tune around friction, but it can't fix it.
4. Close the MbW program on the Pi. The Pi must not send steps while MSP controls the motor.
5. Connect the PC to the **Z** drive over USB and open ClearPath MSP.

### 2.2 Auto-tune Z with the load connected

1. In MSP, open **Auto-Tune** (from the Setup menu or the main window).
2. Set the travel range of the tune move to the free travel you set in 2.1. Start with a small distance and a low speed.
3. Choose the same options that were used for X: normal (not "Expert") tuning, with the load attached.
4. Run the tune. The carriage will move back and forth for a few minutes. Keep a hand near the E-stop.
5. Accept the results. The configuration source then reads **Auto-Tuned**. Kfj and the other gains are recalculated for the real load.
6. Turn **fine tuning ON** and leave the slider at the default position (19, the same as X). Move it only if you still feel vibration after section 3.
7. Save the configuration to the drive and to a new backup file, for example `Z Motor_autotuned.xml`.

### 2.3 RAS (step-input smoothing)

RAS (Regressive Auto-Spline) smooths the incoming step pulses. Both drives use **Auto-med**.

- Keep **Z and X on the same RAS**. Start with the current **Auto-med**.
- If Z still buzzes after auto-tune, raise the Z RAS **one step** (for example to a higher automatic or fixed-time setting such as 25 ms). Then set X to the same value so both axes respond alike.
- A higher RAS gives a smoother but slightly softer response, with a few ms of extra lag. That is fine for handwheel jogging and threading at lathe speeds.

The exact menu location of the RAS selector depends on the MSP version. It is with the step-and-direction mode controls or under **Advanced**.

### 2.4 Leave X alone

X is already auto-tuned and runs smoothly. Change it only to match a new RAS chosen for Z.

---

## 3. Check the result

1. **Compare the exports.** Export both drives again and run
   `python test/clearpath_compare.py Z_new.xml X_new.xml`.
   The tuning source and fine tuning must both read `Auto-Tuned` / `ON`, and the RAS lines must match. The gains will still differ, and that is correct.
2. **Use the MSP scope while jogging Z.** With the MbW program running, select **Velocity Commanded**, **Torque Measured** and **Tracking Error**, then turn the Z handwheel at a normal speed.
   - Good: the velocity is smooth, the torque is steady with small ripple, and the tracking error stays within a few counts.
   - Bad: torque oscillating at a steady frequency. If it follows the handwheel speed, the cause is the step command (see section 4). If it doesn't, the cause is mechanical resonance (raise RAS, then check the mechanics).
3. **Check the status values.** After a few minutes of jogging, *RMS Torque Peak* should be far below 73 % and *Holding Torque* close to 0 A.
4. Save the scope captures (MSP saves them in the export). The capture in the current files was recorded with the motor **stopped**, so it shows nothing about vibration.

---

## 4. How the software works with the drive

The program sends handwheel motion to the drives as step pulses. Since commit *"Smooth handwheel follower"*, both axes use a critically damped velocity follower (`core/motion_controller.py`). It produces an **even step stream at the handwheel's speed** instead of bursts.

The previous code sent about 50 Z steps per handwheel count at up to 8000 steps/s, then stopped dead until the next count. At normal handwheel speeds that is a stop–start command at 10–100 Hz, right where a lead screw resonates. Simulated at 0.25 handwheel rev/s:

| | Old pacer | New follower |
|---|---|---|
| Peak speed / average speed | 3.2× | 1.03× |
| Longest dead stop while turning | 14 ms | none (< 4 ms between steps) |

Settings in `config.py`:

| Setting | Z | X | Effect |
|---|---|---|---|
| `JOG_*_SMOOTH_S` | 0.025 s | 0.008 s | Smoothing time constant. Larger is smoother; the slide trails the wheel by about 2× this value |
| `JOG_*_MAX_RATE_SPS` | 8000 | 16000 | Fastest jog step rate |
| `JOG_*_ACCEL_SPS2` | 40000 | 200000 | Acceleration limit, steps/s² |
| `MOTION_SWITCH_INTERVAL_S` | 0.0005 s | | Lets the motion thread run every 0.5 ms even while the UI is busy |

If Z still feels rough at **very slow** handwheel speeds, raise `JOG_Z_SMOOTH_S` to 0.04. Setting it to 0 sends every count at once, unpaced; that buzzes on Z, so use it only for testing.

The drive tuning (sections 2–3) and the software smoothing work independently. Do both.

---

## 5. Undo

- **Drive:** load the backup configuration file into the drive from MSP.
- **Software:** run `git revert <commit>` on the "Smooth handwheel follower" commit. This restores the previous Z pacer exactly.
