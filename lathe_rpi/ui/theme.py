"""
Industrial Dark Theme
=====================
PyQt5 stylesheet and colour constants for the MbW Lathe HMI.
Designed for readability on a 7-inch 800×480 touch panel in a workshop
environment (high-contrast, large touch targets, no small text).
"""

from PyQt5.QtGui import QColor, QFont

# ── Colour palette ────────────────────────────────────────────────────────────
CLR_BG          = "#0d0d0d"   # near-black background
CLR_PANEL       = "#1a1a1a"   # card / panel surface
CLR_BORDER      = "#2e2e2e"   # subtle panel border
CLR_ACCENT      = "#00c8ff"   # cyan accent (active values / highlights)
CLR_ACCENT_DIM  = "#007a9a"   # dim accent (inactive / labels)
CLR_GREEN       = "#00e676"   # status OK
CLR_AMBER       = "#ffab00"   # warning
CLR_RED         = "#ff1744"   # error / limit / estop
CLR_TEXT        = "#e0e0e0"   # primary text
CLR_TEXT_DIM    = "#ffffff"   # label text (white for readability on the dark UI)
CLR_BTN_NORMAL  = "#1e3a4a"   # button background (normal)
CLR_BTN_HOVER   = "#1e5070"   # button hover / pressed
CLR_BTN_ACTIVE  = "#00c8ff"   # button when toggled active
CLR_MODE_BAR    = "#111827"   # mode strip background

# ── Fonts ─────────────────────────────────────────────────────────────────────
FONT_MONO_LARGE = QFont("JetBrains Mono, Consolas, Monospace", 48, QFont.Bold)
FONT_MONO_MED   = QFont("JetBrains Mono, Consolas, Monospace", 28, QFont.Bold)
FONT_MONO_SMALL = QFont("JetBrains Mono, Consolas, Monospace", 16)
FONT_LABEL      = QFont("Segoe UI, Helvetica, Arial", 13)
FONT_LABEL_SM   = QFont("Segoe UI, Helvetica, Arial", 11)
FONT_BTN        = QFont("Segoe UI, Helvetica, Arial", 14, QFont.Bold)

