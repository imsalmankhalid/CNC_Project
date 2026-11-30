"""test/clearpath_compare.py on two tiny MSP-style exports."""

import importlib.util
import os

_XML = """<?xml version="1.0"?><QS60state><Nodes><Node><Parameters>
<ParamGroup title="Tuning"><Param key="CfgTune" val="{src}" desc="Tuning Configuration">
<Fld desc="Configuration Source" state="{label}"/></Param>
<Param key="Kfj" val="{kfj}" desc="Jerk FF"/><Param key="SN" val="{sn}" desc="Serial"/>
<Param key="CmdTuneReg" val="&amp;H4" desc="RAS"/></ParamGroup></Parameters></Node></Nodes></QS60state>"""

_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "test", "clearpath_compare.py")
_spec = importlib.util.spec_from_file_location("clearpath_compare", _PATH)
cc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cc)


def _write(tmp_path, name, **kw):
    p = tmp_path / name
    p.write_text(_XML.format(**kw), encoding="utf-8")
    return str(p)


def test_reports_tuning_differences_and_ignores_identity(tmp_path, capsys):
    z = _write(tmp_path, "z.xml", src="&amp;H21", label="Factory Tuned Unloaded Motor", kfj="6,522", sn="1")
    x = _write(tmp_path, "x.xml", src="&amp;H100821", label="Auto-Tuned", kfj="0", sn="2")
    assert cc.main([z, x]) == 1
    out = capsys.readouterr().out
    assert "<>Kfj" in out and "Factory Tuned Unloaded Motor" in out and "Auto-Tuned" in out
    assert "  CmdTuneReg" in out and "2 difference(s)" in out
    assert cc.main([z, x, "--all"]) == 1
    assert "SN" not in capsys.readouterr().out


def test_identical_exports_pass(tmp_path):
    a = _write(tmp_path, "a.xml", src="1", label="Auto-Tuned", kfj="0", sn="1")
    assert cc.main([a, a]) == 0
