"""The saved Self Drive preferences, read in one place.

Every drive builds its run from these, so a voice chosen in App settings is
the voice of every drive. They are read when a drive starts rather than held,
so a change made between drives applies to the next one.
"""

import settings

from . import driver as drivers
from .choices import SYSTEM_DEFAULT_VOICE


def voice():
    """The chosen voice's name, or None for the system default."""
    chosen = settings.SELFDRIVE_VOICE.get()
    return None if chosen in (None, "", SYSTEM_DEFAULT_VOICE) else chosen


def options(**chosen):
    """A drive's options from the saved preferences, with what the caller
    chooses given as keywords."""
    return drivers.Options(voice_name=voice(),
                           rate=settings.SELFDRIVE_SPEED.get(),
                           **chosen)
