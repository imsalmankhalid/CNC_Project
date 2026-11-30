"""
HTML test report (pytest plugin, no extra packages)
==================================================
Every run writes ``logs/test_report.html``: a pass/fail dashboard with the failures
listed first, each linking to its traceback, failing line and captured output.

    python -m pytest tests                       # writes logs/test_report.html
    python -m pytest tests --html-report=out.html
    python -m pytest tests --no-html-report
"""

from __future__ import annotations

import html
import os
import platform
import sys
import time
from collections import OrderedDict
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_PATH = os.path.join(ROOT, "logs", "test_report.html")
_ORDER = {"failed": 0, "error": 1, "skipped": 2, "passed": 3}


class _Result:
    __slots__ = ("nodeid", "outcome", "duration", "reason", "where", "longrepr", "sections", "phase")

    def __init__(self, nodeid):
        self.nodeid, self.outcome, self.duration = nodeid, "passed", 0.0
        self.reason = self.where = self.longrepr = self.phase = ""
        self.sections = []


class HtmlReport:
    def __init__(self, path: str) -> None:
        self.path = path
        self.results: "OrderedDict[str, _Result]" = OrderedDict()
        self.start = time.time()

    # ── collection of results ────────────────────────────────────────────────

    def add(self, rep) -> None:
        r = self.results.get(rep.nodeid) or _Result(rep.nodeid)
        self.results[rep.nodeid] = r
        r.duration += getattr(rep, "duration", 0.0)
        if rep.failed:
            r.outcome = "failed" if rep.when == "call" else "error"
            r.phase = rep.when
            self._failure_text(r, rep)
        elif rep.skipped and r.outcome == "passed":
            r.outcome = "skipped"
            lr = rep.longrepr
            r.reason = (lr[2] if isinstance(lr, tuple) else str(lr)).removeprefix("Skipped: ")
        for name, content in getattr(rep, "sections", []):
            if content.strip() and (name, content) not in r.sections:
                r.sections.append((name, content))

    @staticmethod
    def _failure_text(r: _Result, rep) -> None:
        lr = rep.longrepr
        r.longrepr = str(lr)
        crash = getattr(lr, "reprcrash", None)
        if crash is not None:
            msg = [x.strip() for x in (crash.message or "failed").splitlines() if x.strip()]
            r.reason = "  |  ".join(msg[:4])
            path = crash.path if os.path.isabs(crash.path) else os.path.join(ROOT, crash.path)
            r.where = f"{path}:{crash.lineno}"
        else:
            lines = [x for x in r.longrepr.splitlines() if x.strip()]
            r.reason = lines[-1] if lines else "failed"
        # The failing source line: pytest marks it with '>' in the traceback.
        marked = [x[1:].strip() for x in r.longrepr.splitlines() if x.startswith(">")]
        if marked:
            r.reason = f"{r.reason}   \u2014   {marked[-1]}"

    # ── output ───────────────────────────────────────────────────────────────

    def write(self, exitstatus: int) -> str:
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write(self.render(exitstatus))
        return self.path

    def render(self, exitstatus: int) -> str:
        res = list(self.results.values())
        counts = {k: sum(r.outcome == k for r in res) for k in _ORDER}
        bad = [r for r in res if r.outcome in ("failed", "error")]
        total = len(res)
        elapsed = time.time() - self.start
        ok = not bad and exitstatus in (0, 5)
        modules: "OrderedDict[str, list[_Result]]" = OrderedDict()
        for r in res:
            modules.setdefault(r.nodeid.split("::")[0], []).append(r)

        e = html.escape
        out = [f"""<!doctype html><html><head><meta charset="utf-8">
<title>MbW Lathe tests - {'PASS' if ok else 'FAIL'}</title><style>{_CSS}</style></head><body>
<header class="{'ok' if ok else 'bad'}"><h1>{'ALL TESTS PASSED' if ok else f'{len(bad)} TEST(S) FAILED'}</h1>
<div class="meta">{datetime.now():%Y-%m-%d %H:%M:%S} &middot; {elapsed:.1f} s &middot; Python {platform.python_version()}
 &middot; {e(platform.system())} &middot; <code>{e(' '.join(sys.argv[1:]) or 'pytest')}</code></div>
<div class="tiles">"""]
        for k, label in (("passed", "passed"), ("failed", "failed"), ("error", "errors"), ("skipped", "skipped")):
            out.append(f'<button class="tile {k}" onclick="show(\'{k}\')"><b>{counts[k]}</b>{label}</button>')
        out.append(f'<button class="tile all" onclick="show(\'all\')"><b>{total}</b>total</button></div>')
        out.append('<div class="bar">' + "".join(
            f'<span class="{k}" style="width:{100 * counts[k] / max(total, 1):.2f}%"></span>' for k in _ORDER) + "</div></header>")

        if bad:
            out.append('<section><h2>Failures</h2><table class="fail"><tr><th>Test</th><th>Why</th><th>Where</th></tr>')
            for r in bad:
                out.append(f'<tr><td><a href="#{_aid(r)}">{e(_short(r.nodeid))}</a>'
                           f'{" <i>(" + r.phase + ")</i>" if r.outcome == "error" else ""}</td>'
                           f'<td class="why">{e(r.reason)}</td><td>{_src_link(r.where)}</td></tr>')
            out.append("</table></section>")

        out.append('<section><h2>Test files</h2><input id="q" placeholder="filter tests..." oninput="filt()">'
                   '<table class="mods"><tr><th>File</th><th>Result</th><th>Pass</th><th>Fail</th><th>Skip</th><th>Time</th></tr>')
        for mod, rs in modules.items():
            c = {k: sum(r.outcome == k for r in rs) for k in _ORDER}
            nbad = c["failed"] + c["error"]
            out.append(f'<tr class="{"bad" if nbad else "ok"}"><td><a href="#m-{_mid(mod)}">{e(mod)}</a></td>'
                       f'<td><div class="mini">' + "".join(
                           f'<span class="{k}" style="width:{100 * c[k] / len(rs):.1f}%"></span>' for k in _ORDER) +
                       f'</div></td><td>{c["passed"]}</td><td>{nbad or ""}</td><td>{c["skipped"] or ""}</td>'
                       f'<td>{sum(r.duration for r in rs):.1f} s</td></tr>')
        out.append("</table></section>")

        for mod, rs in modules.items():
            nbad = sum(r.outcome in ("failed", "error") for r in rs)
            out.append(f'<details class="mod" id="m-{_mid(mod)}"{" open" if nbad else ""}><summary>{e(mod)} '
                       f'<span class="cnt">{len(rs) - nbad}/{len(rs)}</span></summary><ul>')
            for r in sorted(rs, key=lambda r: _ORDER[r.outcome]):
                name = e(r.nodeid.split("::", 1)[-1])
                out.append(f'<li class="t" data-status="{r.outcome}" id="{_aid(r)}" data-name="{e(r.nodeid.lower())}">'
                           f'<span class="pill {r.outcome}">{r.outcome.upper()}</span> {name}'
                           f'<span class="dur">{r.duration:.2f} s</span>')
                if r.outcome in ("failed", "error"):
                    out.append(f'<div class="reason">{e(r.reason)}<br>{_src_link(r.where)}</div>'
                               f'<details open><summary>Traceback</summary><pre>{e(r.longrepr)}</pre></details>')
                    for sec, text in r.sections:
                        out.append(f'<details><summary>{e(sec)}</summary><pre>{e(text[-20000:])}</pre></details>')
                elif r.outcome == "skipped" and r.reason:
                    out.append(f'<div class="skip">{e(r.reason)}</div>')
                out.append("</li>")
            out.append("</ul></details>")

        slow = sorted(res, key=lambda r: -r.duration)[:10]
        out.append('<section><h2>Slowest tests</h2><table class="slow">' + "".join(
            f'<tr><td>{r.duration:.2f} s</td><td><a href="#{_aid(r)}">{e(_short(r.nodeid))}</a></td></tr>' for r in slow)
                   + "</table></section>")
        out.append(f"<script>{_JS}</script></body></html>")
        return "".join(out)


