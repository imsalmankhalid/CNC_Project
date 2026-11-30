"""The HTML test report (tests/html_report.py) and the simulator HTML report (sim.verify)."""

from types import SimpleNamespace

from sim.verify import Check, JobReport, report_html
from tests.html_report import HtmlReport

_TB = """def test_x():
>       assert 1.53 == 1.5
E       assert 1.53 == 1.5

tests/test_a.py:4: AssertionError"""


class _LongRepr:
    def __init__(self, text):
        self.text = text
        self.reprcrash = SimpleNamespace(message="assert 1.53 == 1.5", path="tests/test_a.py", lineno=4)

    def __str__(self):
        return self.text


def _rep(nodeid, outcome, when="call", longrepr=None, sections=()):
    return SimpleNamespace(nodeid=nodeid, when=when, duration=0.01, longrepr=longrepr,
                           failed=outcome == "failed", skipped=outcome == "skipped",
                           passed=outcome == "passed", sections=list(sections))


def test_failure_listed_with_reason_line_and_traceback(tmp_path):
    rpt = HtmlReport(str(tmp_path / "r.html"))
    rpt.add(_rep("tests/test_a.py::test_ok", "passed"))
    rpt.add(_rep("tests/test_a.py::test_x", "failed", longrepr=_LongRepr(_TB),
                 sections=[("Captured stdout call", "hello out")]))
    rpt.add(_rep("tests/test_b.py::test_s", "skipped", when="setup",
                 longrepr=("f", 1, "Skipped: no Pi")))
    page = rpt.render(1)
    assert "1 TEST(S) FAILED" in page
    assert "assert 1.53 == 1.5" in page and "test_a.py:4" in page
    assert "AssertionError" in page and "hello out" in page and "no Pi" in page
    assert 'href="#' in page            # failures table links to the detail
    assert rpt.results["tests/test_a.py::test_x"].outcome == "failed"
    assert rpt.results["tests/test_b.py::test_s"].outcome == "skipped"


def test_setup_failure_is_error_and_all_pass_is_green(tmp_path):
    rpt = HtmlReport(str(tmp_path / "r.html"))
    rpt.add(_rep("tests/t.py::a", "failed", when="setup", longrepr=_LongRepr(_TB)))
    assert rpt.results["tests/t.py::a"].outcome == "error"
    ok = HtmlReport(str(tmp_path / "ok.html"))
    ok.add(_rep("tests/t.py::b", "passed"))
    assert "ALL TESTS PASSED" in ok.render(0)
    path = ok.write(0)
    assert open(path, encoding="utf-8").read().startswith("<!doctype html>")


def test_sim_html_failures_first_with_log_link():
    good = JobReport("cove", "Cove R5", "radius", seconds=2.0,
                     checks=[Check("radius", "5.00", "5.01", True)])
    bad = JobReport("m10", "Thread M10", "thread", seconds=3.0, facts={"pitch": 1.5},
                    checks=[Check("pitch", "1.500", "1.530", False), Check("depth", "0.9", "0.9", True)])
    err = JobReport("sphere", "Sphere", "profile", error="Timeout <stuck>")
    page = report_html([good, bad, err], {"m10": "x_m10.log"})
    assert "1 CHECK(S) FAILED, 1 JOB ERROR(S)" in page
    assert page.index("Failures") < page.index("id='cove'")
    assert "href='#m10'" in page and "x_m10.log" in page and "1.530" in page
    assert "Timeout &lt;stuck&gt;" in page      # escaped
    assert "ALL JOBS PASSED" in report_html([good])
