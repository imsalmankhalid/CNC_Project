"""
Central logging configuration for the MbW Lathe application.

Call ``setup_logging()`` once at start-up (done automatically by main.py /
ui.app.run_app()).  It configures the root logger so every module's logs go to
the console and/or a rotating log file, based on the settings in config.py.

Settings (config.py):
    LOG_TO_CONSOLE   – echo logs to the terminal / stderr
    LOG_TO_FILE      – also write logs to LOG_FILE
    LOG_FILE         – file path (relative to project dir, or absolute)
    LOG_LEVEL        – "DEBUG" | "INFO" | "WARNING" | "ERROR"
    LOG_MAX_BYTES    – rotate the log file after this many bytes
    LOG_BACKUP_COUNT – how many rotated files to keep

Debug logging is forced on when DEBUG_HAL is True in config.py or the
environment variable LATHE_DEBUG_HAL=1 is set.
"""

from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler

import config as cfg

_CONFIGURED = False

_FMT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
_DATEFMT = "%H:%M:%S"


def _fmt(v) -> str:
    if isinstance(v, float):
        return f"{v:.6g}"
    if isinstance(v, (list, tuple)):
        return "[" + ",".join(_fmt(x) for x in v) + "]"
    return str(v).replace(" ", "_")


class KV:
    """Trace record ``event k=v k=v``, formatted only if the log level emits it.

    Use: ``log.debug(KV("thread.pass", n=3, infeed=-110))``.  One record per
    plan / pass / fault keeps logs small enough to hand to an agent.
    """

    __slots__ = ("event", "fields")

    def __init__(self, event: str, **fields) -> None:
        self.event, self.fields = event, fields

    def __str__(self) -> str:
        return " ".join([self.event] + [f"{k}={_fmt(v)}" for k, v in self.fields.items()])


def parse_kv(line: str) -> tuple[str, dict]:
    """Inverse of KV for a log line or message: (event, {key: str_value})."""
    event, *pairs = line.rsplit(": ", 1)[-1].split() or [""]
    return event, dict(p.split("=", 1) for p in pairs if "=" in p)


def debug_forced() -> bool:
    """Return True when debug logging should be forced on."""
    if os.environ.get("LATHE_DEBUG_HAL", "").strip() in ("1", "true", "True"):
        return True
    return bool(getattr(cfg, "DEBUG_HAL", False))


def _resolve_log_path(path: str) -> str:
    if os.path.isabs(path):
        return path
    # Relative paths are resolved against the project directory (this file's dir)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), path)


def setup_logging(force: bool = False) -> str | None:
    """
    Configure the root logger from config.py settings.

    Idempotent: calling it more than once is a no-op unless ``force`` is True.
    Returns the absolute path of the log file if file logging is enabled,
    otherwise None.
    """
    global _CONFIGURED
    if _CONFIGURED and not force:
        return None
    _CONFIGURED = True

    level_name = "DEBUG" if debug_forced() else getattr(cfg, "LOG_LEVEL", "INFO")
    level = getattr(logging, str(level_name).upper(), logging.INFO)

    root = logging.getLogger()
    root.setLevel(level)

    # Clear any handlers a stray basicConfig() may have installed so we do not
    # emit duplicate lines.
    for handler in list(root.handlers):
        root.removeHandler(handler)

    formatter = logging.Formatter(_FMT, datefmt=_DATEFMT)

    if getattr(cfg, "LOG_TO_CONSOLE", True):
        console = logging.StreamHandler()
        console.setFormatter(formatter)
        root.addHandler(console)

    log_path: str | None = None
    if getattr(cfg, "LOG_TO_FILE", False):
        log_path = _resolve_log_path(getattr(cfg, "LOG_FILE", "logs/lathe.log"))
        try:
            os.makedirs(os.path.dirname(log_path), exist_ok=True)
            file_handler = RotatingFileHandler(
                log_path,
                maxBytes=int(getattr(cfg, "LOG_MAX_BYTES", 2_000_000)),
                backupCount=int(getattr(cfg, "LOG_BACKUP_COUNT", 3)),
            )
            file_handler.setFormatter(formatter)
            root.addHandler(file_handler)
        except OSError as exc:
            root.warning("Could not open log file %s: %s", log_path, exc)
            log_path = None

    logging.getLogger("log_setup").info(
        "Logging initialised (level=%s console=%s file=%s)",
        level_name,
        getattr(cfg, "LOG_TO_CONSOLE", True),
        log_path or "off",
    )
    # Every log starts with the scale in use, so traces in counts can be read in mm.
    logging.getLogger("log_setup").info(KV(
        "machine.geometry", z_steps_mm=cfg.Z_STEPS_PER_MM, x_steps_mm=cfg.X_STEPS_PER_MM,
        z_cal=cfg.Z_STEPS_PER_MM_CAL, x_cal=cfg.X_STEPS_PER_MM_CAL, max_step_hz=cfg.MAX_STEP_RATE_HZ))
    logging.getLogger("log_setup").info(KV("session.start", **session_info()))
    _install_crash_logging()
    return log_path