def _short(nodeid: str) -> str:
    return nodeid.replace("tests/", "").replace(".py::", " :: ")


def _src_link(where: str) -> str:
    """file:line as a link that opens the line in VS Code."""
    if not where:
        return ""
    shown = os.path.relpath(where.rsplit(":", 1)[0], ROOT) + ":" + where.rsplit(":", 1)[1]
    href = "vscode://file/" + where.replace("\\", "/")
    return f'<a class="src" href="{html.escape(href)}"><code>{html.escape(shown)}</code></a>'


def _aid(r: _Result) -> str:
    return "t-" + "".join(ch if ch.isalnum() else "-" for ch in r.nodeid)


def _mid(mod: str) -> str:
    return "".join(ch if ch.isalnum() else "-" for ch in mod)


_CSS = """
body{font:14px/1.4 Segoe UI,Helvetica,Arial,sans-serif;margin:0;background:#111;color:#eee}
header{padding:16px 24px}header.ok{background:#0f3d24}header.bad{background:#4a1015}
h1{margin:0 0 4px;font-size:26px}h2{font-size:18px;margin:22px 0 8px;color:#4fc3f7}
.meta{opacity:.9}code{font-family:Consolas,monospace;color:#ffd54f}
section,details.mod{margin:0 24px}
.tiles{margin-top:12px}.tile{border:0;border-radius:8px;margin-right:8px;padding:8px 14px;cursor:pointer;
 color:#111;font-size:13px}.tile b{display:block;font-size:22px}
.passed{background:#3ddc84}.failed{background:#ff5252}.error{background:#ff9100}.skipped{background:#9e9e9e}
.all{background:#4fc3f7}
.bar,.mini{display:flex;height:10px;border-radius:5px;overflow:hidden;background:#333;margin-top:12px}
.mini{width:160px;margin:0}.bar span,.mini span{display:block}
table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:5px 8px;border-bottom:1px solid #2a2a2a}
th{color:#bbb;font-weight:600}a{color:#4fc3f7;text-decoration:none}a:hover{text-decoration:underline}
table.fail td.why{color:#ff8a80;font-family:Consolas,monospace}tr.bad td:first-child a{color:#ff8a80}
#q{background:#222;color:#eee;border:1px solid #444;border-radius:6px;padding:6px 10px;width:320px;margin-bottom:8px}
details.mod{border:1px solid #2a2a2a;border-radius:6px;margin-top:6px;padding:4px 10px}
details.mod>summary{cursor:pointer;font-weight:600}.cnt{float:right;color:#bbb}
ul{list-style:none;padding-left:6px}li.t{padding:3px 0;border-bottom:1px solid #1d1d1d}
li.t[data-status=failed],li.t[data-status=error]{background:#2a1214}
.pill{display:inline-block;min-width:64px;text-align:center;border-radius:4px;color:#111;font-size:11px;
 font-weight:700;margin-right:6px}.dur{float:right;color:#999}
.reason{margin:6px 0 4px 72px;color:#ff8a80;font-family:Consolas,monospace;white-space:pre-wrap}
.skip{margin-left:72px;color:#bbb}
pre{background:#000;border:1px solid #333;padding:8px;overflow:auto;max-height:420px;font-size:12px;
 margin:4px 0 8px 72px;white-space:pre-wrap}
li.t details>summary{margin-left:72px;cursor:pointer;color:#4fc3f7}
:target{outline:2px solid #ffd54f}
"""

