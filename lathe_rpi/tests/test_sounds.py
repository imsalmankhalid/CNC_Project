"""ui/sounds.py: event beeps, the limit alarm switch, mute, and the wizard cues."""

import types
import wave

import pytest

import config as cfg
from ui import sounds
from ui.wizard import WizardScreen


@pytest.fixture
def played(monkeypatch):
    monkeypatch.setattr(cfg, "SOUND_EVENTS", True)
    monkeypatch.delenv("LATHE_MUTE", raising=False)
    calls = []
    monkeypatch.setattr(sounds, "play", lambda ev, background=True: calls.append(ev) or True)
    return calls


def test_generated_tone_is_a_valid_short_wav(tmp_path):
    path = sounds.write_tone(str(tmp_path / "t.wav"), [(880, 0.1), (1320, 0.1)])
    with wave.open(path) as w:
        assert (w.getnchannels(), w.getsampwidth()) == (1, 2)
        assert 0.2 < w.getnframes() / w.getframerate() < 0.3


def test_event_wavs_are_generated_when_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(sounds, "_BASE", str(tmp_path))
    for ev in sounds.TONES:
        path = sounds.event_wav(ev)
        assert path and path.endswith(f"{ev}.wav")
    assert sounds.event_wav("nope") is None


def test_shipped_event_wavs_exist():
    for ev in sounds.TONES:
        assert sounds.resolve_wav(f"assets/sounds/{ev}.wav"), f"assets/sounds/{ev}.wav missing"


def test_switches_and_mute(monkeypatch):
    monkeypatch.delenv("LATHE_MUTE", raising=False)
    monkeypatch.setattr(cfg, "LIMIT_SOUND", True)
    monkeypatch.setattr(cfg, "SOUND_EVENTS", False)
    assert sounds.enabled("limit") and not sounds.enabled("job_done")
    monkeypatch.setattr(cfg, "SOUND_EVENTS", True)
    assert sounds.enabled("pass_done")
    monkeypatch.setenv("LATHE_MUTE", "1")
    assert not sounds.enabled("limit") and not sounds.play("limit")


def test_limit_alarm_is_on_by_default():
    import os
    import re
    src = open(os.path.join(sounds._BASE, "config.py"), encoding="utf-8").read()
    assert re.search(r"^LIMIT_SOUND\s*=\s*True", src, re.M)
    assert re.search(r"^SOUND_EVENTS\s*=\s*True", src, re.M)


def test_play_uses_aplay_or_falls_back_to_beep(monkeypatch):
    monkeypatch.delenv("LATHE_MUTE", raising=False)
    monkeypatch.setattr(cfg, "SOUND_EVENTS", True)
    beeps, spawned = [], []
    monkeypatch.setattr(sounds, "_beep", lambda: beeps.append(1))
    monkeypatch.setattr("shutil.which", lambda _n: None)
    assert sounds.play("pass_done", background=False) and beeps == [1]
    monkeypatch.setattr("shutil.which", lambda _n: "/usr/bin/aplay")
    monkeypatch.setattr(sounds, "spawn_wav_player", lambda wav: spawned.append(wav) or True)
    sounds.play("job_done", background=False)
    assert spawned and spawned[0].endswith("job_done.wav") and beeps == [1]
    monkeypatch.setattr(sounds, "spawn_wav_player", lambda wav: False)
    sounds.play("job_done", background=False)
    assert beeps == [1, 1], "no device took it: system beep"


def test_wizard_beeps_on_pass_and_job_done(played):
    w = types.SimpleNamespace()
    for kind, prog in [("choice", None), ("ready", None), ("run", (0, 5)), ("run", (0, 5)),
                       ("run", (1, 5)), ("run", (2, 5)), ("done", None), ("done", None)]:
        WizardScreen._cue(w, kind, prog)
    assert played == ["pass_done", "pass_done", "job_done"]
