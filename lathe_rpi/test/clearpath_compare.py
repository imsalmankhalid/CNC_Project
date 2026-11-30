"""
Compare two ClearPath MSP configuration exports (.xml) side by side.

    python test/clearpath_compare.py "Z Motor.xml" "XMOTOR.xml"          # tuning-relevant only
    python test/clearpath_compare.py Z.xml X.xml --all                    # every parameter

Prints the settings that should match between the X and Z drives (tuning
source, gains, RAS, resolution, mode, filters) and flags differences.
"""

from __future__ import annotations

import argparse
import sys
import xml.etree.ElementTree as ET

# Parameters worth matching; identity, status and live readings are skipped.
KEY = [
    "CfgTune", "Kv", "Kp-out", "Kp-zero", "Ki-out", "Ki-zero", "Kfa", "Kfv", "Kfj", "Knv",
    "Kip", "Kii", "FineTunePosn", "KpFactor", "KiFactor", "CmdTuneReg", "PosnFollowRAS",
    "Active CmdRes", "StepsPerRev", "EncDens", "CfgApp", "CfgHW", "InAFiltTC", "InBFiltTC",
    "TrkErrLim", "TrqLim", "AHfuzz", "AHhyst", "AHhold", "MvDnTime", "InRngWin",
]
# Expected to differ between two drives.
IDENTITY = {"SN", "HWrev", "OnTime", "RO", "Angle", "RawPosn", "ROMsum", "ROMupdAck", "IrCal",
            "IsCal", "VBusCal", "AccEnhPhase", "AccEnhAmpl", "ShipVersion"}


def load(path: str) -> dict[str, tuple[str, str, str]]:
    out = {}
    for g in ET.parse(path).getroot().iter("ParamGroup"):
        for p in g.findall("Param"):
            flds = "; ".join(f"{f.get('desc')}={f.get('state')}" for f in p.findall("Fld")
                             if "Internal" not in (f.get("desc") or ""))
            out[p.get("key")] = (p.get("val") or "", p.get("desc") or "", flds)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("a", help="first export (e.g. Z)")
    ap.add_argument("b", help="second export (e.g. X)")
    ap.add_argument("--all", action="store_true", help="list every differing parameter")
    args = ap.parse_args(argv)
    a, b = load(args.a), load(args.b)
    keys = [k for k in a if k in b and k not in IDENTITY] if args.all else [k for k in KEY if k in a]
    diffs = 0
    print(f"{'parameter':16s} {'A':>14s} {'B':>14s}  description")
    for k in keys:
        va, vb = a[k][0], b.get(k, ("-",))[0]
        if args.all and va == vb:
            continue
        mark = "  " if va == vb else "<>"
        diffs += va != vb
        print(f"{mark}{k:14s} {va:>14s} {vb:>14s}  {a[k][1]}")
        if va != vb and a[k][2]:
            for la, lb in zip(a[k][2].split("; "), b[k][2].split("; ")):
                if la != lb:
                    print(f"{'':18s}A: {la}\n{'':18s}B: {lb}")
    print(f"\n{diffs} difference(s)")
    return 1 if diffs else 0


if __name__ == "__main__":
    sys.exit(main())
