"""Windows' folders (`paths`)."""

import ctypes
import os


LOGS_PLACE = "the logs folder under Claudio in your local app data"
FOLDERID_DOCUMENTS = "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}"


def app_data_base():
    """LOCALAPPDATA: neither synced between machines nor cleaned behind the
    app's back."""
    return os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")


def logs_base(app_data):
    return os.path.join(app_data, "logs")


def folder_key(path):
    """Windows' file systems ignore case."""
    return os.path.normcase(os.path.abspath(path))


def documents_dir():
    """OneDrive and Group Policy move Documents, so ~/Documents can be the
    wrong folder or none at all: the known folder says where it really is."""
    from win.guid import guid

    folder = guid(FOLDERID_DOCUMENTS)
    path = ctypes.c_wchar_p()
    shell32 = ctypes.windll.shell32
    if shell32.SHGetKnownFolderPath(ctypes.byref(folder), 0, None,
                                    ctypes.byref(path)) == 0:
        try:
            return path.value
        finally:
            ctypes.windll.ole32.CoTaskMemFree(path)
    return os.path.join(os.path.expanduser("~"), "Documents")
