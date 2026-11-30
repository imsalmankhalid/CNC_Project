"""tests/ci_summary.py (GitHub Actions run summary) and the workflow file."""

import os

from tests import ci_summary

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORKFLOW = os.path.join(os.path.dirname(ROOT), ".github", "workflows", "lathe-tests.yml")

_JUNIT = """<?xml version="1.0"?><testsuites><testsuite tests="4" failures="1" errors="1" skipped="1">
<testcase classname="tests.test_a" name="test_ok"/>
<testcase classname="tests.test_a" name="test_bad"><failure message="assert 1.53 == 1.5">long trace</failure></testcase>
<testcase classname="tests.test_b" name="test_err"><error message="fixture | missing">x</error></testcase>
<testcase classname="tests.test_b" name="test_skip"><skipped/></testcase>
</testsuite></testsuites>"""


def test_junit_summary_lists_each_failure_with_its_reason(tmp_path):
    p = tmp_path / "junit.xml"
    p.write_text(_JUNIT, encoding="utf-8")
    text = "\n".join(ci_summary.junit_summary(str(p)))
    assert "1 passed, 1 failed, 1 errors, 1 skipped" in text and ci_summary.BAD in text
    assert "`tests.test_a::test_bad` | assert 1.53 == 1.5 |" in text
    assert "fixture / missing" in text, "pipes are escaped for the markdown table"
    assert "no report" in ci_summary.junit_summary(str(tmp_path / "none.xml"))[0]


def test_sim_summary_keeps_job_lines_failures_and_the_verdict(tmp_path):
    (tmp_path / "1_report.txt").write_text(
        "=== Cove  [PASS]\n  PASS  path ok\n=== Thread  [FAIL]\n  FAIL  path pitch\n\n1/2 jobs passed, 3/4 checks\n",
        encoding="utf-8")
    text = "\n".join(ci_summary.sim_summary(str(tmp_path)))
    assert ci_summary.BAD in text and "FAIL  path pitch" in text and "PASS  path ok" not in text
    assert text.rstrip("`\n").endswith("1/2 jobs passed, 3/4 checks")
    assert "no report" in ci_summary.sim_summary(str(tmp_path / "empty"))[0]


def test_main_prints_both(tmp_path, capsys):
    (tmp_path / "j.xml").write_text('<testsuite tests="2" failures="0" errors="0" skipped="0"/>', encoding="utf-8")
    ci_summary.main([str(tmp_path / "j.xml"), str(tmp_path)])
    out = capsys.readouterr().out
    assert "2 passed" in out and ci_summary.OK in out and "Simulator" in out


def test_workflow_runs_tests_simulator_and_uploads_reports():
    text = open(WORKFLOW, encoding="utf-8").read()
    for needle in ("python -m pytest tests", "--junitxml=logs/junit.xml", "sim_run.py --headless --fast",
                   "ci_summary.py", "GITHUB_STEP_SUMMARY", "upload-artifact", "logs/test_report.html",
                   "QT_QPA_PLATFORM: offscreen"):
        assert needle in text, needle
    try:
        import yaml
    except ImportError:
        return
    doc = yaml.safe_load(text)
    steps = doc["jobs"]["test"]["steps"]
    assert all(s.get("if") == "always()" for s in steps if s.get("name") in ("Summary", "Upload reports"))
