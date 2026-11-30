"""
Settings backups and versions
=============================
Numbered snapshots of everything the operator can change at run time: the
calibration (autocal.json) and the operator settings (user_settings.json).

* A new version is written automatically whenever a calibration or a Settings
  value is saved, and once at start-up; identical content is not stored twice.
* ``diff`` lists every value that differs between a version and now.
* ``restore`` makes a version live again (after backing up the current state).

Files: ``<SETTINGS_BACKUP_DIR>/v0001_20261130-142501.json``; the newest
SETTINGS_BACKUP_KEEP versions are kept.
"""

from __future__ import annotations

import datetime
import glob
import json
import logging
import os
import re
from dataclasses import dataclass

import config as cfg
from log_setup import KV

log = logging.getLogger("core.backup")

_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_NAME = re.compile(r"v(\d+)_[\d-]+\.json$")
VOLATILE = {"saved", "version"}   # write timestamp and file-format number, not settings


@dataclass
class Version:
    number: int
    time: str
    reason: str
    path: str
    files: dict

    @property
    def label(self) -> str:
        return f"v{self.number}  \u00b7  {self.time.replace('T', ' ')}  \u00b7  {self.reason}"


def backup_dir() -> str:
    d = cfg.SETTINGS_BACKUP_DIR
    return d if os.path.isabs(d) else os.path.join(_BASE_DIR, d)


def _sources() -> dict[str, str]:
    from core import autocal, settings_store
    return {"autocal": autocal._path(), "user_settings": settings_store._path()}


def _load(path: str) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def current() -> dict:
    """The live files' content: {"autocal": {...}, "user_settings": {...}}."""
    return {name: _load(path) for name, path in _sources().items()}


def _comparable(files: dict) -> dict:
    return {name: {k: v for k, v in (data or {}).items() if k not in VOLATILE}
            for name, data in files.items()}


def versions() -> list[Version]:
    """All versions, newest first; unreadable files are skipped."""
    out = []
    for path in glob.glob(os.path.join(backup_dir(), "v*.json")):
        m = _NAME.search(os.path.basename(path))
        data = _load(path)
        if not m or not isinstance(data.get("files"), dict):
            continue
        out.append(Version(int(m.group(1)), str(data.get("time", "")), str(data.get("reason", "")),
                           path, data["files"]))
    return sorted(out, key=lambda v: v.number, reverse=True)


def snapshot(reason: str, force: bool = False) -> Version | None:
    """Store the current settings as a new version (None if nothing changed)."""
    files = current()
    existing = versions()
    if existing and not force and _comparable(existing[0].files) == _comparable(files):
        return None
    number = (existing[0].number + 1) if existing else 1
    now = datetime.datetime.now()
    path = os.path.join(backup_dir(), f"v{number:04d}_{now:%Y%m%d-%H%M%S}.json")
    entry = {"version": number, "time": now.isoformat(timespec="seconds"), "reason": reason,
             "files": files}
    try:
        os.makedirs(backup_dir(), exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(entry, fh, indent=2, sort_keys=True)
        os.replace(path + ".tmp", path)
    except OSError as exc:
        log.warning("Could not write settings backup: %s", exc)
        return None
    for old in existing[max(0, cfg.SETTINGS_BACKUP_KEEP - 1):]:
        try:
            os.remove(old.path)
        except OSError:
            pass
    log.info(KV("settings.backup", version=number, reason=reason.replace(" ", "_")))
    return Version(number, entry["time"], reason, path, files)


def flatten(data, prefix: str = "") -> dict:
    """{"a": {"b": 1}} -> {"a.b": 1}; lists stay values."""
    out = {}
    if isinstance(data, dict):
        for k, v in data.items():
            if k in VOLATILE:
                continue
            out.update(flatten(v, f"{prefix}{k}."))
    elif prefix:
        out[prefix[:-1]] = data
    return out


def diff(old: dict, new: dict) -> list[tuple[str, object, object]]:
    """[(setting, value in old, value in new)] for every setting that differs (None = absent)."""
    a, b = flatten(old), flatten(new)
    return [(k, a.get(k), b.get(k)) for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)]


def restore(version: Version) -> list[tuple[str, object, object]]:
    """Make *version* live: back up now, write its files, re-apply them.  Returns the changes."""
    from core import autocal, settings_store
    from core.state_manager import get_state
    changes = diff(current(), version.files)
    snapshot(f"before restore of v{version.number}")
    for name, path in _sources().items():
        data = version.files.get(name) or {}
        try:
            if data:
                with open(path + ".tmp", "w", encoding="utf-8") as fh:
                    json.dump(data, fh, indent=2)
                os.replace(path + ".tmp", path)
            elif os.path.exists(path):
                os.remove(path)
        except OSError as exc:
            log.warning("Could not restore %s: %s", path, exc)
    autocal.reset_to_defaults()
    autocal.load_and_apply()
    settings_store.reset_prefs_to_defaults()
    settings_store.apply_prefs()
    st = get_state()
    for axis in ("x", "z"):
        setattr(st, f"jog_ratio_{axis}", settings_store.load_jog_ratio(axis))
        setattr(st, f"invert_{axis}", settings_store.load_invert(axis))
    log.warning(KV("settings.restore", version=version.number, changes=len(changes)))
    return changes
