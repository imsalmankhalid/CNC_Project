"""
On-screen help
==============
Every screen has a round "?" button.  It opens the matching section of README.md
or CALIBRATION_GUIDE.md (read at run time, so the help is always the manual) with
its screenshots on the right.

    help_button("main", parent)              # fixed topic
    help_button(lambda: "cal_motor", parent)  # topic chosen when tapped
"""

from __future__ import annotations

import os
import re
from typing import Callable, Union

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QPixmap
from PyQt5.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QPushButton, QScroller, QTextBrowser, QVBoxLayout, QWidget,
)

from ui.theme import CLR_ACCENT

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_README, _CAL = "README.md", "CALIBRATION_GUIDE.md"

# topic -> (title, [(file, heading text to find), ...])
TOPICS: dict[str, tuple[str, list[tuple[str, str]]]] = {
    "main": ("DRO screen", [(_README, "6.1 Main DRO screen"), (_README, "7.1 Manual turning"),
                            (_README, "7.5 Stopping")]),
    "modes": ("Mode menu", [(_README, "6.2 Mode menu")]),
    "settings": ("Settings & machine info", [(_README, "6.3 Settings")]),
    "thread": ("Thread cutting", [(_README, "7.2 Thread cutting"), (_README, "6.4 Wizard screens")]),
    "profile": ("Profile / taper", [(_README, "7.3 Profile"), (_README, "6.4 Wizard screens")]),
    "radius": ("Radius / sphere", [(_README, "7.4 Radius"), (_README, "6.4 Wizard screens")]),
    "cal_motor": ("Calibration \u2013 MOTOR", [(_CAL, "Step 1 \u2013 MOTOR"), (_CAL, "Using the controls")]),
    "cal_handwheel": ("Calibration \u2013 HANDWHEEL", [(_CAL, "Step 2 \u2013 HANDWHEEL")]),
    "cal_backlash": ("Calibration \u2013 BACKLASH", [(_CAL, "Step 3 \u2013 BACKLASH")]),
    "cal_review": ("Calibration \u2013 REVIEW", [(_CAL, "Step 4 \u2013 REVIEW"), (_CAL, "Step 5 \u2013 Check")]),
    "cal_machine": ("Calibration \u2013 MACHINE", [(_CAL, "Step 6 \u2013 MACHINE")]),
    "cal_backup": ("Settings backups", [(_CAL, "What is saved")]),
}

_IMG = re.compile(r"!\[[^\]]*\]\(([^)\s]+)[^)]*\)")
_LINK = re.compile(r"\[([^\]]+)\]\([^)]+\)")


def section(path: str, heading: str) -> str:
    """Markdown under the first heading containing *heading*, up to the next heading of the same or higher level."""
    try:
        with open(os.path.join(BASE, path), encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return ""
    out, level = [], 0
    for line in lines:
        m = re.match(r"^(#+)\s+(.*)", line)
        if m and level and len(m.group(1)) <= level:
            break
        if level:
            out.append(line)
        elif m and heading.lower() in m.group(2).lower():
            level = len(m.group(1))
            out.append("### " + m.group(2))
    return "\n".join(out).strip()


def topic_content(topic: str) -> tuple[str, str, list[str]]:
    """(title, markdown without images or links, absolute image paths) for a topic."""
    title, parts = TOPICS.get(topic, ("Help", []))
    text = "\n\n".join(s for s in (section(f, h) for f, h in parts) if s)
    images = []
    for rel in _IMG.findall(text):
        path = os.path.join(BASE, rel)
        if os.path.isfile(path) and path not in images:
            images.append(path)
    text = _LINK.sub(r"\1", _IMG.sub("", text))
    return title, text or "No help text found for this screen.", images


class HelpDialog(QDialog):
    def __init__(self, topic: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowFlags(self.windowFlags() | Qt.FramelessWindowHint)
        self.setObjectName("main_screen")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.title, text, self.images = topic_content(topic)
        self._img = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 8, 12, 10)
        root.setSpacing(6)
        head = QHBoxLayout()
        title = QLabel(f"?  {self.title}")
        title.setObjectName("wizard_title")
        head.addWidget(title, 1)
        close = QPushButton("\u2715  CLOSE")
        close.setObjectName("wizard_exit")
        close.clicked.connect(self.accept)
        head.addWidget(close)
        root.addLayout(head)

        body = QHBoxLayout()
        body.setSpacing(10)
        self.text = QTextBrowser()
        self.text.setOpenLinks(False)
        self.text.setMarkdown(text)
        self.text.setStyleSheet("font-size: 15px;")
        QScroller.grabGesture(self.text.viewport(), QScroller.LeftMouseButtonGesture)
        body.addWidget(self.text, 3)

        self.picture = QLabel()
        self.picture.setAlignment(Qt.AlignCenter)
        self.caption = QLabel()
        self.caption.setAlignment(Qt.AlignCenter)
        if self.images:
            side = QVBoxLayout()
            side.addWidget(self.picture, 1)
            nav = QHBoxLayout()
            self.prev_btn, self.next_btn = QPushButton("\u25c0"), QPushButton("\u25b6")
            for b, d in ((self.prev_btn, -1), (self.next_btn, 1)):
                b.setObjectName("step_btn")
                b.clicked.connect(lambda _=False, d=d: self.show_image(self._img + d))
            nav.addWidget(self.prev_btn)
            nav.addWidget(self.caption, 1)
            nav.addWidget(self.next_btn)
            side.addLayout(nav)
            holder = QWidget()
            holder.setLayout(side)
            body.addWidget(holder, 2)
            self.show_image(0)
        root.addLayout(body, 1)
        if parent is not None and parent.window() is not None:
            self.resize(parent.window().size())
        else:
            self.resize(800, 480)

    def show_image(self, index: int) -> None:
        if not self.images:
            return
        self._img = index % len(self.images)
        pix = QPixmap(self.images[self._img])
        self.picture.setPixmap(pix.scaledToWidth(300, Qt.SmoothTransformation))
        self.caption.setText(f"{self._img + 1} / {len(self.images)}")


def help_button(topic: Union[str, Callable[[], str]], parent=None, w: int = 44, h: int = 44) -> QPushButton:
    btn = QPushButton("?", parent)
    btn.setObjectName("help_btn")
    btn.setFixedSize(w, h)
    btn.setToolTip("Help for this screen")
    btn.setStyleSheet(f"QPushButton#help_btn {{ border: 2px solid {CLR_ACCENT}; border-radius: {min(w, h) // 2}px;"
                      f" color: {CLR_ACCENT}; font-size: 22px; font-weight: bold; padding: 0;"
                      f" min-width: {w}px; max-width: {w}px; min-height: {h}px; max-height: {h}px; }}")

    def show():
        name = topic() if callable(topic) else topic
        HelpDialog(name, btn).exec_()
    btn.clicked.connect(show)
    return btn
