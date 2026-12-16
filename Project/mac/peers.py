"""macOS's channel between Claudio processes (`peers`): a Unix socket per
process, named by its pid, in a folder only this user can open.

A socket file outlives a process that crashes, so a listing is checked
against the live pids and the dead ones' files are removed as they are found.
The folder is the per-user temporary folder rather than Application Support
because a socket's path is limited to 104 bytes.
"""

import os
import select
import tempfile


FAMILY = "AF_UNIX"

# kqueue takes any number of events; the cap only keeps a runaway count
# bounded, as on Windows.
MAX_WATCHED = 256

_SUFFIX = ".sock"


def _folder():
    folder = os.path.join(tempfile.gettempdir(), "claudio-peers")
    os.makedirs(folder, mode=0o700, exist_ok=True)
    return folder


def address(pid):
    return os.path.join(_folder(), f"{pid}{_SUFFIX}")


def before_listening(own_address):
    """A file at this pid's address is a dead process's: pids are reused."""
    try:
        os.remove(own_address)
    except FileNotFoundError:
        pass


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def listening_pids():
    try:
        names = os.listdir(_folder())
    except OSError:
        return []
    pids = []
    for name in names:
        stem, suffix = os.path.splitext(name)
        if suffix != _SUFFIX or not stem.isdigit():
            continue
        pid = int(stem)
        if pid == os.getpid() or _alive(pid):
            pids.append(pid)
        else:
            try:
                os.remove(os.path.join(_folder(), name))
            except OSError:
                pass
    return pids


class ExitWaiter:
    """kqueue's process exit events, plus a pipe the wake writes to."""

    def __init__(self):
        self._queue = select.kqueue()
        self._read, self._write = os.pipe()
        os.set_blocking(self._read, False)
        os.set_blocking(self._write, False)
        self._queue.control([select.kevent(self._read, select.KQ_FILTER_READ,
                                           select.KQ_EV_ADD)], 0)

    usable = True

    def wake(self):
        try:
            os.write(self._write, b"x")
        except BlockingIOError:
            pass  # already woken and not yet read

    def wait(self, pids):
        changes = [select.kevent(pid, select.KQ_FILTER_PROC,
                                 select.KQ_EV_ADD | select.KQ_EV_ONESHOT,
                                 select.KQ_NOTE_EXIT)
                   for pid in pids]
        try:
            # A pid that has already gone fails to register: that is the
            # change being waited for, so return and let the caller re-list.
            for change in changes:
                self._queue.control([change], 0)
        except (ProcessLookupError, OSError):
            self._forget(pids)
            return True
        events = self._queue.control(None, 1)
        if any(e.ident == self._read for e in events):
            try:
                os.read(self._read, 64)
            except BlockingIOError:
                pass
        self._forget(pids)
        return True

    def _forget(self, pids):
        """Process events left registered would fire into a later wait."""
        for pid in pids:
            try:
                self._queue.control([select.kevent(
                    pid, select.KQ_FILTER_PROC, select.KQ_EV_DELETE)], 0)
            except OSError:
                pass
