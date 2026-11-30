"""
MbW lathe simulator
===================
Runs threading, profile, sphere and cove jobs on the real HMI with simulated
motors and spindle, then verifies the tool path and the trace log.

    python sim_run.py                      # all jobs, live on screen
    python sim_run.py --job thread_m10     # one job (thread_m10 thread_unc profile sphere cove)
    python sim_run.py --headless --fast    # no window, faster simulated stepping
    python sim_run.py --backlash 3         # add 3 counts of backlash on both axes
    python sim_run.py --ui-stall 40        # busy UI thread: index pulses arrive late
    python sim_run.py --verify-log logs/lathe.log   # check a log from the real machine

Exit code 0 = every check passed.  Logs and reports go to logs/sim/.
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    from sim.jobs import JOBS
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--job", nargs="+", default=["all"], choices=["all", *JOBS])
    p.add_argument("--headless", action="store_true", help="no window (offscreen)")
    p.add_argument("--fast", action="store_true", help="40 kHz simulated step rate")
    p.add_argument("--backlash", type=int, default=0, help="backlash counts on both axes")
    p.add_argument("--csv", action="store_true", help="also write the tool path (t, z, x) of each job as CSV")
    p.add_argument("--ui-stall", type=float, default=0.0, metavar="MS",
                   help="stress: block the UI thread (GIL) for MS every 0.25 s, like a slow repaint")
    p.add_argument("--close", type=float, metavar="S", help="live: close the windows S seconds after the report")
    p.add_argument("--verify-log", metavar="PATH", help="verify a lathe log file instead of simulating")
    a = p.parse_args(argv)

    if a.verify_log:
        from sim.verify import Check, parse_records
        with open(a.verify_log, encoding="utf-8", errors="replace") as fh:
            records = parse_records(fh)
        checks: list[Check] = []
        from sim.verify import verify_log
        verify_log(records, lambda g, n, ok, e, m: checks.append(Check(n, str(e), str(m), bool(ok), g)))
        if not checks:
            print("no trace records found (run the lathe with debug logging: LATHE_DEBUG_HAL=1)")
            return 2
        w = max(len(c.name) for c in checks)
        for c in checks:
            print(f"{'PASS' if c.ok else 'FAIL'}  {c.name:<{w}}  expected {c.expected:<28} measured {c.measured}")
        bad = sum(not c.ok for c in checks)
        print(f"\n{len(checks) - bad}/{len(checks)} checks passed")
        return 1 if bad else 0

    if a.headless:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        if sys.platform == "win32":
            os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
    elif os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        # Left over from a headless test run in the same shell: it hides every window.
        print("note: ignoring QT_QPA_PLATFORM=offscreen so the windows can be shown")
        del os.environ["QT_QPA_PLATFORM"]
    jobs = list(JOBS) if "all" in a.job else a.job
    backlash = {"Z": a.backlash, "X": a.backlash} if a.backlash else None

    from sim.runner import SimRunner
    from sim.verify import format_report
    runner = SimRunner(jobs, live=not a.headless, fast=a.fast, backlash=backlash, csv=a.csv, ui_stall_ms=a.ui_stall,
                       say=(lambda t: print("  ", t, flush=True)))
    reports = runner.run() if a.headless else runner.run_live(a.close)
    print(format_report(reports))
    if getattr(runner, "report_path", None):
        print(f"\nreport: {runner.report_path}")
    if getattr(runner, "report_html_path", None):
        print(f"HTML report: {runner.report_html_path}")
    return 0 if reports and all(r.ok for r in reports) else 1


if __name__ == "__main__":
    sys.exit(main())
