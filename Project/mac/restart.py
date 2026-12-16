"""macOS's restart after an update (`selfupdate.restart`). The update's
helper reopens Claudio itself once the new app is in place
(`mac.installer`), with the arguments `selfupdate.installer.start` is given,
so there is nothing to register with the system."""


def register(arguments):
    return True


def unregister():
    pass


def surface(hwnd):
    """`open` brings a reopened app to the front itself."""
    return False
