"""macOS's folders (`paths`)."""

import fcntl
import os


LOGS_PLACE = "the Claudio folder in the Logs folder of your Library"

def app_data_base():
    return os.path.expanduser("~/Library/Application Support")


def logs_base(app_data):
    """~/Library/Logs, where Console finds an app's logs."""
    return os.path.expanduser("~/Library/Logs/Claudio")


def folder_key(path):
    """The file system's own spelling of an existing folder (F_GETPATH): the
    Mac's disks ignore case by default, so two spellings of one folder must
    meet, and a case-sensitive disk keeps them apart. A folder that does not
    exist keeps the path as given."""
    path = os.path.abspath(path)
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return path
    try:
        found = fcntl.fcntl(fd, fcntl.F_GETPATH, bytes(1024))
        # The buffer comes back holding the path up to a zero byte.
        return os.fsdecode(found.split(bytes(1), 1)[0]) or path
    except OSError:
        return path
    finally:
        os.close(fd)


def documents_dir():
    """iCloud's Desktop and Documents keeps this path, so it is never moved."""
    return os.path.expanduser("~/Documents")
