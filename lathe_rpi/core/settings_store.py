"""
Persistent user settings
========================
Tiny JSON store for operator-adjustable values that must survive a restart
(handwheel jog ratio and direction, Settings-screen preferences).  Failures are
never fatal: a missing or corrupt file just means the config defaults are used.
"""

from __future__ import annotations

import json
import logging
import os

import config as cfg
from log_setup import KV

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
    if axis == "z":
        return cfg.JOG_RATIO_MIN, cfg.JOG_Z_RATIO_MAX, cfg.JOG_Z_RATIO_DEFAULT
    return cfg.JOG_RATIO_MIN, cfg.JOG_X_RATIO_MAX, cfg.JOG_X_RATIO_DEFAULT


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


def load_invert(axis: str) -> bool:
    """Saved handwheel-direction invert flag for 'x' or 'z'."""
    return bool(_read().get(f"invert_{axis}", False))


def save_invert(axis: str, invert: bool) -> None:
    log.info(KV("settings.change", key=f"invert_{axis}", value=bool(invert)))
    data = _read()
    data[f"invert_{axis}"] = bool(invert)
    _write(data)


def save_jog_ratio(axis: str, ratio: float) -> None:
    data = _read()
    data[f"jog_ratio_{axis}"] = round(float(ratio), 3)
    _write(data)


# Operator preferences from the Settings screen: config.py name -> (type, min, max).
PREFS = {
    "DEFAULT_UNIT_MM": (bool, None, None),
    "LIMIT_SOUND": (bool, None, None),
    "SOUND_EVENTS": (bool, None, None),
    "THRD_AUTO_SPRING": (int, 0, 4),
    "THRD_C391": (float, 5.0, 30.0),
}
_PREF_DEFAULTS = {k: getattr(cfg, k) for k in PREFS}   # config.py values, before any file


def _clean(key: str, value):
    kind, lo, hi = PREFS[key]
    value = kind(value)
    return value if lo is None else min(max(value, lo), hi)


def load_prefs() -> dict:
    """Saved preferences, validated; unknown or bad entries are dropped."""
    out = {}
    for key, value in _read().get("prefs", {}).items():
        if key in PREFS:
            try:
                out[key] = _clean(key, value)
            except (TypeError, ValueError):
                log.warning("Ignoring bad setting %s=%r", key, value)
    return out


def apply_prefs() -> None:
    """Override config.py with the saved preferences (called at start-up)."""
    for key, value in load_prefs().items():
        setattr(cfg, key, value)


def save_pref(key: str, value) -> None:
    """Apply one preference now and keep it for the next start."""
    value = _clean(key, value)
    log.info(KV("settings.change", key=key, value=value))
    setattr(cfg, key, value)
    data = _read()
    data.setdefault("prefs", {})[key] = value
    _write(data)
    from core import settings_backup
    settings_backup.snapshot(f"setting {key}")


def reset_prefs_to_defaults() -> None:
    """Put every preference back to its config.py value (before re-applying a file)."""
    for key, value in _PREF_DEFAULTS.items():
        setattr(cfg, key, value)


def _write(data: dict) -> None:
    path = _path()
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        os.replace(tmp, path)  # atomic: no half-written file on power loss
    except OSError as exc:
        log.warning("Could not save user settings: %s", exc)
