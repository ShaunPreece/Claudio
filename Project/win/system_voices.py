"""Windows' voices (`system_voices`): SAPI's, through Self Drive's channel to
it. A missing SAPI is reported when something tries to speak."""

from applog import log


def names():
    from .selfdrive import speech

    try:
        return list(speech.SapiChannel().voices())
    except Exception as exc:
        log(f"settings: Windows voices could not be listed: {exc}")
        return []
