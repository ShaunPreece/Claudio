"""Locations for the app's own working files (settings, folder locks, logs,
downloaded updates), kept out of the user's project folders, and the one
reader and writer of settings.json.

The platform supplies:
  - `app_data_base()`: the folder the app's own data folder goes in.
  - `logs_base(app_data)`: the logs folder, given the app's data folder.
  - `LOGS_PLACE`: where that folder is, as a sentence says it.
  - `documents_dir()`: the user's Documents folder wherever it really is.
  - `folder_key(path)`: the one spelling every path to the same folder
    shares, for comparing folders and keying their locks.
"""

import contextlib
import json
import os
import sys
import tempfile
import time

import file_locks


if sys.platform == "win32":
    from win.paths import (
        LOGS_PLACE,
        app_data_base,
        documents_dir,
        folder_key,
        logs_base,
    )
elif sys.platform == "darwin":
    from mac.paths import (
        LOGS_PLACE,
        app_data_base,
        documents_dir,
        folder_key,
        logs_base,
    )
else:
    raise ImportError(f"No folders for {sys.platform}: the Windows ones are "
                      "win/paths.py")


def _made(path):
    """`path`, created if it is not there yet."""
    os.makedirs(path, exist_ok=True)
    return path


def app_data_dir():
    return _made(os.path.join(app_data_base(), "Claudio"))


def lock_dir():
    return _made(os.path.join(app_data_dir(), "locks"))


def logs_dir():
    return _made(logs_base(app_data_dir()))


def sounds_dir():
    """Where the rendered sound cues are cached. Inside the app data folder,
    so the uninstaller's deletion of that folder takes them too."""
    return _made(os.path.join(app_data_dir(), "sounds"))


def updates_dir():
    """Where a downloaded Claudio installer is kept.

    LOCAL, NOT ROAMING AND NOT %TEMP%. Roaming would try to sync an installer
    between machines. %TEMP% can be redirected into a OneDrive-backed folder,
    where a fresh exe is uploaded, scanned and sometimes locked mid-write by
    the sync client. LocalAppData is neither synced nor cleaned behind the
    app's back, and a failed install needs the file to still be there
    afterwards."""
    return _made(os.path.join(app_data_dir(), "updates"))


def claude_config_dir():
    """Claude Code's own configuration folder: CLAUDE_CONFIG_DIR, as the CLI
    reads it, or `.claude` in the user's home."""
    return (os.environ.get("CLAUDE_CONFIG_DIR")
            or os.path.join(os.path.expanduser("~"), ".claude"))


def same_folder(a, b):
    """Whether two paths name the same folder, either relative or with a
    trailing separator, compared as `locks.FolderLock` keys its lock. False
    when either is empty."""
    return bool(a and b) and folder_key(a) == folder_key(b)


def _settings_path():
    return os.path.join(app_data_dir(), "settings.json")


def settings_stamp():
    """A value that changes each time settings.json is written, or None while
    there is no file. Lets a process tell that another one has saved."""
    try:
        st = os.stat(_settings_path())
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


def read_settings():
    """The settings dict, or None if the file could not be read or parsed.
    None is not {}: save_settings must not overwrite an unreadable file.
    Code reads a setting through its declaration in `settings`, not here.

    utf-8-sig, because Notepad and PowerShell's Out-File write a BOM that
    json.load rejects, and one hand-edit would silently reset every setting."""
    try:
        with open(_settings_path(), encoding="utf-8-sig") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def save_settings(changes):
    """Write every key in `changes`, a dict of key to value, in one replace.

    Every window and the background is a process of its own, each saving by
    read, change and write. The lock stops two of them each writing back a
    file missing the other's key; the replace stops a reader ever seeing a
    file half written, which it would take for corruption."""
    path = _settings_path()
    with _settings_lock():
        data = read_settings()
        if data is None:
            # Unreadable, often from one bad character. Keep it beside the
            # new file: it is the only copy of every other setting, so a
            # backup that cannot be made fails the save rather than lose it.
            data = {}
            if os.path.exists(path):
                _replace(path, path + ".unreadable")
        data.update(changes)
        _write_whole(path, data)


# A reader holding settings.json open blocks a replace onto it or from it
# (Python opens files without FILE_SHARE_DELETE), but only for the moment of
# one read.
_REPLACE_TRIES = 50
_REPLACE_PAUSE = 0.01


def _replace(src, dst):
    """os.replace, retried while another process is reading settings.json."""
    for attempt in range(_REPLACE_TRIES):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == _REPLACE_TRIES - 1:
                raise
            time.sleep(_REPLACE_PAUSE)


def _write_whole(path, data):
    fd, temp = tempfile.mkstemp(
        prefix="settings.", suffix=".tmp", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        _replace(temp, path)
    except BaseException:
        try:
            os.remove(temp)
        except OSError:
            pass
        raise


@contextlib.contextmanager
def _settings_lock():
    """Held across save_settings' read, change and write. Saving goes ahead
    without it rather than fail if the lock cannot be had, since a waiting
    lock may give up (`file_locks`)."""
    try:
        fh = open(os.path.join(lock_dir(), "settings.lock"), "a+")
    except OSError:
        yield
        return
    with fh:
        try:
            file_locks.lock(fh, 0, wait=True)
            locked = True
        except OSError:
            locked = False
        try:
            yield
        finally:
            if locked:
                file_locks.unlock(fh, 0)
