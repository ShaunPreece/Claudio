"""Windows' file locks (`file_locks`): one locked byte, by msvcrt.locking.

A locked byte range cannot be read on Windows, so callers keep the byte past
any text other processes read. A waiting lock gives up after ten one-second
tries and raises."""

import msvcrt


def lock(fh, offset, wait):
    fh.seek(offset)
    msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK if wait else msvcrt.LK_NBLCK, 1)


def unlock(fh, offset):
    fh.seek(offset)
    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
