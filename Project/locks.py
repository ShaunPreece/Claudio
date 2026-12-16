"""Cross-window locks: one window per project folder, and what a window's title
needs to be told apart from the others.

A further window on a folder, opened anyway, takes a numbered place on it, so
its title can say "second window". Every project window also takes a place
among the windows on folders with its folder's name, so a window on a
different folder of the same name can say which parent folder it is in.

All use an OS advisory lock (`file_locks`) held for the life of the process.
Unlike a PID file, the OS drops the lock when the owning window crashes, so a
lock can never go stale.
"""

import hashlib
import os

import file_locks
import paths
from paths import lock_dir


# The locked byte sits well past the PID text at the start of the file, because
# a locked byte range cannot be read on Windows and other windows read the PID.
_LOCK_OFFSET = 4096

# A cap so a fault can never spin forever hunting for a free place.
_MAX_SLOTS = 512


def _take(path, note=""):
    """Lock the file at `path` without waiting and write our PID into it,
    then `note` on the next line. Returns the open handle, which holds the
    lock, or None if another live process holds it."""
    # UTF-8, as `_read_text` reads it: the locale's code page cannot write
    # every folder name, and what it can write reads back changed.
    try:
        fh = open(path, "a+", encoding="utf-8")
    except OSError:
        return None
    try:
        file_locks.lock(fh, _LOCK_OFFSET, wait=False)
    except OSError:
        fh.close()
        return None
    # "a+" appends every write whatever the position, so the old PID is
    # truncated away first or holder_pid would read the first PID ever written.
    try:
        fh.truncate(0)
        fh.write(f"{os.getpid()}\n{note}\n" if note else f"{os.getpid()}\n")
        fh.flush()
    except OSError:
        # The text only informs other windows (`holder_pid`, `_claim_name`);
        # the lock is held whether or not it is written.
        pass
    return fh


def _read_text(path):
    """Best-effort read of a lock file's text, or "" if it cannot be read."""
    # Unbuffered and stopping short of the locked byte: a buffered read
    # fetches 8 KB, which crosses it and fails with a lock violation.
    try:
        with open(path, "rb", buffering=0) as fh:
            return fh.read(_LOCK_OFFSET - 1).decode("utf-8", "ignore")
    except OSError:
        return ""


def _normalised(folder):
    return paths.folder_key(folder)


def _hash(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


class _Held:
    """A lock file handle, released explicitly or by process exit."""

    def __init__(self, fh=None):
        self._fh = fh

    def release(self):
        if self._fh is None:
            return
        try:
            file_locks.unlock(self._fh, _LOCK_OFFSET)
        except OSError:
            pass
        finally:
            self._fh.close()
            self._fh = None


class FolderLock(_Held):
    """The first window on a folder. Held, it is what tells another window,
    or the open_project tool, that the folder is already open."""

    def __init__(self, folder):
        super().__init__()
        self._path = os.path.join(lock_dir(), _hash(_normalised(folder)) + ".lock")

    def acquire(self):
        """Take the lock. False if another live window holds this folder."""
        self._fh = _take(self._path)
        return self._fh is not None

    def holder_pid(self):
        """Best-effort read of the PID holding the folder, for the warning."""
        return _read_text(self._path).split("\n", 1)[0].strip() or None


class WindowClaim:
    """Everything one project window holds for its folder, released together.

    `number`: 1 for the first window on the folder, 2 for a second one opened
    anyway, and so on, the lowest no live window on the folder holds.
    `clash`: a window on a different folder with the same name was open when
    this one claimed its folder. Fixed at the claim, so a title never changes
    under its window when other windows come and go.

    `replacing` is the claim the window holds now, when it is moving folder.
    Its name place is let go before this claim takes one, or the window's own
    old place reads as another window's, and moving to a subfolder of the
    same name would see a clash with itself. Its folder lock is kept,
    so the window still holds its folder until the caller swaps the claims."""

    def __init__(self, folder, held, number, replacing=None):
        self.number = number
        if replacing is not None:
            replacing._name_place.release()
        self._name_place, self.clash = _claim_name(folder)
        self._held = held

    def release(self):
        self._held.release()
        self._name_place.release()


def claim_folder(folder, replacing=None):
    """The first window's claim on `folder`, or None when a live window
    already holds it, leaving `replacing` (see `WindowClaim`) untouched."""
    lock = FolderLock(folder)
    if not lock.acquire():
        return None
    return WindowClaim(folder, lock, 1, replacing)


def claim_another_window(folder, replacing=None):
    """The claim of a further window on a folder already open."""
    key = _hash(_normalised(folder))
    for number in range(2, _MAX_SLOTS + 1):
        fh = _take(os.path.join(lock_dir(), f"{key}-{number}.lock"))
        if fh is not None:
            return WindowClaim(folder, _Held(fh), number, replacing)
    return WindowClaim(folder, _Held(), _MAX_SLOTS, replacing)


def _claim_name(folder):
    """Take a place among the windows on folders named like `folder`, and say
    whether any of them is on a different folder. (held place, clash)

    Each place's file holds its window's folder after the PID. Every file is
    tried: one that cannot be taken is a live window's, and is read; the first
    free one becomes this window's place, and any other free one is let go."""
    mine = _normalised(folder)
    # Folded: names that differ only in case are said the same way.
    name = os.path.basename(mine.rstrip(os.sep)).casefold()
    prefix = f"name-{_hash(name)}-"
    directory = lock_dir()
    try:
        numbers = sorted(int(n[len(prefix):-5]) for n in os.listdir(directory)
                         if n.startswith(prefix) and n.endswith(".lock")
                         and n[len(prefix):-5].isdigit())
    except OSError:
        numbers = []
    place, clash = None, False
    for number in numbers + [max(numbers, default=0) + 1]:
        path = os.path.join(directory, f"{prefix}{number}.lock")
        fh = _take(path, mine)
        if fh is None:
            others = _read_text(path).split("\n")
            if len(others) > 1 and others[1].strip() not in ("", mine):
                clash = True
        elif place is None:
            place = _Held(fh)
        else:
            _Held(fh).release()
    return place or _Held(), clash


def claim_background():
    """The one background Claudio allowed per user. Returns the held lock, or
    None when one is already running. The file keeps the name it had when the
    Project Launcher was all the background held, so a launcher from an older
    build still running is seen."""
    fh = _take(os.path.join(lock_dir(), "launcher.lock"))
    return _Held(fh) if fh is not None else None
