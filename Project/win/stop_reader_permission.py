"""Windows' permission to stop the screen reader (`stop_reader_permission`):
none is needed, as NVDA and JAWS are reached through their own APIs."""

NEEDED = False


def granted():
    return True


def ask():
    pass


def open_settings():
    pass
