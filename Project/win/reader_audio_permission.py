"""Windows' permission to hear the screen reader (`reader_audio_permission`):
none is needed, as NVDA and JAWS say when they have finished through their
own APIs."""

NEEDED = False


def reader_on():
    return False


def allow():
    pass


def open_settings():
    pass
