"""
CI job summary: markdown for the GitHub Actions run page.

    python tests/ci_summary.py logs/junit.xml logs/sim >> "$GITHUB_STEP_SUMMARY"

Lists the test totals, every failed test with its first error line, and the
simulator verdict, so a red run shows why without opening the logs.
"""

from __future__ import annotations

import glob
import os
import sys
import xml.etree.ElementTree as ET

OK, BAD = "\u2705", "\u274c"


def junit_summary(path: str) -> list[str]:
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError) as exc:
        return [f"**Unit tests:** no report ({exc})"]
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    total = {k: sum(int(s.get(k, 0)) for s in suites) for k in ("tests", "failures", "errors", "skipped")}
    bad = total["failures"] + total["errors"]
    lines = [f"### {OK if not bad else BAD} Unit tests: {total['tests'] - bad - total['skipped']} passed, "
             f"{total['failures']} failed, {total['errors']} errors, {total['skipped']} skipped"]
    rows = []
    for case in root.iter("testcase"):
        for kind in ("failure", "error"):
            node = case.find(kind)
            if node is not None:
                msg = (node.get("message") or node.text or kind).strip().splitlines()[0][:160]
                name = f"{case.get('classname', '')}::{case.get('name', '')}"
                rows.append(f"| `{name}` | {msg.replace('|', '/')} |")
    if rows:
        lines += ["", "| Failed test | Reason |", "|---|---|", *rows[:50]]
    return lines


def sim_summary(folder: str) -> list[str]:
    reports = sorted(glob.glob(os.path.join(folder, "*_report.txt")))
    if not reports:
        return ["**Simulator:** no report"]
    with open(reports[-1], encoding="utf-8") as fh:
        lines = [ln.rstrip() for ln in fh.read().strip().splitlines()]
    ok = not any("FAIL" in ln or "ERROR" in ln for ln in lines)
    keep = [ln for ln in lines if ln.startswith("===") or "FAIL" in ln or "ERROR" in ln]
    if lines and lines[-1] not in keep:
        keep.append(lines[-1])
    return [f"### {OK if ok else BAD} Simulator jobs", "", "```", *keep, "```"]


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    junit = argv[0] if argv else "logs/junit.xml"
    sim = argv[1] if len(argv) > 1 else "logs/sim"
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print("\n".join(junit_summary(junit) + [""] + sim_summary(sim)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
