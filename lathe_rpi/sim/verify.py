"""
Verification of the simulated (or real) cuts
============================================
Two independent sources are checked:

* **Tool path** (simulator only): the physical carriage positions recorded by
  ``RecordingSim`` against the spindle angle.  This is what the part would look
  like: thread pitch, groove registration between passes, flank infeed, final
  depth, profile / arc shape, gouges, feed rate.
* **Log** (simulator *and* real machine): the trace records (``thread.plan``,
  ``thread.pass``, ``thread.sync``, ``profile.*``, ``radius.*``, ``halfnut.feed``,
  ``motion.fault``).  Each plan is recomputed from first principles and every
  pass is checked against it, so a log from the Pi can be verified with
  ``python sim_run.py --verify-log logs/lathe.log``.

Every check is a ``Check(name, expected, measured, ok)``; the report prints them
as a PASS/FAIL table.
"""

from __future__ import annotations

import json
import math
import statistics
from bisect import bisect_right
from dataclasses import asdict, dataclass, field
from typing import Iterable, Optional

import config as cfg
from log_setup import TRACE_PREFIXES, parse_kv
from modes.threading_mode import SCRATCH_DEPTH_MM, THREAD_TABLE

# Tolerances (mm unless noted).  One X count is ~0.005 mm, one Z count ~0.0015 mm.
TOL_PITCH_REL = 0.003        # pitch error, fraction of pitch
TOL_GROOVE_MM = 0.03         # spread of the groove position between passes
TOL_FOLLOW_MM = 0.12         # 95th percentile following error inside a pass (lag behind the spindle)
TOL_FLANK_DEG = 1.0          # compound infeed angle
TOL_AREA = 0.12              # degressive infeed: equal chip area per pass (fraction)
TOL_SHAPE_MM = 0.012         # profile / arc tool path vs. the programmed shape
TOL_SIZE_MM = 0.006          # finished radius
FEED_MIN, FEED_MAX = 0.85, 1.10
LAG_LIMIT_MS = 20.0          # log check: worst lag behind the spindle in a pass


@dataclass
class Check:
    name: str
    expected: str
    measured: str
    ok: bool
    group: str = "path"      # "setup" | "path" | "log"


@dataclass
class JobReport:
    name: str
    title: str
    kind: str
    seconds: float = 0.0
    error: str = ""
    checks: list[Check] = field(default_factory=list)
    facts: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.error and bool(self.checks) and all(c.ok for c in self.checks)

    def add(self, group: str, name: str, ok: bool, expected: str, measured: str) -> None:
        self.checks.append(Check(name, expected, measured, bool(ok), group))


# ── helpers ───────────────────────────────────────────────────────────────────

def val(s: str):
    """Value of a KV field: number, (nested) list or plain string."""
    try:
        return json.loads(s)
    except (ValueError, TypeError):
        return s


def parse_records(lines: Iterable[str]) -> list[tuple[Optional[float], str, dict]]:
    """Trace records from log lines (no time stamps: None)."""
    out = []
    for line in lines:
        if ": " not in line:
            continue
        event, kv = parse_kv(line.rstrip("\n"))
        if event.startswith(TRACE_PREFIXES):
            out.append((None, event, {k: val(v) for k, v in kv.items()}))
    return out


def typed(records) -> list[tuple[float, str, dict]]:
    return [(t, e, {k: val(v) if isinstance(v, str) else v for k, v in kv.items()}) for t, e, kv in records]


class SpindleClock:
    """Spindle revolutions as a function of time, from the true revolution times."""

    def __init__(self, rev_times: list[float]) -> None:
        self.t = list(rev_times)

    def revs(self, t: float) -> float:
        ts = self.t
        i = min(max(bisect_right(ts, t) - 1, 0), len(ts) - 2)
        return i + (t - ts[i]) / (ts[i + 1] - ts[i])


def _wrap(v: float, period: float) -> float:
    return (v + period / 2) % period - period / 2


def _p95(vals: list[float]) -> float:
    s = sorted(vals)
    return s[min(len(s) - 1, int(0.95 * len(s)))] if s else 0.0


def _window(samples, t0: float, t1: float):
    return [s for s in samples if t0 < s[0] <= t1]


def _last_before(samples, t: float):
    i = bisect_right([s[0] for s in samples], t) - 1
    return samples[i] if i >= 0 else None


def _ok_mm(v: float) -> str:
    return f"{v:.4f} mm"


def depth_nominal(size: str, od_meas: float) -> float:
    """OD surface to sharp-V root: (OD - PD)/2 + H/4, H = sqrt(3)/2 * P (ISO 68 / UN)."""
    _n, pitch, od, _tol, pd = next(t for t in THREAD_TABLE if t[0] == size)
    return od_meas / 2 + od / 2 - pd / 2 + math.sqrt(3) / 2 * pitch / 2