_JS = """
function show(k){document.querySelectorAll('li.t').forEach(li=>{
 li.style.display=(k==='all'||li.dataset.status===k)?'':'none'});
 document.querySelectorAll('details.mod').forEach(d=>{
 const vis=[...d.querySelectorAll('li.t')].some(li=>li.style.display!=='none');
 d.style.display=vis?'':'none'; if(k!=='all'&&vis)d.open=true;});}
function filt(){const q=document.getElementById('q').value.toLowerCase();
 document.querySelectorAll('li.t').forEach(li=>{li.style.display=li.dataset.name.includes(q)?'':'none'});
 document.querySelectorAll('details.mod').forEach(d=>{const vis=[...d.querySelectorAll('li.t')]
 .some(li=>li.style.display!=='none');d.style.display=vis?'':'none';if(q&&vis)d.open=true;});}
if(location.hash){const el=document.querySelector(location.hash);if(el){let p=el.closest('details.mod');
 if(p)p.open=true;el.scrollIntoView();}}
document.querySelectorAll('a[href^="#t-"]').forEach(a=>a.addEventListener('click',()=>{
 const el=document.querySelector(a.getAttribute('href'));if(el){const p=el.closest('details.mod');if(p)p.open=true;}}));
"""


# ── pytest hooks (imported by tests/conftest.py) ─────────────────────────────

def pytest_addoption(parser):
    g = parser.getgroup("html report")
    g.addoption("--html-report", default=DEFAULT_PATH, help="HTML report path (default logs/test_report.html)")
    g.addoption("--no-html-report", action="store_true", help="do not write the HTML report")


def pytest_configure(config):
    if not config.getoption("--no-html-report") and not hasattr(config, "workerinput"):
        config._mbw_html = HtmlReport(os.path.abspath(config.getoption("--html-report")))


def pytest_runtest_logreport(report):
    rep = getattr(_config, "_mbw_html", None) if _config else None
    if rep is not None:
        rep.add(report)


_config = None


def pytest_sessionstart(session):
    global _config
    _config = session.config


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    rep = getattr(config, "_mbw_html", None)
    if rep is not None and rep.results:
        path = rep.write(exitstatus)
        terminalreporter.write_line(f"HTML report: {path}", bold=True)