# ── Master stylesheet ─────────────────────────────────────────────────────────
STYLESHEET = f"""
QWidget {{
    background-color: {CLR_BG};
    color: {CLR_TEXT};
    font-family: "Segoe UI", Helvetica, Arial;
}}

/* ── DRO value labels ─── */
QLabel#dro_value {{
    color: {CLR_ACCENT};
    padding-right: 10px;
    font-size: 62px;
    font-weight: bold;
    font-family: "JetBrains Mono", Consolas, Monospace;
}}

QLabel#dro_value_dimmed {{
    color: {CLR_ACCENT_DIM};
    padding-right: 10px;
    font-size: 62px;
    font-weight: bold;
    font-family: "JetBrains Mono", Consolas, Monospace;
}}

/* DRO value while its axis limit switch is hit: the two styles alternate (blink) */
QLabel#dro_value_alarm {{
    color: {CLR_RED};
    padding-right: 10px;
    font-size: 62px;
    font-weight: bold;
    font-family: "JetBrains Mono", Consolas, Monospace;
    background-color: #3a0010;
    border: 3px solid {CLR_RED};
    border-radius: 6px;
}}

QLabel#dro_value_alarm_on {{
    color: white;
    padding-right: 10px;
    font-size: 62px;
    font-weight: bold;
    font-family: "JetBrains Mono", Consolas, Monospace;
    background-color: {CLR_RED};
    border: 3px solid white;
    border-radius: 6px;
}}

QLabel#dro_axis_label {{
    color: {CLR_ACCENT};
    background: transparent;
    font-size: 38px;
    font-weight: bold;
    padding-right: 6px;
}}

QLabel#dro_unit_label {{
    color: {CLR_TEXT_DIM};
    background: transparent;
    font-size: 20px;
    padding-left: 4px;
}}

QLabel#dro_mem_label {{
    color: {CLR_ACCENT};
    background: transparent;
    font-size: 16px;
    border: 1px solid {CLR_ACCENT_DIM};
    border-radius: 4px;
    padding: 2px 6px;
    min-width: 38px;
    max-width: 48px;
    max-height: 30px;
}}

/* ── Speed / Feed panel ─── */
QLabel#rpm_value {{
    color: {CLR_GREEN};
    font-size: 32px;
    font-weight: bold;
    font-family: "JetBrains Mono", Consolas, Monospace;
}}

QLabel#feed_value {{
    color: {CLR_AMBER};
    font-size: 32px;
    font-weight: bold;
    font-family: "JetBrains Mono", Consolas, Monospace;
}}

QLabel#panel_label {{
    color: {CLR_TEXT_DIM};
    background: transparent;
    font-size: 17px;
    font-weight: bold;
}}

/* ── Cards / panels ─── */
QFrame#card {{
    background-color: {CLR_PANEL};
    border: 1px solid {CLR_BORDER};
    border-radius: 8px;
}}

/* ── Mode bar ─── */
QFrame#mode_bar {{
    background-color: {CLR_MODE_BAR};
    border-top: 1px solid {CLR_BORDER};
}}

/* ── Touchable buttons ─── */
QPushButton {{
    background-color: {CLR_BTN_NORMAL};
    color: {CLR_TEXT};
    border: 1px solid {CLR_BORDER};
    border-radius: 6px;
    font-size: 14px;
    font-weight: bold;
    min-height: 52px;
    padding: 0 12px;
}}

QPushButton:pressed {{
    background-color: {CLR_BTN_HOVER};
    border-color: {CLR_ACCENT};
}}

QPushButton:checked {{
    background-color: {CLR_BTN_ACTIVE};
    color: {CLR_BG};
    border-color: {CLR_ACCENT};
}}

QPushButton#dir_btn {{
    min-height: 40px;
    font-size: 20px;
    border-radius: 6px;
    padding: 0 4px;
}}

/* Compact handwheel-direction switch: lit amber when reversed */
QPushButton#wheel_toggle {{
    min-height: 32px;
    max-height: 32px;
    min-width: 122px;
    font-size: 12px;
    padding: 0 6px;
    border-radius: 16px;
}}

QPushButton#wheel_toggle:checked {{
    background-color: {CLR_AMBER};
    color: #2a1c00;
    border-color: {CLR_AMBER};
}}

QPushButton#mode_btn {{
    min-height: 56px;
    border-radius: 8px;
    font-size: 15px;
}}

QPushButton#danger_btn {{
    background-color: #3a0010;
    color: {CLR_RED};
    border-color: {CLR_RED};
    font-size: 18px;
    font-weight: bold;
    min-height: 64px;
}}

QPushButton#danger_btn:pressed {{
    background-color: {CLR_RED};
    color: white;
}}

/* ── Z-STOP status label ─── */
QLabel#zstop_set {{
    color: {CLR_ACCENT};
    font-size: 17px;
    font-family: "JetBrains Mono", Consolas;
    border: 1px solid {CLR_ACCENT_DIM};
    border-radius: 4px;
    padding: 3px 8px;
}}

QLabel#zstop_notset {{
    color: {CLR_TEXT_DIM};
    font-size: 17px;
    border: 1px solid {CLR_BORDER};
    border-radius: 4px;
    padding: 3px 8px;
}}

/* ── Limit / estop indicators ─── */
QLabel#limit_ok, QLabel#limit_triggered, QLabel#halfnut_off, QLabel#halfnut_on {{
    font-size: 20px;
    font-weight: bold;
    border-radius: 6px;
    padding: 6px 2px;
    min-height: 30px;
}}

QLabel#limit_ok {{
    color: #00210f;
    background-color: {CLR_GREEN};
}}

QLabel#limit_triggered {{
    color: white;
    background-color: {CLR_RED};
}}

QLabel#halfnut_off {{
    color: {CLR_TEXT_DIM};
    background-color: {CLR_BORDER};
}}

QLabel#halfnut_on {{
    color: #2a1c00;
    background-color: {CLR_AMBER};
}}

/* ── Limit-hit warning strip (always visible; flashes red while a limit is hit) ─── */
QLabel#alarm_banner_ok {{
    color: {CLR_GREEN};
    background-color: {CLR_PANEL};
    border: 2px solid {CLR_BORDER};
    border-radius: 8px;
    font-size: 17px;
    font-weight: bold;
    padding: 2px 6px;
}}

QLabel#alarm_banner_job {{
    color: {CLR_ACCENT};
    background-color: {CLR_PANEL};
    border: 2px solid {CLR_ACCENT};
    border-radius: 8px;
    font-size: 15px;
    font-weight: bold;
    padding: 2px 6px;
}}
QProgressBar#job_bar {{
    background-color: {CLR_BORDER};
    border: none;
    border-radius: 3px;
}}
QProgressBar#job_bar::chunk {{
    background-color: {CLR_ACCENT};
    border-radius: 3px;
}}
QLabel#alarm_banner_on {{
    color: white;
    background-color: {CLR_RED};
    border: 2px solid white;
    border-radius: 8px;
    font-size: 20px;
    font-weight: bold;
    padding: 2px 6px;
}}

QLabel#alarm_banner_off {{
    color: {CLR_RED};
    background-color: #2a0008;
    border: 2px solid {CLR_RED};
    border-radius: 8px;
    font-size: 20px;
    font-weight: bold;
    padding: 2px 6px;
}}

/* + / - buttons beside the jog slider */
QPushButton#step_btn {{
    min-height: 36px;
    min-width: 40px;
    max-width: 46px;
    font-size: 22px;
    padding: 0;
    border-radius: 8px;
}}

/* ── Wizard screen prompt text ─── */
QLabel#wizard_prompt {{
    color: {CLR_TEXT};
    font-size: 20px;
    font-weight: bold;
    padding: 6px 0;
}}

QLabel#wizard_value {{
    color: {CLR_ACCENT};
    font-size: 32px;
    font-weight: bold;
    font-family: "JetBrains Mono", Consolas;
}}

/* ── Wizard layout (ui/wizard.py) ─── */
QLabel#wizard_title {{
    color: {CLR_ACCENT};
    font-size: 22px;
    font-weight: bold;
}}

QLabel#wizard_dro {{
    color: {CLR_ACCENT};
    font-size: 17px;
    font-weight: bold;
    font-family: "JetBrains Mono", Consolas, Monospace;
}}

QLabel#hero_value {{
    color: {CLR_ACCENT};
    font-size: 36px;
    font-weight: bold;
    font-family: "JetBrains Mono", Consolas, Monospace;
    background: transparent;
}}

QLabel#hero_sub {{
    color: {CLR_TEXT};
    font-size: 16px;
    background: transparent;
}}

QLabel#summary_key {{
    color: {CLR_TEXT};
    font-size: 16px;
    background: transparent;
}}

QLabel#summary_val {{
    color: {CLR_ACCENT};
    font-size: 17px;
    font-weight: bold;
    background: transparent;
}}

QPushButton#wizard_step {{
    min-width: 76px;
    max-width: 76px;
    min-height: 76px;
    max-height: 76px;
    font-size: 40px;
    padding: 0;
    border-radius: 14px;
}}

QPushButton#wizard_primary {{
    background-color: #003320;
    color: {CLR_GREEN};
    border: 2px solid {CLR_GREEN};
    font-size: 20px;
    min-width: 240px;
    min-height: 56px;
    border-radius: 10px;
}}

QPushButton#wizard_primary:pressed {{
    background-color: {CLR_GREEN};
    color: #00210f;
}}

QPushButton#wizard_exit {{
    color: {CLR_RED};
    border: 2px solid {CLR_RED};
    font-size: 17px;
    min-width: 130px;
    min-height: 56px;
    border-radius: 10px;
}}

QProgressBar#wizard_bar {{
    background-color: {CLR_BORDER};
    border: none;
    border-radius: 5px;
}}

QProgressBar#wizard_bar::chunk {{
    background-color: {CLR_GREEN};
    border-radius: 5px;
}}

/* ── Separator ─── */
QFrame[frameShape="4"] {{
    color: {CLR_BORDER};
    margin: 4px 0;
}}

/* ── Scrollbar (if needed) ─── */
QScrollBar:vertical {{
    width: 8px;
    background: {CLR_PANEL};
}}

QScrollBar::handle:vertical {{
    background: {CLR_BORDER};
    border-radius: 4px;
    min-height: 30px;
}}
"""

