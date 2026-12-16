"""macOS's file locks (`file_locks`): flock on the whole file.

flock, not lockf: a POSIX record lock belongs to the process, so a second
open in the same process would take it again, where an flock belongs to the
open file and conflicts as msvcrt's does. The offset has nothing to choose;
the file stays readable while locked."""

import fcntl


def lock(fh, offset, wait):
    fcntl.flock(fh.fileno(), fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)


def unlock(fh, offset):
    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