def degressive(total: float, nap: int, n: int) -> float:
    frac = math.sqrt(0.3) if n == 1 else math.sqrt(n - 1)
    return total * frac / math.sqrt(nap - 1)


# ── tool path checks ──────────────────────────────────────────────────────────

def verify_thread(rep: JobReport, job, mode, samples, traces, rev_times) -> None:
    s = mode.setup
    zc, xc = cfg.Z_STEPS_PER_MM, cfg.X_STEPS_PER_MM
    pitch = mode.thread_pitch_mm
    cpr = mode.counts_per_spindle_rev()
    z_sign = 1 if s.z_end > s.z_start else -1
    passes = [(t, kv) for t, e, kv in traces if e == "thread.pass"]
    syncs = [(t, kv) for t, e, kv in traces if e == "thread.sync"]
    clock = SpindleClock(rev_times)
    final_x = s.tip_pos + s.infeed_total

    rep.facts.update(size=job.size, pitch_mm=pitch, passes=len(s.schedule), rpm=round(mode._state.spindle_rpm),
                     depth_mm=round(-s.infeed_total / xc, 4), length_mm=round(abs(s.z_end - s.z_start) / zc, 3))
    rep.add("path", "Passes run", len(passes) == len(s.schedule) == len(syncs),
            f"{len(s.schedule)} (scratch + {s.nap} + {s.auto_spring} spring)", f"{len(passes)} cut, {len(syncs)} synced")

    nap = int(72 * pitch / 25.4) + 4
    rep.add("path", "Number of passes (72P/25.4 + 4)", s.nap == nap, str(nap), str(s.nap))
    dn = depth_nominal(job.size, s.od_meas_offset)
    rep.add("path", "Thread depth from OD (OD-PD)/2+H/4", abs(dn - s.depth_nominal_mm) < 1e-9,
            _ok_mm(dn), _ok_mm(s.depth_nominal_mm))

    # Final depth is anchored to the C391 touch, not the tip touch.
    x_exp = round(s.c391_offset - (cfg.THRD_C391 + dn) * xc)
    pass_x, pass_zfrom, pitches, phases, follow = [], [], [], [], []
    for k, ((tp, kv), (ts, _sk)) in enumerate(zip(passes, syncs)):
        win = _window(samples, tp, ts)
        before = _last_before(samples, tp)
        if not win or before is None:
            continue
        x_cut = statistics.median(p[2] for p in win)
        pass_x.append(x_cut)
        pass_zfrom.append(before[1])
        _label, infeed, offset = s.schedule[k]
        # Pitch: least squares Z (counts) against spindle revolutions.
        rv = [clock.revs(p[0]) for p in win]
        zs = [p[1] for p in win]
        if len(win) > 4:
            mr, mz = statistics.fmean(rv), statistics.fmean(zs)
            slope = (sum((a - mr) * (b - mz) for a, b in zip(rv, zs))
                     / sum((a - mr) ** 2 for a in rv))
            pitches.append(abs(slope) / zc)
        # Groove phase: Z minus where the spindle says it should be, flank shift removed.
        e = [_wrap(z - z_sign * cpr * r - z_sign * offset, cpr) for z, r in zip(zs, rv)]
        ref = phases[0] if phases else e[len(e) // 2]
        e = [ref + _wrap(v - ref, cpr) for v in e]
        med = statistics.median(e)
        phases.append(med)
        follow += [abs(v - med) for v in e]

    if pass_x:
        worst = max(abs(x - (s.tip_pos + d)) for x, (_l, d, _o) in zip(pass_x, s.schedule))
        rep.add("path", "Infeed X of every pass", worst <= 1, "tip + schedule (+/-1 count)",
                f"worst {worst:.0f} count ({worst / xc:.4f} mm)")
        rep.add("path", "Final thread depth (from C391 touch)", abs(pass_x[-1] - x_exp) <= 1,
                _ok_mm((s.tip_pos - x_exp) / xc) + " below tip touch",
                _ok_mm((s.tip_pos - pass_x[-1]) / xc))
    lowest = min((p[2] for p in _run_samples(samples, traces, "thread.plan")), default=final_x)
    rep.add("path", "No cut below full depth", lowest >= final_x - 1, f"X >= {final_x / xc:.4f} mm",
            f"min X {lowest / xc:.4f} mm")

    # Degressive infeed: depth^2 grows linearly, so every pass removes the same chip area;
    # pass 1 is reduced to 0.3 of it (entry), which leaves 0.7 for pass 2.
    reals = [s.tip_pos - x for x in pass_x[1:s.nap + 1]]
    if len(reals) == s.nap:
        tot2 = (s.infeed_total ** 2) / (s.nap - 1)
        areas = [reals[0] ** 2] + [reals[i] ** 2 - reals[i - 1] ** 2 for i in range(1, len(reals))]
        share = [0.3, 0.7] + [1.0] * (len(areas) - 2)
        dev = max(abs(a / (tot2 * f) - 1) for a, f in zip(areas, share))
        rep.add("path", "Equal chip area per pass (0.3, 0.7, 1, 1 ...)", dev <= TOL_AREA,
                f"+/-{TOL_AREA:.0%}", f"worst {dev:.1%}")

    # Compound infeed: Z shift / remaining depth = tan(THRD_ANG) on passes with real depth left.
    angles = []
    for k, (x, zf) in enumerate(zip(pass_x, pass_zfrom)):
        remaining = (x - final_x) / xc
        if remaining >= 0.15:
            angles.append(math.degrees(math.atan(abs(zf - s.z_start) / zc / remaining)))
    if angles:
        worst = max(abs(a - cfg.THRD_ANG) for a in angles)
        rep.add("path", "Flank infeed angle", worst <= TOL_FLANK_DEG, f"{cfg.THRD_ANG:g} deg",
                f"{min(angles):.2f} .. {max(angles):.2f} deg")

    if pitches:
        worst = max(abs(p / pitch - 1) for p in pitches)
        rep.add("path", "Pitch (Z per spindle rev)", worst <= TOL_PITCH_REL,
                f"{pitch:g} mm +/-{TOL_PITCH_REL:.1%}", f"{min(pitches):.4f} .. {max(pitches):.4f} mm")
    if phases:
        spread = (max(phases) - min(phases)) / zc
        rep.add("path", "Every pass in the same groove", spread <= TOL_GROOVE_MM, f"spread <= {TOL_GROOVE_MM} mm",
                f"{spread:.4f} mm ({spread / pitch * 360:.1f} deg of spindle)")
        rep.add("path", "Following error (p95)", _p95(follow) / zc <= TOL_FOLLOW_MM, f"<= {TOL_FOLLOW_MM} mm",
                _ok_mm(_p95(follow) / zc))
    if passes and syncs:
        win = _window(samples, passes[-1][0], syncs[-1][0])
        if win:
            rep.add("path", "Thread runs to Z end", abs(win[-1][1] - s.z_end) <= 1, _ok_mm(s.z_end / zc),
                    _ok_mm(win[-1][1] / zc))


def _profile_floor(zs, xs, z: float) -> Optional[float]:
    best = None
    for z0, z1, x0, x1 in zip(zs, zs[1:], xs, xs[1:]):
        if min(z0, z1) <= z <= max(z0, z1):
            x = min(x0, x1) if z0 == z1 else x0 + (x1 - x0) * (z - z0) / (z1 - z0)
            best = x if best is None else min(best, x)
    return best


def _dist_polyline(zs, xs, z: float, x: float, zc: float, xc: float) -> float:
    best = math.inf
    for z0, z1, x0, x1 in zip(zs, zs[1:], xs, xs[1:]):
        ax, az = x0 / xc, z0 / zc
        bx, bz = (x1 - x0) / xc, (z1 - z0) / zc
        px, pz = x / xc - ax, z / zc - az
        L = bx * bx + bz * bz
        u = 0.0 if L == 0 else min(1.0, max(0.0, (px * bx + pz * bz) / L))
        best = min(best, math.hypot(px - u * bx, pz - u * bz))
    return best


def _feed(win, chord_mm: float = 0.05) -> float:
    """Feed (mm/min) along the path; chords skip the Z-then-X stair steps of the interpolator."""
    zc, xc = cfg.Z_STEPS_PER_MM, cfg.X_STEPS_PER_MM
    if len(win) < 2:
        return 0.0
    anchor, d, t_end = win[0], 0.0, win[0][0]
    for p in win[1:]:
        step = math.hypot((p[1] - anchor[1]) / zc, (p[2] - anchor[2]) / xc)
        if step >= chord_mm:
            d, anchor, t_end = d + step, p, p[0]
    return d / (t_end - win[0][0]) * 60.0 if t_end > win[0][0] else 0.0


def _run_samples(samples, traces, plan_event: str, retract: Optional[int] = None):
    """Samples of the automatic run: after the last plan record and (if given) after the
    first retract, so the operator's setup position (e.g. at the arc centre) is not counted."""
    plans = [t for t, e, _ in traces if e == plan_event]
    run = [p for p in samples if p[0] > plans[-1]] if plans else []
    if retract is not None:
        i = next((i for i, p in enumerate(run) if p[2] >= retract - 1), len(run))
        run = run[i:]
    return run


def _pass_windows(samples, traces, plan_event: str, pass_event: str):
    plans = [t for t, e, _ in traces if e == plan_event]
    passes = [(t, kv) for t, e, kv in traces if e == pass_event]
    t_prev = plans[-1] if plans else (samples[0][0] if samples else 0.0)
    out = []
    for t, kv in passes:
        out.append((kv, _window(samples, t_prev, t)))
        t_prev = t
    return out


def _cut_part(win, retract: int, z0: int):
    """The feed move of a pass: from the bottom of the plunge at z0 to the end of the window."""
    i0 = max((i for i, p in enumerate(win) if p[2] >= retract - 1), default=-1)
    after = win[i0 + 1:]
    j = next((i for i, p in enumerate(after) if p[1] != z0), len(after))
    return after[max(j - 1, 0):]


def verify_profile(rep: JobReport, job, mode, samples, traces) -> None:
    s = mode.setup
    zc, xc = cfg.Z_STEPS_PER_MM, cfg.X_STEPS_PER_MM
    n = s.num_points
    zs, xs = s.z_pos[:n], s.x_rad[:n]
    stock, doc, fin = s.stock_rad_cnt, s.cut_depth_cnt, s.fin_depth_cnt
    floor = min(xs) + fin
    rep.facts.update(points=n, passes=s.pass_total, doc_mm=round(doc / xc, 4), stock_r_mm=round(stock / xc, 3))

    z_err = max(abs(z / zc - jz) for z, (jz, _r) in zip(zs, job.points))
    x_err = max(abs(x / xc - jr) for x, (_z, jr) in zip(xs, job.points))
    rep.add("setup", "Handwheels reached the points", z_err <= 0.08 and x_err <= 0.03,
            "Z 0.08 / X 0.03 mm", f"Z {z_err:.4f} / X {x_err:.4f} mm")
    exp_passes = max(0, math.ceil((stock - floor) / doc)) + 1
    windows = _pass_windows(samples, traces, "profile.plan", "profile.pass")
    rep.add("path", "Passes", s.pass_total == exp_passes == len(windows),
            f"{exp_passes} (ceil(stock-floor)/DOC + finish)", f"{len(windows)} run")

    zlo, zhi = min(zs), max(zs)

    def in_material(p):
        return zlo <= p[1] <= zhi and p[2] < stock - 1

    worst_gouge = math.inf
    for p in _run_samples(samples, traces, "profile.plan", s.x_retract_cnt):
        if in_material(p):
            worst_gouge = min(worst_gouge, p[2] - _profile_floor(zs, xs, p[1]))
    rep.add("path", "No gouge below the profile", worst_gouge >= -2, ">= -2 counts (stair-step)",
            f"{worst_gouge:.0f} counts ({worst_gouge / xc:.4f} mm)" if worst_gouge < math.inf else "no cut")

    levels_ok, allow, steps, last_lo = True, math.inf, [], stock
    feeds = []
    for k, (kv, win) in enumerate(windows[:-1]):
        cut = _cut_part(win, s.x_retract_cnt, zs[0])
        if not cut:
            continue
        lo = min(p[2] for p in cut)
        levels_ok &= abs(lo - max(stock - (k + 1) * doc, floor)) <= 1
        allow = min(allow, min(p[2] - _profile_floor(zs, xs, p[1]) for p in cut))
        steps.append(last_lo - lo)
        last_lo = lo
        feeds.append(_feed(cut) / kv["feed_set"])
    rep.add("path", "Rough pass levels", levels_ok, "stock - k*DOC, floor at profile + finish", "ok" if levels_ok else "off")
    if allow < math.inf:
        rep.add("path", "Finish allowance left by roughing", allow >= fin - 2, _ok_mm(fin / xc), _ok_mm(allow / xc))
    if steps:
        rep.add("path", "Depth per rough pass <= DOC", max(steps) <= doc + 1, _ok_mm(doc / xc), _ok_mm(max(steps) / xc))

    if windows:
        kv, win = windows[-1]
        fin_path = _cut_part(win, s.x_retract_cnt, zs[0])
        dev = max((_dist_polyline(zs, xs, p[1], p[2], zc, xc) for p in fin_path), default=math.inf)
        rep.add("path", "Finish pass follows the profile", dev <= TOL_SHAPE_MM, f"<= {TOL_SHAPE_MM} mm", _ok_mm(dev))
        if fin_path:
            z_cov = min(abs(min(p[1] for p in fin_path) - zlo), abs(max(p[1] for p in fin_path) - zhi))
            rep.add("path", "Finish pass covers the full length", z_cov <= 2,
                    f"Z {zhi / zc:.3f} .. {zlo / zc:.3f} mm", f"within {z_cov / zc:.4f} mm")
            dias = []
            for z, x in zip(zs, xs):
                near = min(fin_path, key=lambda p: abs(p[1] - z))
                dias.append((2 * x / xc, 2 * near[2] / xc))
            worst = max(abs(a - b) for a, b in dias)
            rep.add("path", "Diameters at the points", worst <= 2 * 2 / xc,
                    " ".join(f"{a:.3f}" for a, _ in dias), " ".join(f"{b:.3f}" for _, b in dias))
            feeds.append(_feed(fin_path) / kv["feed_set"])
    if feeds:
        rep.add("path", "Feed rate (measured / set)", FEED_MIN <= min(feeds) and max(feeds) <= FEED_MAX,
                f"{FEED_MIN:.0%} .. {FEED_MAX:.0%}", f"{min(feeds):.0%} .. {max(feeds):.0%}")


def verify_radius(rep: JobReport, job, mode, samples, traces) -> None:
    s = mode.setup
    zc, xc = cfg.Z_STEPS_PER_MM, cfg.X_STEPS_PER_MM
    ext = s.arc_type == 1
    cz, cx = mode._path_centre(zc, xc)          # touch-point path centre: insert centre = DRO + r
    rp = mode.path_radius_mm()
    radii = s.pass_radii_mm
    doc = s.cut_depth_cnt / xc
    stock = s.stock_rad_cnt
    rep.facts.update(type="external" if ext else "internal", R_mm=s.arc_radius_mm, insert_mm=s.insert_rad_mm,
                     path_radius_mm=round(rp, 4), passes=len(radii), doc_mm=round(doc, 4))

    rep.add("setup", "Arc radius entered", abs(s.arc_radius_mm - job.radius_mm) < 1e-6, f"{job.radius_mm:g} mm",
            f"{s.arc_radius_mm:g} mm")
    rep.add("setup", "Handwheels reached the centre",
            abs(s.arc_centre_z / zc - job.centre[0]) <= 0.08 and abs(s.arc_centre_x / xc - job.centre[1]) <= 0.03,
            f"Z {job.centre[0]:g} X {job.centre[1]:g} mm",
            f"Z {s.arc_centre_z / zc:.4f} X {s.arc_centre_x / xc:.4f} mm")
    rp_exp = s.arc_radius_mm + s.insert_rad_mm if ext else s.arc_radius_mm - s.insert_rad_mm
    rep.add("path", "Tool centre path radius (R +/- insert)", abs(rp - rp_exp) < 1e-9, _ok_mm(rp_exp), _ok_mm(rp))
    above = (stock - s.arc_centre_x) / xc
    n_exp = (max(1, math.ceil((math.hypot(rp, max(above, 0.0)) - rp) / doc)) if ext
             else max(1, math.ceil((rp - max(0.0, -above)) / doc)))
    windows = _pass_windows(samples, traces, "radius.plan", "radius.pass")
    rep.add("path", "Passes", len(radii) == n_exp == len(windows), f"{n_exp}", f"{len(windows)} run")
    gaps = [abs(b - a) for a, b in zip(radii, radii[1:])]
    rep.add("path", "Radius step per pass <= DOC", not gaps or max(gaps) <= doc + 1e-9,
            _ok_mm(doc), _ok_mm(max(gaps)) if gaps else "single pass")

    def dist(p):
        return math.hypot((p[1] - cz) / zc, (p[2] - cx) / xc)

    worst, fin_d, feeds, end_err = 0.0, [], [], 0.0
    for (kv, win), r in zip(windows, radii):
        start = next((i for i, p in enumerate(win)
                      if abs(p[1] - (cz + r * zc)) <= 1 and abs(p[2] - cx) <= 1), None)
        if start is None:
            worst = math.inf
            continue
        arc = win[start:]
        worst = max(worst, max(abs(dist(p) - r) for p in arc))
        ez, ex = (cz, cx + r * xc) if ext else (cz - r * zc, cx)
        end_err = max(end_err, abs(arc[-1][1] - ez) / zc, abs(arc[-1][2] - ex) / xc)
        feeds.append(_feed(arc) / kv["feed_set"])
        if r == radii[-1]:
            fin_d = [dist(p) for p in arc]
    rep.add("path", "Every pass on its arc", worst <= TOL_SHAPE_MM, f"<= {TOL_SHAPE_MM} mm", _ok_mm(worst))
    rep.add("path", "Arc end points", end_err <= TOL_SHAPE_MM,
            "Z=centre, X=centre+rp" if ext else "Z=centre-rp, X=centre", _ok_mm(end_err))
    if fin_d:
        size = statistics.median(fin_d) - (s.insert_rad_mm if ext else -s.insert_rad_mm)
        rep.add("path", "Finished radius", abs(size - s.arc_radius_mm) <= TOL_SIZE_MM,
                _ok_mm(s.arc_radius_mm), _ok_mm(size))
    cut = [dist(p) for p in _run_samples(samples, traces, "radius.plan", s.x_retract_cnt) if p[2] < stock - 1]
    if ext:
        lo = min(cut, default=math.inf)
        rep.add("path", "Never inside the ball", lo >= rp - TOL_SHAPE_MM, f">= {rp:.4f} mm from centre", _ok_mm(lo))
    else:
        hi = max(cut, default=0.0)
        rep.add("path", "Never beyond the cove", hi <= rp + TOL_SHAPE_MM, f"<= {rp:.4f} mm from centre", _ok_mm(hi))
    if feeds:
        rep.add("path", "Feed rate (measured / set)", FEED_MIN <= min(feeds) and max(feeds) <= FEED_MAX,
                f"{FEED_MIN:.0%} .. {FEED_MAX:.0%}", f"{min(feeds):.0%} .. {max(feeds):.0%}")


# ── log checks (also for logs from the real machine) ──────────────────────────

def _runs(records, kind: str):
    """[(plan, [pass, ...], [sync, ...])] for one kind; a plan replaced before any pass is dropped."""
    runs = []
    for _t, e, kv in records:
        if e == f"{kind}.plan":
            if runs and not runs[-1][1]:
                runs[-1] = (kv, [], [])
            else:
                runs.append((kv, [], []))
        elif e == f"{kind}.pass" and runs:
            runs[-1][1].append(kv)
        elif e == f"{kind}.sync" and runs:
            runs[-1][2].append(kv)
    return runs


def verify_log(records, add, geometry: Optional[dict] = None) -> None:
    """Check trace records; ``add(group, name, ok, expected, measured)`` receives the results."""
    records = typed(records)
    zc = cfg.Z_STEPS_PER_MM
    xc = cfg.X_STEPS_PER_MM
    for _t, e, kv in records:
        if e in ("machine.geometry", "calib.apply"):
            zc, xc = float(kv.get("z_steps_mm", zc)), float(kv.get("x_steps_mm", xc))
    if geometry:
        zc, xc = geometry.get("z", zc), geometry.get("x", xc)
    tan = math.tan(math.radians(cfg.THRD_ANG))

    for i, (plan, passes, syncs) in enumerate(_runs(records, "thread"), 1):
        tag = f"log thread #{i} {plan.get('size')}:"
        pitch, nap, total = plan["pitch"], plan["nap"], plan["total"]
        sched = plan["sched"]
        add("log", f"{tag} passes = 72P/25.4+4", nap == int(72 * pitch / 25.4) + 4, int(72 * pitch / 25.4) + 4, nap)
        dn = depth_nominal(plan["size"], plan["od_meas"])
        add("log", f"{tag} depth formula", abs(dn - plan["depth_nom_mm"]) < 2e-5, f"{dn:.5f}", plan["depth_nom_mm"])
        tot_exp = round(plan["c391"] - (cfg.THRD_C391 + dn) * xc - plan["tip"])
        add("log", f"{tag} full depth from C391 touch", abs(tot_exp - total) <= 1, tot_exp, total)
        exp = [round(-SCRATCH_DEPTH_MM * xc)]
        exp += [round(degressive(total, nap, n)) for n in range(1, nap + 1)]
        exp += [total] * (len(sched) - nap - 1)
        worst_d = max((abs(a - b[0]) for a, b in zip(exp, sched)), default=0)
        worst_o = max((abs(round((total - d) * zc / xc * tan) - o) for d, o in sched), default=0)
        add("log", f"{tag} degressive schedule", len(sched) >= nap + 1 and worst_d <= 1,
            f"{nap + 1}+ passes, sqrt(n-1) law", f"{len(sched)} passes, worst {worst_d} count")
        add("log", f"{tag} flank offsets ({cfg.THRD_ANG:g} deg)", worst_o <= 1, "+/-1 count", f"worst {worst_o}")
        bad = [p["n"] for p in passes
               if p["x"] != plan["tip"] + p["infeed"] or [p["infeed"], p["offset"]] != list(sched[p["n"] - 1])]
        add("log", f"{tag} passes follow the plan", not bad, "x = tip + infeed", f"off: {bad}" if bad else "all")
        add("log", f"{tag} all passes run", len(passes) == len(sched), len(sched), len(passes))
        if syncs:
            short = [k + 1 for k, (p, sy) in enumerate(zip(passes, syncs)) if sy["moved"] != p["len"]]
            add("log", f"{tag} full length every pass", not short, "moved = len", f"short: {short}" if short else "all")
            missed = sum(sy["missed"] for sy in syncs)
            late = sum(sy.get("glitches", 0) for sy in syncs)
            add("log", f"{tag} index pulses missed", missed == 0, 0, f"{missed} missed, {late} late")
            lag = max(sy["lag_ms"] for sy in syncs)
            add("log", f"{tag} worst lag behind spindle", lag <= LAG_LIMIT_MS, f"<= {LAG_LIMIT_MS:g} ms", f"{lag:.2f} ms")
            wob = max(sy["rpm_hi"] / sy["rpm_lo"] - 1 for sy in syncs)
            add("log", f"{tag} spindle speed steady", wob <= 0.05, "<= 5%", f"{wob:.1%}")

    for i, (plan, passes, _s) in enumerate(_runs(records, "profile"), 1):
        tag = f"log profile #{i}:"
        stock, floor, doc = plan["stock"], plan["floor"], plan["doc"]
        n_exp = max(0, math.ceil((stock - floor) / doc)) + 1
        add("log", f"{tag} passes", plan["passes"] == n_exp, n_exp, plan["passes"])
        add("log", f"{tag} all passes run", len(passes) == plan["passes"], plan["passes"], len(passes))
        bad = []
        for p in passes:
            last = p["n"] == plan["passes"]
            want = min(x for _z, x in plan["pts"]) if last else max(stock - p["n"] * doc, floor)
            if abs(p["x_lo"] - want) > 1:
                bad.append(p["n"])
        add("log", f"{tag} pass depths", not bad, "stock - k*DOC / profile", f"off: {bad}" if bad else "all")
        _feed_check(add, tag, passes)

    for i, (plan, passes, _s) in enumerate(_runs(records, "radius"), 1):
        tag = f"log radius #{i} {plan['type']} R{plan['R']:g}:"
        ext = plan["type"] == "ext"
        rp = plan["R"] + plan["ins"] if ext else plan["R"] - plan["ins"]
        radii = plan["radii"]
        add("log", f"{tag} path radius", abs(plan["rp"] - rp) < 1e-4, f"{rp:.4f}", plan["rp"])
        mono = all((a > b) if ext else (a < b) for a, b in zip(radii, radii[1:]))
        gaps = max((abs(b - a) for a, b in zip(radii, radii[1:])), default=0.0)
        add("log", f"{tag} roughing radii", mono and abs(radii[-1] - rp) < 1e-4 and gaps <= plan["doc"] + 1e-4,
            f"toward {rp:.4f}, step <= {plan['doc']:.4f}", f"{len(radii)} passes, step {gaps:.4f}")
        add("log", f"{tag} all passes run", len(passes) == len(radii), len(radii), len(passes))
        worst = max((max(abs(p["r_mid"] - p["rp"]), abs(p["r_end"] - p["rp"])) for p in passes), default=0.0)
        add("log", f"{tag} tool on the arc", worst <= TOL_SHAPE_MM, f"<= {TOL_SHAPE_MM} mm", f"{worst:.4f} mm")
        ends = [math.hypot(p["end_mm"][0] - (0 if ext else -p["rp"]), p["end_mm"][1] - (p["rp"] if ext else 0))
                for p in passes]
        add("log", f"{tag} arc end points", max(ends, default=0) <= TOL_SHAPE_MM, f"<= {TOL_SHAPE_MM} mm",
            f"{max(ends, default=0):.4f} mm")
        _feed_check(add, tag, passes)

    feeds = [kv for _t, e, kv in records if e == "halfnut.feed"]
    if feeds:
        over = max(kv["feed"] / kv["feed_set"] for kv in feeds if kv["feed_set"])
        add("log", f"log half-nut feeds ({len(feeds)})", over <= FEED_MAX, f"<= {FEED_MAX:.0%} of set", f"{over:.0%}")
    for _t, e, kv in records:
        if e == "motion.fault":
            add("log", "log motion fault", False, "none", " ".join(f"{k}={v}" for k, v in kv.items()))
        elif e == "system.error":
            add("log", "log program error", False, "none", " ".join(f"{k}={v}" for k, v in kv.items()))


def _feed_check(add, tag, passes) -> None:
    rates = [p["feed"] / p["feed_set"] for p in passes if p.get("feed_set")]
    if rates:
        add("log", f"{tag} feed rate", FEED_MIN <= min(rates) and max(rates) <= FEED_MAX,
            f"{FEED_MIN:.0%} .. {FEED_MAX:.0%} of set", f"{min(rates):.0%} .. {max(rates):.0%}")


def verify_job(rep: JobReport, job, win, samples, traces, rev_times) -> None:
    traces = typed(traces)
    if job.kind == "thread":
        verify_thread(rep, job, win._thread_mode, samples, traces, rev_times)
    elif job.kind == "profile":
        verify_profile(rep, job, win._profile_mode, samples, traces)
    else:
        verify_radius(rep, job, win._radius_mode, samples, traces)
    verify_log(traces, lambda g, n, ok, e, m: rep.add(g, n.removeprefix("log "), ok, str(e), str(m)))


# ── report ────────────────────────────────────────────────────────────────────

def format_report(reports: list[JobReport]) -> str:
    lines = []
    for r in reports:
        lines.append("")
        lines.append(f"=== {r.title}  [{'PASS' if r.ok else 'FAIL'}]  {r.seconds:.1f} s")
        if r.facts:
            lines.append("    " + "  ".join(f"{k}={v}" for k, v in r.facts.items()))
        if r.error:
            lines.append(f"    ERROR: {r.error}")
        w = max((len(c.name) for c in r.checks), default=10)
        for c in r.checks:
            lines.append(f"  {'PASS' if c.ok else 'FAIL'}  {c.group:<5} {c.name:<{w}}  "
                         f"expected {c.expected:<28} measured {c.measured}")
    n_ok = sum(r.ok for r in reports)
    lines.append("")
    lines.append(f"{n_ok}/{len(reports)} jobs passed, "
                 f"{sum(c.ok for r in reports for c in r.checks)}/{sum(len(r.checks) for r in reports)} checks")
    return "\n".join(lines)


def report_json(reports: list[JobReport]) -> str:
    return json.dumps([{**asdict(r), "ok": r.ok} for r in reports], indent=2, default=str)


def report_html(reports: list[JobReport], logs: Optional[dict] = None) -> str:
    """Self-contained HTML: verdict, failed checks first (linked to their job), every job's
    checks with expected / measured, and a link to each job's log."""
    import html as _h
    e = _h.escape
    logs = logs or {}
    ok = bool(reports) and all(r.ok for r in reports)
    bad = [(r, c) for r in reports for c in r.checks if not c.ok]
    errs = [r for r in reports if r.error]
    css = ("body{font:14px Segoe UI,Arial;margin:0;background:#111;color:#eee}header{padding:16px 24px;"
           "background:%s}h1{margin:0}h2{color:#4fc3f7;margin:20px 24px 6px}table{border-collapse:collapse;"
           "margin:0 24px;width:calc(100%% - 48px)}td,th{padding:4px 8px;border-bottom:1px solid #2a2a2a;"
           "text-align:left}a{color:#4fc3f7}.p{color:#3ddc84;font-weight:700}.f{color:#ff5252;font-weight:700}"
           "tr.fail{background:#2a1214}.facts{margin:0 24px;color:#bbb}code{color:#ffd54f}") % (
        "#0f3d24" if ok else "#4a1015")
    out = [f"<!doctype html><html><head><meta charset='utf-8'><title>Simulator {'PASS' if ok else 'FAIL'}"
           f"</title><style>{css}</style></head><body><header><h1>"
           f"{'ALL JOBS PASSED' if ok else f'{len(bad)} CHECK(S) FAILED, {len(errs)} JOB ERROR(S)'}</h1>"
           f"{sum(r.ok for r in reports)}/{len(reports)} jobs, "
           f"{sum(c.ok for r in reports for c in r.checks)}/{sum(len(r.checks) for r in reports)} checks"
           "</header>"]
    if bad or errs:
        out.append("<h2>Failures</h2><table><tr><th>Job</th><th>Check</th><th>Expected</th><th>Measured</th></tr>")
        for r in errs:
            out.append(f"<tr class='fail'><td><a href='#{e(r.name)}'>{e(r.title)}</a></td><td>job error</td>"
                       f"<td></td><td>{e(r.error)}</td></tr>")
        for r, c in bad:
            out.append(f"<tr class='fail'><td><a href='#{e(r.name)}'>{e(r.title)}</a></td><td>{e(c.name)}</td>"
                       f"<td>{e(c.expected)}</td><td>{e(c.measured)}</td></tr>")
        out.append("</table>")
    for r in reports:
        log_link = f" &middot; <a href='{e(logs[r.name])}'>job log</a>" if r.name in logs else ""
        out.append(f"<h2 id='{e(r.name)}'><span class='{'p' if r.ok else 'f'}'>{'PASS' if r.ok else 'FAIL'}</span> "
                   f"{e(r.title)}</h2><div class='facts'>{r.seconds:.1f} s &middot; "
                   + " &middot; ".join(f"{e(str(k))}={e(str(v))}" for k, v in r.facts.items()) + log_link
                   + (f"<br><span class='f'>ERROR: {e(r.error)}</span>" if r.error else "") + "</div>")
        out.append("<table><tr><th></th><th>Group</th><th>Check</th><th>Expected</th><th>Measured</th></tr>")
        for c in sorted(r.checks, key=lambda c: c.ok):
            out.append(f"<tr class='{'' if c.ok else 'fail'}'><td class='{'p' if c.ok else 'f'}'>"
                       f"{'PASS' if c.ok else 'FAIL'}</td><td>{e(c.group)}</td><td>{e(c.name)}</td>"
                       f"<td>{e(c.expected)}</td><td><code>{e(c.measured)}</code></td></tr>")
        out.append("</table>")
    out.append("</body></html>")
    return "".join(out)
