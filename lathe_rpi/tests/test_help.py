"""On-screen help: topics resolve to real manual sections, the dialog, and a "?" on every screen."""

import os
import sys

if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt5.QtWidgets import QApplication, QPushButton

from ui import help as uihelp

app = QApplication.instance() or QApplication([])


@pytest.mark.parametrize("topic", sorted(uihelp.TOPICS))
def test_every_topic_finds_its_manual_sections(topic):
    _title, parts = uihelp.TOPICS[topic]
    for path, heading in parts:
        assert uihelp.section(path, heading), f"{path}: no heading containing {heading!r}"
    title, text, images = uihelp.topic_content(topic)
    assert title and len(text) > 100 and "![" not in text
    assert all(os.path.isfile(p) for p in images)


def test_section_stops_at_the_next_heading(tmp_path, monkeypatch):
    (tmp_path / "doc.md").write_text("# Top\n## A one\ntext a\n### A sub\nsub\n## B\nother\n", encoding="utf-8")
    monkeypatch.setattr(uihelp, "BASE", str(tmp_path))
    s = uihelp.section("doc.md", "A one")
    assert "text a" in s and "sub" in s and "other" not in s
    assert uihelp.section("doc.md", "missing") == "" and uihelp.section("nofile.md", "A") == ""


def test_links_are_flattened_and_images_collected(tmp_path, monkeypatch):
    (tmp_path / "img.png").write_bytes(b"")
    (tmp_path / "doc.md").write_text("## Topic\nSee [the guide](G.md).\n![shot](img.png)\n", encoding="utf-8")
    monkeypatch.setattr(uihelp, "BASE", str(tmp_path))
    monkeypatch.setitem(uihelp.TOPICS, "t", ("T", [("doc.md", "Topic")]))
    _t, text, images = uihelp.topic_content("t")
    assert "See the guide." in text and images == [str(tmp_path / "img.png")]


def test_dialog_shows_text_and_cycles_pictures():
    d = uihelp.HelpDialog("thread")
    assert "Thread" in d.title and d.text.toPlainText()
    assert len(d.images) > 1
    d.next_btn.click()
    assert d.caption.text().startswith("2 /")
    d.prev_btn.click()
    d.prev_btn.click()
    assert d.caption.text() == f"{len(d.images)} / {len(d.images)}"
    assert uihelp.HelpDialog("unknown").text.toPlainText().startswith("No help")


def test_help_button_opens_the_chosen_topic(monkeypatch):
    opened = []
    monkeypatch.setattr(uihelp.HelpDialog, "exec_", lambda self: opened.append(self.title))
    page = ["cal_motor"]
    btn = uihelp.help_button(lambda: page[0])
    btn.click()
    page[0] = "cal_machine"
    btn.click()
    assert opened == ["Calibration \u2013 MOTOR", "Calibration \u2013 MACHINE"]


def test_every_screen_has_a_help_button(hw_state):
    from ui.app import MainWindow
    hw, _st = hw_state
    w = MainWindow(hw=hw)
    try:
        for i in range(w._stack.count()):
            screen = w._stack.widget(i)
            assert screen.findChildren(QPushButton, "help_btn"), f"{type(screen).__name__} has no ?"
        cal = w._stack.widget(w.IDX_AUTOCAL)
        for idx, topic in enumerate(cal.HELP_TOPICS):
            cal._pages.setCurrentIndex(idx)
            assert cal.help_topic() == topic
    finally:
        w.close()