# Whole-screen limit alarm: set on the main screen while a limit switch is hit; the two
# phases alternate (blink).  A parent's style sheet beats the application one, so these win.
_ALARM_RED = "#d6112b"
ALARM_SCREEN_ON = f"""
QWidget#main_screen {{ background-color: #8f0016; }}
QFrame#card {{ background-color: {_ALARM_RED}; border: 2px solid white; }}
QFrame#mode_bar {{ background-color: #5c000d; border-top: 2px solid white; }}
QLabel#dro_axis_label, QLabel#dro_unit_label, QLabel#panel_label,
QLabel#rpm_value, QLabel#feed_value {{ color: white; }}
QLabel#dro_mem_label {{ color: white; border-color: white; }}
QLabel#dro_value, QLabel#dro_value_alarm {{
    background-color: #5c000d; color: white; border: 2px solid white; border-radius: 6px; }}
QLabel#dro_value_alarm_on {{
    background-color: white; color: {_ALARM_RED}; border: 2px solid white; border-radius: 6px; }}
QLabel#zstop_set, QLabel#zstop_notset {{ color: white; border-color: white; }}
QLabel#limit_ok, QLabel#halfnut_off {{ background-color: #5c000d; color: #ffd0d6; }}
QLabel#limit_triggered {{ background-color: white; color: {_ALARM_RED}; }}
QLabel#alarm_banner_on {{ background-color: white; color: {_ALARM_RED}; border-color: white; }}
"""

ALARM_SCREEN_OFF = f"""
QWidget#main_screen {{ background-color: #1c0008; }}
QFrame#card {{ background-color: #3a0010; border: 2px solid {CLR_RED}; }}
QFrame#mode_bar {{ background-color: #24000c; border-top: 2px solid {CLR_RED}; }}
QLabel#dro_axis_label, QLabel#dro_unit_label, QLabel#panel_label,
QLabel#rpm_value, QLabel#feed_value {{ color: #ff8a9a; }}
QLabel#dro_mem_label {{ color: #ff8a9a; border-color: {CLR_RED}; }}
QLabel#dro_value, QLabel#dro_value_alarm, QLabel#dro_value_alarm_on {{
    background-color: #14000a; color: #ff5a72; border: 2px solid {CLR_RED}; border-radius: 6px; }}
QLabel#zstop_set, QLabel#zstop_notset {{ color: #ff8a9a; border-color: {CLR_RED}; }}
QLabel#limit_ok, QLabel#halfnut_off {{ background-color: #14000a; color: #ff8a9a; }}
"""
