"""
Sounds
======
Best-effort audio cues: the limit alarm WAV plus short beeps for "pass done",
"job done" and "move done".  Playback is non-blocking (aplay on the Pi, HDMI
first, then the ALSA default); with no player the system beep is used.

    sounds.play("limit")        # LIMIT_SOUND
    sounds.play("pass_done")    # SOUND_EVENTS
    sounds.play("job_done")

Set LATHE_MUTE=1 to silence everything (screenshots, CI).
"""

from __future__ import annotations

import math
import os
import shutil
import struct
import subprocess
import threading
import time
import wave

import config as cfg

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_DEVICES = ("hdmi:CARD=vc4hdmi1,DEV=0", "hdmi:CARD=vc4hdmi0,DEV=0", "default")
_good_device: str | None = None

# (frequency Hz, duration s) notes for the generated event beeps.
TONES = {
    "pass_done": [(880, 0.07), (1320, 0.09)],
    "job_done": [(660, 0.12), (880, 0.12), (1320, 0.22)],
    "move_done": [(1320, 0.08)],
}


def muted() -> bool:
    return os.environ.get("LATHE_MUTE", "").strip() not in ("", "0")


def enabled(event: str) -> bool:
    if muted():
        return False
    if event == "limit":
        return bool(getattr(cfg, "LIMIT_SOUND", True))
    return bool(getattr(cfg, "SOUND_EVENTS", True))


def resolve_wav(rel: str | None) -> str | None:
    """Absolute path of an existing WAV (relative paths are from the project dir)."""
    if not rel:
        return None
    path = rel if os.path.isabs(rel) else os.path.join(_BASE, rel)
    return path if os.path.isfile(path) else None


def write_tone(path: str, notes: list[tuple[float, float]], rate: int = 22050) -> str:
    """Write a short 16-bit mono WAV of the notes, with a soft attack/release."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    frames = bytearray()
    for freq, dur in notes:
        n = int(rate * dur)
        fade = max(1, int(rate * 0.008))
        for i in range(n):
            env = min(1.0, i / fade, (n - i) / fade)
            frames += struct.pack("<h", int(0.45 * 32767 * env * math.sin(2 * math.pi * freq * i / rate)))
        frames += b"\x00\x00" * int(rate * 0.02)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    return path


def event_wav(event: str) -> str | None:
    """WAV for an event; the beeps are generated into assets/sounds/ if missing."""
    if event == "limit":
        return resolve_wav(getattr(cfg, "LIMIT_SOUND_FILE", "assets/sounds/limit_alarm.wav"))
    if event not in TONES:
        return None
    rel = f"assets/sounds/{event}.wav"
    path = resolve_wav(rel)
    if path is None:
        try:
            path = write_tone(os.path.join(_BASE, rel), TONES[event])
        except OSError:
            return None
    return path


def spawn_wav_player(wav: str) -> bool:
    """Start aplay without waiting for it; True if a device accepted the file."""
    global _good_device
    if not shutil.which("aplay"):
        return False
    devices = (_good_device,) if _good_device else _DEVICES
    for device in devices:
        try:
            proc = subprocess.Popen(["aplay", "-D", device, "-q", wav],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            continue
        # aplay fails fast if the device is unusable.
        time.sleep(0.1)
        if proc.poll() is None or proc.returncode == 0:
            _good_device = device
            return True
    if _good_device:          # the remembered device went away: search again next time
        _good_device = None
    return False


def _beep() -> None:
    try:
        from PyQt5.QtWidgets import QApplication
        QApplication.beep()
    except Exception:
        pass


def play(event: str, background: bool = True) -> bool:
    """Play the cue for *event*; returns False when sounds are off for it."""
    if not enabled(event):
        return False
    wav = event_wav(event)
    if not wav or not shutil.which("aplay"):
        _beep()
        return True
    if background:
        threading.Thread(target=spawn_wav_player, args=(wav,), name="sound", daemon=True).start()
    elif not spawn_wav_player(wav):
        _beep()
    return True