def _git_version() -> str:
    import subprocess
    try:
        out = subprocess.run(["git", "describe", "--always", "--dirty"], capture_output=True, text=True,
                             timeout=2, cwd=os.path.dirname(os.path.abspath(__file__)))
        return out.stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def session_info() -> dict:
    """Date (log lines only carry the time), software version and platform."""
    import platform
    import sys
    from datetime import datetime
    return {"date": datetime.now().strftime("%Y-%m-%d"), "version": _git_version(),
            "python": platform.python_version(), "os": f"{platform.system()}-{platform.machine()}",
            "argv": sys.argv[1:] or "-"}


def _install_crash_logging() -> None:
    """Uncaught exceptions (main or worker threads) go to the log with their traceback."""
    import sys
    import threading
    crash_log = logging.getLogger("crash")

    def main_hook(kind, value, tb):
        crash_log.error(KV("system.error", thread="main", error=f"{kind.__name__}:{value}"),
                        exc_info=(kind, value, tb))

    def thread_hook(args):
        if args.exc_type is SystemExit:
            return
        name = args.thread.name if args.thread else "?"
        crash_log.error(KV("system.error", thread=name, error=f"{args.exc_type.__name__}:{args.exc_value}"),
                        exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

    sys.excepthook = main_hook
    threading.excepthook = thread_hook


TRACE_PREFIXES = ("machine.", "calib.", "motion.", "profile.", "radius.", "thread.", "halfnut.",
                  "session.", "system.", "mode.", "safety.", "settings.")


def iter_traces(lines, prefix: str = ""):
    """Yield {time, event, **fields} for each trace line in a log (other lines skipped)."""
    for line in lines:
        event, fields = parse_kv(line)
        if event.startswith(TRACE_PREFIXES) and event.startswith(prefix):
            yield {"time": line[:8], "event": event, **fields}


def make_bundle(out_dir: str | None = None) -> str:
    """Zip the logs, configuration and saved calibration/settings for a bug report."""
    import glob
    import zipfile
    from datetime import datetime
    base = os.path.dirname(os.path.abspath(__file__))
    log_path = _resolve_log_path(getattr(cfg, "LOG_FILE", "logs/lathe.log"))
    out_dir = out_dir or os.path.dirname(log_path)
    os.makedirs(out_dir, exist_ok=True)
    zip_path = os.path.join(out_dir, f"support_{datetime.now():%Y%m%d_%H%M%S}.zip")
    files = glob.glob(log_path + "*") + [os.path.join(base, f) for f in
                                         ("config.py", cfg.AUTOCAL_FILE, "autocal_history.jsonl",
                                          cfg.USER_SETTINGS_FILE)]
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            if os.path.isfile(f):
                rel = os.path.relpath(f, base)
                z.write(f, os.path.basename(f) if rel.startswith("..") else rel)
        z.writestr("version.txt", " ".join(f"{k}={v}" for k, v in session_info().items()) + "\n")
    return zip_path


if __name__ == "__main__":
    # python log_setup.py [logfile] [event-prefix]  ->  one JSON object per trace record
    # python log_setup.py --bundle                  ->  logs/support_<time>.zip for a bug report
    import json
    import sys

    if "--bundle" in sys.argv:
        print(make_bundle())
        sys.exit(0)

    path = sys.argv[1] if len(sys.argv) > 1 else _resolve_log_path(getattr(cfg, "LOG_FILE", "logs/lathe.log"))
    with open(path, encoding="utf-8", errors="replace") as f:
        for rec in iter_traces(f, sys.argv[2] if len(sys.argv) > 2 else ""):
            print(json.dumps(rec))
