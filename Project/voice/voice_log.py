"""What voice.log may hold of what the user said. Lengths, timings, reasons and
parsed answers are always logged; the words themselves, dictation and spoken
approval questions and answers, only while App settings' Troubleshooting switch
VOICE_TEXT_LOG is on. voice.log is written every session, so without the switch
it would keep the user's dictation in plain text."""

import os

import paths
import settings


def words(text):
    """`text` for voice.log: quoted while the switch is on, otherwise only its
    length."""
    if settings.VOICE_TEXT_LOG.get():
        return repr(text)
    return f"{len(text)} characters"


def clear_old_text():
    """Delete voice.log and voice.1.log once, since logs written before the
    switch existed hold dictated text."""
    if settings.VOICE_LOG_CLEARED.get():
        return
    for name in ("voice.log", "voice.1.log"):
        try:
            os.remove(os.path.join(paths.logs_dir(), name))
        except FileNotFoundError:
            pass
        except OSError:
            # Held open by another Claudio process: tried again next launch.
            return
    settings.VOICE_LOG_CLEARED.save(True)
