"""
MbW Lathe - guided calibration tool
===================================
A step-by-step helper that collects calibration data for the X and Z axes.
No software knowledge needed: just read each screen, do what it says, and type
the numbers you read from the dial indicator.

    1. Close the lathe application first (it owns the electronics).
    2. Open a terminal in the lathe_rpi folder and run:

           python test/calibration_tool.py              # both axes (about 30 min)
           python test/calibration_tool.py --axis x     # only X
           python test/calibration_tool.py --axis z     # only Z
           python test/calibration_tool.py --axis z --rate-test   # speed test

    3. Follow the screens.  Everything is saved to
           logs/calibration_<date_time>.log
       Send that file back and the settings will be corrected from it.

What you need:  a dial indicator on a magnetic base (reads slide movement),
a marker or tape for the handwheel, and about 25 mm (1 inch) of free slide
travel both ways on each axis.

Re-print the results of an old session:
    python test/calibration_tool.py --summarize logs/calibration_XXXX.log
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import statistics
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import config as cfg

MM_PER_IN = 25.4
_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_WIDTH = 72
_COLOR = sys.stdout.isatty()


class Skip(Exception):
    """Operator chose to skip the current step."""


# ── Session log ──────────────────────────────────────────────────────────────

class Session:
    """Writes readable text and machine-readable DATA lines to the log file."""

    def __init__(self, path: str) -> None:
        self.path = path
        self.records: list[dict] = []
        self._fh = open(path, "a", encoding="utf-8", buffering=1)

    def text(self, msg: str) -> None:
        stamp = datetime.datetime.now().strftime("%H:%M:%S")
        self._fh.write(f"{stamp} {msg}\n")

    def data(self, kind: str, **fields) -> dict:
        rec = {"kind": kind, **fields}
        self.records.append(rec)
        self._fh.write("DATA " + json.dumps(rec, sort_keys=True) + "\n")
        return rec

    def close(self) -> None:
        self._fh.close()


# ── Console helpers ──────────────────────────────────────────────────────────

def _c(code: str, s: str) -> str:
    return f"\033[{code}m{s}\033[0m" if _COLOR else s


def say(ses: Session | None, msg: str = "") -> None:
    print(msg)
    if ses:
        ses.text(msg)


def banner(ses: Session, title: str, sub: str = "") -> None:
    bar = "=" * _WIDTH
    say(ses, "")
    say(ses, _c("1;36", bar))
    say(ses, _c("1;36", f" {title}"))
    if sub:
        say(ses, f" {sub}")
    say(ses, _c("1;36", bar))


def todo(ses: Session, heading: str, items: list[str]) -> None:
    say(ses, "")
    say(ses, _c("1", f" {heading}"))
    for i, item in enumerate(items, 1):
        say(ses, f"   {i}. {item}")
    say(ses, "")


def warn(ses: Session, msg: str) -> None:
    say(ses, _c("1;33", f" !! {msg}"))


def press_enter(ses: Session, prompt: str) -> None:
    input(_c("1;32", f" >>> {prompt}  [press ENTER] "))
    ses.text(f"ENTER: {prompt}")


def confirm(ses: Session, question: str, default_yes: bool = True) -> bool:
    hint = "Y/n" if default_yes else "y/N"
    ans = input(_c("1;32", f" >>> {question} ({hint}): ")).strip().lower()
    ses.text(f"ASK {question} -> {ans!r}")
    if not ans:
        return default_yes
    return ans.startswith("y")


def parse_length_mm(text: str, default_unit: str) -> float:
    """'0.193' / '0.193in' / '4.9mm' -> millimetres."""
    t = text.strip().lower().replace(" ", "")
    unit = default_unit
    if t.endswith("mm"):
        unit, t = "mm", t[:-2]
    elif t.endswith("in"):
        unit, t = "in", t[:-2]
    elif t.endswith('"'):
        unit, t = "in", t[:-1]
    value = float(t)
    return value * MM_PER_IN if unit == "in" else value


def ask_dial(ses: Session, what: str, units: str, expect_mm: float | None = None,
             allow_zero: bool = False) -> float:
    """Ask for a dial reading; returns millimetres (always >= 0).

    Typing 's' skips the step.  Wildly unexpected numbers are double-checked.
    """
    unit_word = "inches" if units == "in" else "millimetres"
    example = "0.193" if units == "in" else "4.9"
    say(ses, _c("1", f" {what}"))
    say(ses, f"   Type the NUMBER ONLY, in {unit_word} (example: {example}).")
    say(ses, "   Ignore any minus sign - we only need how FAR it moved.")
    say(ses, "   (If you want to type the other unit, add 'mm' or 'in' after "
             "the number.  Type 's' to skip this step.)")
    while True:
        raw = input(_c("1;32", f" >>> Dial reading ({unit_word}): ")).strip()
        ses.text(f"ASK {what} -> {raw!r}")
        if raw.lower() in ("s", "skip"):
            raise Skip()
        try:
            mm = abs(parse_length_mm(raw, units))
        except ValueError:
            warn(ses, "That is not a number.  Example of a good answer: "
                      f"{example}")
            continue
        if mm == 0 and not allow_zero:
            if not confirm(ses, "You typed zero - did the slide really not "
                                "move at all?", default_yes=False):
                continue
        if expect_mm and mm > 0 and not (expect_mm / 12 <= mm <= expect_mm * 12):
            shown = (f"{mm / MM_PER_IN:.4f} in" if units == "in"
                     else f"{mm:.3f} mm")
            if not confirm(ses, f"{shown} is very different from what was "
                                "expected.  Is that really what the dial shows?"):
                continue
        return mm


def ask_turns(ses: Session, revs: float) -> float:
    say(ses, _c("1", " Did the mark on the handwheel come back to EXACTLY where "
                     "it started?"))
    say(ses, f"   Press ENTER if yes (exactly {revs:g} turn).")
    say(ses, "   If not, type how many turns you really made, e.g. 0.9 or 1.1.")
    while True:
        raw = input(_c("1;32", " >>> Turns made [ENTER = exactly "
                               f"{revs:g}]: ")).strip()
        ses.text(f"ASK turns -> {raw!r}")
        if not raw:
            return revs
        try:
            v = float(raw)
            if 0.2 <= v <= 5:
                return v
        except ValueError:
            pass
        warn(ses, "Please type a number between 0.2 and 5, e.g. 1 or 0.95.")


def wait_enter_live(status_fn=None) -> None:
    """Wait for Enter while repainting ONE status line (instructions above stay)."""
    done = threading.Event()

    def _wait() -> None:
        try:
            input()
        finally:
            done.set()

    threading.Thread(target=_wait, daemon=True).start()
    while not done.wait(0.1):
        if status_fn:
            sys.stdout.write("\r\033[K " + status_fn())
            sys.stdout.flush()
    sys.stdout.write("\r\033[K")
    sys.stdout.flush()


def fmt_len(mm: float, units: str) -> str:
    return f"{mm / MM_PER_IN:+.4f} in" if units == "in" else f"{mm:+.3f} mm"


# ── Axis helper ──────────────────────────────────────────────────────────────

class Axis:
    def __init__(self, name: str, hw, state) -> None:
        self.name = name.upper()
        self.key = name.lower()
        self.hw, self.state = hw, state
        self.enc = hw.get_x_encoder if self.key == "x" else hw.get_z_encoder
        self._step = hw.x_step if self.key == "x" else hw.z_step
        if self.key == "x":
            self.title = "X axis (cross-slide, moves toward/away from you)"
            self.wheel = "X handwheel (the cross-slide wheel)"
            self.slide = "cross-slide"
        else:
            self.title = "Z axis (carriage, moves along the bed)"
            self.wheel = "Z handwheel (the carriage wheel)"
            self.slide = "carriage"

    @property
    def enc_per_rev(self) -> float:
        return getattr(cfg, f"{self.name}_ENC_CNT_PER_REV")

    @property
    def pitch(self) -> float:
        return getattr(cfg, f"{self.name}_PITCH")

    @property
    def mtr_cnt(self) -> float:
        return getattr(cfg, f"{self.name}_MTR_CNT_PER_REV")

    @property
    def count_adj_inv(self) -> float:
        return getattr(cfg, f"{self.name}_COUNT_ADJ_INV")

    @property
    def handwheel_mm(self) -> float:
        return getattr(cfg, f"{self.name}_HANDWHEEL")

    @property
    def steps_per_mm(self) -> float:
        return self.mtr_cnt / self.pitch

    @property
    def pos(self) -> int:
        return getattr(self.state, f"mtr_pos_{self.key}")

    def dro_mm(self, steps: float) -> float:
        return steps / self.steps_per_mm

    def move_steps(self, steps: int, rate_sps: float, ramp: int = 300) -> None:
        """Move an exact number of steps, one at a time, ramping up and down."""
        n = abs(steps)
        sign = 1 if steps > 0 else -1
        slow = max(200.0, rate_sps / 5.0)
        t_next = time.perf_counter()
        for i in range(n):
            edge = min(i, n - 1 - i)
            rate = rate_sps if edge >= ramp else slow + (rate_sps - slow) * edge / ramp
            self._step(sign)
            t_next += 1.0 / rate
            delay = t_next - time.perf_counter()
            if delay > 0.0015:
                time.sleep(delay - 0.001)
            while time.perf_counter() < t_next:
                pass


def move_pulse_train(ax: "Axis", steps: int, rate_sps: float,
                     accel: float = 20000.0) -> None:
    """Move exactly *steps* with the SAME hardware-timed pulse path the jog and
    half-nut use (10 ms segments, trapezoid speed profile); X or Z."""
    hw = ax.hw
    room, queue, busy = (getattr(hw, f"{ax.key}_train_{n}") for n in ("room", "queue", "busy"))
    forward = steps > 0
    left, rate, seg = abs(steps), 0.0, 0.010
    sched_end = time.perf_counter()
    while left > 0:
        now = time.perf_counter()
        if sched_end - now > 0.025 or room() <= 0:
            time.sleep(0.001)
            continue
        brake = (rate * rate) / (2.0 * accel)          # steps needed to stop
        if left <= brake + 1:
            rate = max(200.0, rate - accel * seg)
        else:
            rate = min(rate_sps, max(200.0, rate + accel * seg))
        count = min(left, max(1, round(rate * seg)))
        period_us = max(40, round(1e6 / rate))
        if not queue(count, period_us, forward):
            time.sleep(0.001)
            continue
        sched_end = max(sched_end, now) + count * period_us * 1e-6
        left -= count
    while busy():
        time.sleep(0.002)


def config_snapshot() -> dict:
    keys = [
        "Z_MTR_PULLEY", "Z_SCR_PULLEY", "Z_SCR_PITCH", "Z_HANDWHEEL",
        "Z_ENC_CNT_PER_REV", "Z_MTR_CNT_PER_REV", "Z_STEPS_PER_MM_CAL", "Z_PITCH",
        "Z_COUNT_ADJ_INV", "X_MTR_PULLEY", "X_SCR_PULLEY", "X_SCR_PITCH",
        "X_HANDWHEEL", "X_ENC_CNT_PER_REV", "X_MTR_CNT_PER_REV",
        "X_STEPS_PER_MM_CAL", "X_PITCH", "X_COUNT_ADJ_INV", "STEP_PULSE_US",
        "STEP_GAP_US", "JOG_MAX_BACKLOG_REVS", "GPIO_X_ENC_A", "GPIO_X_ENC_B",
        "GPIO_Z_ENC_A", "GPIO_Z_ENC_B",
    ]
    return {k: getattr(cfg, k, None) for k in keys}


class Progress:
    def __init__(self, total: int) -> None:
        self.total, self.n = total, 0

    def next(self) -> str:
        self.n += 1
        return f"STEP {self.n} of {self.total}"


def dial_setup_steps(ax: Axis, units: str) -> list[str]:
    return [
        f"Put the dial indicator so its plunger touches the {ax.slide}, "
        "pointing along its direction of travel (the dial needle must be able "
        "to move freely both ways).",
        "Twist the dial's outer ring so the needle points to ZERO.",
        "Do not move the dial or its magnetic base during this step.",
    ]


# ── Tests ────────────────────────────────────────────────────────────────────

def test_handwheel(ses: Session, ax: Axis, prog: Progress, units: str,
                   revs: float, trials: int) -> None:
    st = ax.state
    setattr(st, f"jog_ratio_{ax.key}", 1.0)
    for direction in ("+", "-"):
        done = 0
        while done < trials:
            n = done + 1
            word = "UP" if direction == "+" else "DOWN"
            banner(ses, f"{prog.next()}   {ax.name} AXIS   Turn the handwheel "
                        f"{revs:g} full turn",
                   f"Handwheel test, direction {direction}, trial {n} of {trials}"
                   f"  -  the slide will follow your handwheel")
            say(ses, " WHY: we compare how far the SCREEN says the slide moved "
                     "with how far it\n"
                     " REALLY moved on your dial indicator.")
            todo(ses, "GET READY (do these now):", [
                *dial_setup_steps(ax, units),
                f"Put a mark (tape or marker) on the rim of the {ax.wheel} and "
                "note where it points (e.g. 12 o'clock).",
                "Keep your hands off the dial indicator after this.",
            ])
            press_enter(ses, "Dial is at ZERO and mark is noted - start")
            enc0, pos0 = ax.enc(), ax.pos

            def live() -> str:
                d_enc, d_pos = ax.enc() - enc0, ax.pos - pos0
                way = "UP  (+)" if d_pos > 0 else "DOWN(-)" if d_pos < 0 else "----"
                return (f"LIVE >> screen number going {way} | "
                        f"{fmt_len(ax.dro_mm(d_pos), units)} | encoder "
                        f"{d_enc:+d} | motor {d_pos:+d}")

            say(ses, _c("1;35", f" GO!  Slowly turn the {ax.wheel} ONE FULL TURN "
                                f"so the number goes {word}."))
            say(ses, f"      Stop when the mark is back exactly where it started."
                     "  Then press ENTER.")
            say(ses, "      (The line below changes by itself - that is normal.)")
            wait_enter_live(live)
            time.sleep(0.8)   # let the motor catch up with the handwheel
            enc1, pos1 = ax.enc(), ax.pos
            d_enc, d_pos = enc1 - enc0, pos1 - pos0
            got = "+" if d_pos > 0 else "-" if d_pos < 0 else "0"
            say(ses, f" Recorded: encoder {d_enc:+d} counts, motor {d_pos:+d} "
                     f"steps, screen would show {fmt_len(ax.dro_mm(d_pos), units)}")
            if got != direction:
                warn(ses, f"The screen number went {'UP' if got == '+' else 'DOWN' if got == '-' else 'nowhere'}, "
                          f"but we needed it to go {word}.")
                warn(ses, "Let's repeat this step - turn the OTHER way this time.")
                ses.data("handwheel_discarded", axis=ax.key, expected=direction,
                         d_enc=d_enc, d_steps=d_pos)
                continue
            say(ses, "")
            try:
                turned = ask_turns(ses, revs)
                say(ses, "")
                actual = ask_dial(
                    ses, f"Now LOOK at the dial indicator.  How far did the "
                         f"{ax.slide} move from ZERO?", units,
                    expect_mm=abs(ax.dro_mm(d_pos)) or None)
            except Skip:
                say(ses, " Step skipped.")
                done += 1
                continue
            ses.data("handwheel", axis=ax.key, direction=direction,
                     revs_commanded=revs, revs_actual=turned, d_enc=d_enc,
                     d_steps=d_pos,
                     expected_steps=round(d_enc / ax.count_adj_inv, 1),
                     dro_mm=ax.dro_mm(d_pos), actual_mm=actual)
            say(ses, _c("1;32", " Saved.  Thank you!"))
            done += 1


def test_motor(ses: Session, ax: Axis, prog: Progress, units: str, steps: int,
               preload: int, rate: float) -> None:
    for direction in ("+", "-"):
        sign = 1 if direction == "+" else -1
        banner(ses, f"{prog.next()}   {ax.name} AXIS   Computer moves the "
                    f"{ax.slide} by itself",
               f"Motor test, direction {direction}  -  DO NOT TOUCH the handwheel")
        say(ses, " WHY: the computer sends an exact number of motor steps and "
                 "you tell us how far\n"
                 " the slide REALLY travelled.  This gives the true distance "
                 "per motor step.")
        todo(ses, "GET READY (do these now):", [
            *dial_setup_steps(ax, units),
            f"Make sure the {ax.slide} has at least "
            f"{max(25.0, 3 * abs(ax.dro_mm(steps))) / MM_PER_IN:.1f} in "
            f"({max(25.0, 3 * abs(ax.dro_mm(steps))):.0f} mm) of free travel in "
            f"the '{direction}' direction, and the dial indicator can follow it.",
            "Keep your hands and tools clear of the moving parts.",
        ])
        say(ses, f" The slide will first creep a little in '{direction}' to take "
                 "up the looseness in the screw,")
        say(ses, " then you zero the dial, and then it makes the main move.")
        press_enter(ses, "Area is clear - start the small take-up move")
        ax.move_steps(sign * preload, rate)
        say(ses, " Take-up move done.  Now set the dial indicator needle to "
                 "ZERO (twist the outer ring).")
        press_enter(ses, "Dial is at ZERO - start the MAIN move")
        say(ses, _c("1;35", f" MOVING {steps} steps... "
                            f"(about {steps / rate + 1:.0f} seconds, don't touch)"))
        ax.move_steps(sign * steps, rate)
        say(ses, " Finished moving.")
        say(ses, "")
        try:
            actual = ask_dial(
                ses, f"LOOK at the dial indicator.  How far did the "
                     f"{ax.slide} move from ZERO?", units,
                expect_mm=abs(ax.dro_mm(steps)) or None)
        except Skip:
            say(ses, " Step skipped.")
            continue
        ses.data("motor", axis=ax.key, direction=direction, steps=steps,
                 actual_mm=actual, steps_per_mm=steps / actual)
        say(ses, _c("1;32", " Saved.  Thank you!"))


def test_backlash(ses: Session, ax: Axis, prog: Progress, units: str, steps: int,
                  preload: int, rate: float) -> None:
    for first in ("+", "-"):
        sign = 1 if first == "+" else -1
        banner(ses, f"{prog.next()}   {ax.name} AXIS   Looseness (backlash) check",
               f"The slide goes out '{first}' and then comes back to the start"
               "  -  DO NOT TOUCH the handwheel")
        say(ses, " WHY: a screw always has a little play.  We measure it so the "
                 "screen can be accurate.")
        todo(ses, "GET READY (do these now):", [
            *dial_setup_steps(ax, units),
            f"Keep the {ax.slide} clear to move in both directions.",
        ])
        press_enter(ses, "Area is clear - start the small take-up move")
        ax.move_steps(sign * preload, rate)
        say(ses, " Take-up move done.  Now set the dial indicator needle to ZERO.")
        press_enter(ses, "Dial is at ZERO - start the out-and-back move")
        say(ses, _c("1;35", " MOVING out and back... (don't touch)"))
        ax.move_steps(sign * steps, rate)
        time.sleep(0.3)
        ax.move_steps(-sign * steps, rate)
        say(ses, " Finished.  The slide is back at its starting point (in motor "
                 "steps).")
        say(ses, " If the needle is back exactly on ZERO, type 0.")
        say(ses, "")
        try:
            res = ask_dial(
                ses, "LOOK at the dial indicator.  How far is the needle from "
                     "ZERO now?", units, allow_zero=True)
        except Skip:
            say(ses, " Step skipped.")
            continue
        ses.data("backlash", axis=ax.key, first=first, steps=steps,
                 residual_mm=res)
        say(ses, _c("1;32", " Saved.  Thank you!"))


def test_rate(ses: Session, ax: Axis, prog: Progress, units: str,
              steps: int, preload: int) -> None:
    """Same number of steps at different speeds / pulse paths."""
    runs = [("software", 300), ("software", 1500)]
    if getattr(ax.hw, f"supports_{ax.key}_pulse_train", False):
        runs += [("pulse-train", 300), ("pulse-train", 1000),
                 ("pulse-train", 3000), ("pulse-train", 8000)]
    direction = 1
    for path, rate in runs:
        d = "+" if direction > 0 else "-"
        banner(ses, f"{prog.next()}   {ax.name} AXIS   Speed test: {steps} steps "
                    f"at {rate} steps/second",
               f"Computer moves the {ax.slide} by itself ('{d}' direction)  -  "
               "DO NOT TOUCH the handwheel")
        say(ses, " WHY: the same number of steps should always move the slide the "
                 "same distance.\n If the distance changes with speed, the drive "
                 "is losing or adding steps.")
        todo(ses, "GET READY (do these now):", [
            *dial_setup_steps(ax, units),
            f"Make sure the {ax.slide} has about 25 mm (1 inch) of free travel in "
            f"the '{d}' direction.",
            "Keep your hands and tools clear of the moving parts.",
            "WATCH and LISTEN to the motor while it moves (vibration / buzzing).",
        ])
        press_enter(ses, "Area is clear - start the small take-up move")
        ax.move_steps(direction * preload, 800)
        say(ses, " Take-up move done.  Now set the dial indicator needle to ZERO.")
        press_enter(ses, "Dial is at ZERO - start the MAIN move")
        say(ses, _c("1;35", f" MOVING {steps} steps at {rate} steps/s... "
                            f"(about {steps / rate + 1:.0f} s, don't touch)"))
        if path == "pulse-train":
            move_pulse_train(ax, direction * steps, rate)
        else:
            ax.move_steps(direction * steps, rate)
        say(ses, " Finished moving.")
        say(ses, "")
        try:
            vib = confirm(ses, "Did the motor vibrate, buzz or shake during that "
                               "move?", default_yes=False)
            actual = ask_dial(
                ses, f"LOOK at the dial indicator.  How far did the {ax.slide} "
                     "move from ZERO?", units, expect_mm=None)
        except Skip:
            say(ses, " Step skipped.")
            direction = -direction
            continue
        ses.data("rate", axis=ax.key, path=path, rate_sps=rate, steps=steps,
                 direction=d, actual_mm=actual, steps_per_mm=steps / actual,
                 vibrated=vib)
        say(ses, _c("1;32", " Saved.  Thank you!"))
        direction = -direction


# ── Analysis ─────────────────────────────────────────────────────────────────

def _mean(xs):
    return statistics.mean(xs) if xs else None


def summarize(records: list[dict], units: str = "in") -> list[str]:
    """Build the human summary + suggested config lines from DATA records."""
    out: list[str] = []
    snap = next((r for r in records if r["kind"] == "config"), {}).get("values", {})
    for key in ("x", "z"):
        K = key.upper()
        hw = [r for r in records if r["kind"] == "handwheel" and r["axis"] == key]
        mt = [r for r in records if r["kind"] == "motor" and r["axis"] == key]
        bl = [r for r in records if r["kind"] == "backlash" and r["axis"] == key]
        rt0 = [r for r in records if r["kind"] == "rate" and r["axis"] == key]
        if not (hw or mt or bl or rt0):
            continue
        out.append(f"\n----- {K} AXIS -----")
        pitch = snap.get(f"{K}_PITCH")
        mtr_cnt = snap.get(f"{K}_MTR_CNT_PER_REV")
        cfg_spmm = (mtr_cnt / pitch) if (pitch and mtr_cnt) else None
        target_mm = snap.get(f"{K}_HANDWHEEL")

        enc_rev = _mean([abs(r["d_enc"]) / r["revs_actual"] for r in hw])
        act_rev = _mean([abs(r["actual_mm"]) / r["revs_actual"] for r in hw])
        dro_rev = _mean([abs(r["dro_mm"]) / r["revs_actual"] for r in hw])
        steps_rev = _mean([abs(r["d_steps"]) / r["revs_actual"] for r in hw])
        lost = _mean([abs(r["d_steps"]) / abs(r["expected_steps"])
                      for r in hw if r["expected_steps"]])

        if hw:
            out.append("Handwheel (per revolution):")
            for d in ("+", "-"):
                rows = [r for r in hw if r["direction"] == d]
                if rows:
                    out.append(
                        f"  {d}: encoder {_mean([abs(r['d_enc'])/r['revs_actual'] for r in rows]):.1f} "
                        f"counts | DRO {_mean([abs(r['dro_mm'])/r['revs_actual'] for r in rows])/MM_PER_IN:.4f} in "
                        f"| REAL {_mean([abs(r['actual_mm'])/r['revs_actual'] for r in rows])/MM_PER_IN:.4f} in "
                        f"({len(rows)} trial(s))")
            out.append(f"  mean: {enc_rev:.1f} encoder counts/rev, "
                       f"DRO {dro_rev / MM_PER_IN:.4f} in, REAL {act_rev / MM_PER_IN:.4f} in, "
                       f"DRO/real = {dro_rev / act_rev:.3f}")
            if lost is not None and abs(lost - 1) > 0.03:
                out.append(f"  NOTE: motor steps were {lost:.2f}x the steps the "
                           "encoder counts should give - the jog backlog cap or "
                           "step rate is dropping/adding steps.")

        spmm_motor = None
        if mt:
            vals = [r["steps_per_mm"] for r in mt if r["steps_per_mm"]]
            spmm_motor = _mean(vals)
            out.append("Motor open-loop:")
            for d in ("+", "-"):
                v = [r["steps_per_mm"] for r in mt if r["direction"] == d and r["steps_per_mm"]]
                if v:
                    out.append(f"  {d}: {_mean(v):.3f} steps/mm ({len(v)} trial(s))")
            spread = (max(vals) - min(vals)) / spmm_motor * 100 if len(vals) > 1 else 0
            out.append(f"  mean {spmm_motor:.3f} steps/mm "
                       f"(config assumes {cfg_spmm:.3f}; spread {spread:.1f}%)")

        spmm_hw = None
        if hw:
            spmm_hw = _mean([abs(r["d_steps"]) / abs(r["actual_mm"])
                             for r in hw if r["actual_mm"]])
            out.append(f"Steps/mm implied by the handwheel test: {spmm_hw:.3f}")

        spmm = spmm_motor or spmm_hw
        if bl:
            res = [abs(r["residual_mm"]) for r in bl]
            bl_mm = _mean(res)
            bl_steps = bl_mm * spmm if spmm else None
            out.append(f"Backlash: {bl_mm / MM_PER_IN:.4f} in ({bl_mm:.3f} mm"
                       + (f", ~{bl_steps:.0f} steps)" if bl_steps else ")"))

        rt = [r for r in records if r["kind"] == "rate" and r["axis"] == key]
        if rt:
            out.append("Speed test (same steps, different speed):")
            for r in rt:
                out.append(f"  {r['path']:11s} {r['rate_sps']:5.0f} steps/s "
                           f"{r['direction']}: {r['steps_per_mm']:7.1f} steps/mm"
                           + ("   VIBRATED" if r["vibrated"] else ""))
            vals = [r["steps_per_mm"] for r in rt]
            spread = (max(vals) - min(vals)) / _mean(vals) * 100
            if spread > 10:
                out.append(f"  >> Distance per step changes {spread:.0f}% with "
                           "speed/path: the drive is losing or adding steps. "
                           "This is NOT a calibration problem - fix the pulse "
                           "signal / drive settings first.")
            else:
                out.append(f"  >> Consistent within {spread:.0f}%: a single "
                           f"calibration value is valid ({_mean(vals):.1f} steps/mm).")
            if not spmm_motor:
                spmm_motor = _mean(vals)
                spmm = spmm_motor
        out.append("Suggested config.py lines:")
        if spmm:
            out.append(f"  {K}_STEPS_PER_MM_CAL = {spmm:.3f}")
        if enc_rev:
            out.append(f"  {K}_ENC_CNT_PER_REV = {round(enc_rev)}")
        if spmm and target_mm:
            out.append(f"  -> 1 handwheel rev at 1x then moves the machine "
                       f"{target_mm / MM_PER_IN:.4f} in and the DRO shows the "
                       "same distance.")
        if steps_rev and act_rev:
            out.append(f"  (today: {steps_rev:.0f} motor steps per rev -> "
                       f"{act_rev / MM_PER_IN:.4f} in real)")
    return out


def summarize_file(path: str, units: str = "in") -> None:
    records = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("DATA "):
                records.append(json.loads(line[5:]))
    print("\n".join(summarize(records, units)))


# ── Main ─────────────────────────────────────────────────────────────────────

def create_hardware():
    try:
        from hal.rpi5_interface import Rpi5Interface
        hw = Rpi5Interface()
        hw.initialise()
        return hw
    except Exception as exc:
        sys.exit(f"Could not open the hardware ({exc}).\n"
                 "Is the lathe app still running? Close it first.")


def welcome(ses: Session, axes: tuple, total: int, units: str) -> None:
    banner(ses, "MbW LATHE CALIBRATION", "Follow each screen.  There are no "
                                         "wrong answers - just type what you see.")
    say(ses, f" You will do {total} short steps "
             f"({', '.join(a.upper() for a in axes)} axis).  About "
             f"{total * 1.5:.0f} minutes.")
    say(ses, " For each step the screen tells you what to do, then asks for ONE "
             "number")
    say(ses, " that you read from the dial indicator.")
    todo(ses, "BEFORE WE START - please check:", [
        "The lathe application is CLOSED (this tool takes over the controls).",
        "Motor power is ON and the spindle is OFF / stopped.",
        "You have a dial indicator on a magnetic base, and a marker or tape.",
        "Each slide has at least 25 mm (1 inch) of free travel in BOTH "
        "directions, with nothing in the way.",
        "The E-stop is within reach.  You can also press Ctrl+C here to stop at "
        "any time.",
    ])
    say(ses, f" Numbers you type are in {'INCHES' if units == 'in' else 'MILLIMETRES'}"
             " (change with --units).")
    say(ses, " Typing 's' at a dial-reading question skips that step.")
    if not confirm(ses, "Everything above is true.  Ready to begin?"):
        raise KeyboardInterrupt


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--axis", choices=("x", "z", "both"), default="both")
    ap.add_argument("--units", choices=("in", "mm"), default="in",
                    help="unit for the numbers you type (default: in)")
    ap.add_argument("--revs", type=float, default=1.0,
                    help="handwheel turns per handwheel step (default 1)")
    ap.add_argument("--trials", type=int, default=2,
                    help="handwheel repeats per direction (default 2)")
    ap.add_argument("--rate", type=float, default=1500.0,
                    help="motor test speed in steps/second (default 1500)")
    ap.add_argument("--rate-test", action="store_true",
                    help="only run the speed test (same steps at different speeds)")
    ap.add_argument("--summarize", metavar="LOGFILE",
                    help="print the results of an existing calibration log")
    args = ap.parse_args(argv)

    if args.summarize:
        summarize_file(args.summarize, args.units)
        return

    # The app's debug logging prints every encoder event and would bury the
    # instructions, so keep the console clean (the tool has its own log file).
    os.environ["LATHE_DEBUG_HAL"] = "0"
    cfg.DEBUG_HAL = False
    cfg.LOG_TO_CONSOLE = False
    cfg.LOG_TO_FILE = False

    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    os.makedirs(os.path.join(_BASE, "logs"), exist_ok=True)
    ses = Session(os.path.join(_BASE, "logs", f"calibration_{stamp}.log"))
    ses.text(f"MbW calibration session {stamp}")
    ses.data("config", values=config_snapshot(), units=args.units,
             args=vars(args))

    from core.motion_controller import MotionController
    from core.state_manager import get_state

    axes = ("x", "z") if args.axis == "both" else (args.axis,)
    if args.rate_test:
        per_axis = 6
        prog = Progress(per_axis * len(axes) if args.axis == "both" else per_axis)
    else:
        per_axis = 2 * args.trials + 2 + 2
        prog = Progress(per_axis * len(axes))

    hw = create_hardware()
    state = get_state()
    state.mode = 0
    state.estop = False
    mc = MotionController(hw)

    try:
        welcome(ses, axes, prog.total, args.units)
        for key in axes:
            ax = Axis(key, hw, state)
            banner(ses, f"PART: {ax.title}")
            say(ses, f" Today's settings: {ax.enc_per_rev} encoder counts per "
                     f"turn, {ax.steps_per_mm:.2f} motor steps per mm.")
            say(ses, f" Each step below is numbered ({prog.total} in total).")
            if args.rate_test:
                rate_steps = 3000 if key == "z" else 1000
                test_rate(ses, ax, prog, args.units, rate_steps, 400)
                continue
            mc.start()
            try:
                test_handwheel(ses, ax, prog, args.units, args.revs, args.trials)
            finally:
                mc.stop()
            steps = int(round(5.0 * ax.steps_per_mm))      # ~5 mm by config
            preload = 400
            test_motor(ses, ax, prog, args.units, steps, preload, args.rate)
            test_backlash(ses, ax, prog, args.units, max(500, steps // 4),
                          preload, args.rate)
    except (KeyboardInterrupt, EOFError):
        say(ses, "\n Stopped by operator (data so far is kept).")
    finally:
        try:
            mc.stop()
        except Exception:
            pass
        try:
            hw.shutdown()
        except Exception:
            pass

    banner(ses, "ALL DONE - RESULTS")
    for line in summarize(ses.records, args.units):
        say(ses, line)
    say(ses, "")
    say(ses, _c("1;32", " NEXT: send this file back so the settings can be "
                        "corrected:"))
    say(ses, f"       {ses.path}")
    ses.close()


if __name__ == "__main__":
    main()
