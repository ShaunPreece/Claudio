"""voice.log keeps the words the user said only while Troubleshooting's switch
is on: it is written every session, and dictation is the user's content."""

import os
import threading

import paths
import settings
from voice import recognizer as rec
from voice import voice_log
from voice.service import VoiceService


SAID = "please email the quarterly figures to my accountant"


def _recognised():
    """Run VoiceService._recognise over a fake recogniser that hears SAID,
    with one dropped segment, and return what voice.log then holds."""
    path = os.path.join(paths.logs_dir(), "voice.log")
    if os.path.exists(path):
        os.remove(path)
    heard = rec.Transcript(SAID, 2000, 300, segments=[
        rec.Segment("and the bank details", 0.9, -1.5, 1.0, dropped="no speech")])
    service = object.__new__(VoiceService)
    service._loaded = threading.Event()
    service._loaded.set()
    service._recognizer = type("Fake", (), {
        "transcribe": lambda self, audio, *_: heard})()
    service._recognise([0.0] * rec.SAMPLE_RATE * 2)
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def test_the_words_heard_stay_out_of_the_log():
    logged = _recognised()
    assert "quarterly" not in logged and "bank" not in logged
    assert f"{len(SAID)} characters" in logged


def test_the_switch_keeps_the_words(saved_settings):
    saved_settings[settings.VOICE_TEXT_LOG] = True
    logged = _recognised()
    assert SAID in logged and "bank details" in logged


def test_old_logs_are_cleared_once(saved_settings):
    folder = paths.logs_dir()
    for name in ("voice.log", "voice.1.log"):
        with open(os.path.join(folder, name), "w", encoding="utf-8") as handle:
            handle.write(SAID)
    voice_log.clear_old_text()
    assert not os.path.exists(os.path.join(folder, "voice.log"))
    assert not os.path.exists(os.path.join(folder, "voice.1.log"))
    assert saved_settings[settings.VOICE_LOG_CLEARED] is True

    with open(os.path.join(folder, "voice.log"), "w", encoding="utf-8") as handle:
        handle.write("written since")
    voice_log.clear_old_text()
    assert os.path.exists(os.path.join(folder, "voice.log"))
