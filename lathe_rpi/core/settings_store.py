"""
Persistent user settings
========================
Tiny JSON store for operator-adjustable values that must survive a restart
(currently the handwheel jog ratio).  Failures are never fatal: a missing or
corrupt file just means the config defaults are used.
"""

from __future__ import annotations

import json
import logging
import os

import config as cfg

log = logging.getLogger(__name__)

_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _path() -> str:
    path = cfg.USER_SETTINGS_FILE
    return path if os.path.isabs(path) else os.path.join(_BASE_DIR, path)


def _read() -> dict:
    try:
        with open(_path(), "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        log.warning("Could not read user settings (%s); using defaults", exc)
        return {}


def _limits(axis: str) -> tuple[float, float, float]:
    return cfg.JOG_RATIO_MIN, cfg.JOG_RATIO_MAX, cfg.JOG_RATIO_DEFAULT


def load_jog_ratio(axis: str) -> float:
    """Saved jog ratio for 'x' or 'z', clamped to the config limits."""
    lo, hi, default = _limits(axis)
    data = _read()
    # "jog_ratio" is the single-slider key from before per-axis ratios (X).
    raw = data.get(f"jog_ratio_{axis}", data.get("jog_ratio") if axis == "x" else None)
    try:
        ratio = float(default if raw is None else raw)
    except (TypeError, ValueError):
        ratio = default
    return min(max(ratio, lo), hi)


def save_jog_ratio(axis: str, ratio: float) -> None:
    data = _read()
    data[f"jog_ratio_{axis}"] = round(float(ratio), 3)
    _write(data)


def load_x_dir_invert() -> bool:
    raw = _read().get("x_dir_invert")
    return cfg.X_DIR_INVERT if raw is None else bool(raw)


def save_x_dir_invert(invert: bool) -> None:
    data = _read()
    data["x_dir_invert"] = bool(invert)
    _write(data)


def _write(data: dict) -> None:
    path = _path()
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        os.replace(tmp, path)  # atomic: no half-written file on power loss
    except OSError as exc:
        log.warning("Could not save user settings: %s", exc)
