"""Windows' permissions (`permissions`): none. The microphone has a privacy
switch, but it is on for desktop apps unless the user turned it off, and
Windows asks nothing of them."""

NEEDED = False


def steps(voice, assistant, self_drive):
    return []


def every_step():
    return []


def settings_open():
    return False


def close_settings():
    pass
