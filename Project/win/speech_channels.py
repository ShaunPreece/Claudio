"""Windows' speech for the voice (`voice.channels`): Self Drive's channels.
SAPI is the system voice, with NVDA and JAWS behind it; Narrator, which has
no API, is silenced by a Ctrl tap."""

from contextlib import contextmanager

from .selfdrive import speech


SILENCED_ALONE = speech.NvdaChannel
READER_TAKES_LINES = True


@contextmanager
def speech_thread():
    """SAPI and JAWS are COM, and a COM object belongs to the thread that
    made it, with COM started there."""
    import pythoncom

    pythoncom.CoInitialize()
    try:
        yield
    finally:
        pythoncom.CoUninitialize()


def system_voice(voice_name, rate):
    return speech.detect(voice_name, rate)


def reader():
    return next((r for r in (speech.NvdaChannel(), speech.JawsChannel())
                 if r.available()), None)


class _NoWatch:
    """NVDA and JAWS are given the drive's lines to speak themselves, and
    with SAPI a reader's own speech is not heard as it starts."""

    def started(self):
        return False


def reader_watch(text):
    return _NoWatch()


def silencer(excluding=None):
    # Looked up when called, not imported, so a test that replaces
    # `speech.silencer` replaces it here too.
    return speech.silencer(excluding)
