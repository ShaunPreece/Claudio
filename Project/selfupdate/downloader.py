"""Fetches the installer named by a verified index and proves it is the right one
before anything can run it.

THE HASH IS TAKEN FROM THE FINISHED FILE ON DISK, not computed while
streaming. Hashing the bytes as they go past proves what arrived on the wire;
hashing the file afterwards proves what is actually sitting there, which is
what will be executed. Between the two sits antivirus, which really does
quarantine, truncate and replace freshly downloaded executables. Re-reading
the file costs well under a second and is the only version of this check that
tests the thing it is about to run.
"""

import errno
import hashlib
import os
import ssl
import urllib.error

from . import http
from .checker import log


# The installer is on disk and its SHA-256 matches the index.
READY = "ready"

# The ways a download fails to finish. Each is ordinary, and each has its own
# sentence, because what the user can do about it differs: check the internet,
# free some space, or simply try again.
#
# The server could not be reached at all: no internet, or no such host.
UNREACHABLE = "unreachable"
# The server answered with an error rather than the file.
SERVER_ERROR = "server error"
# The server went silent for TIMEOUT, before or during the transfer.
NO_ANSWER = "no answer"
# The connection closed or broke part way through the file.
CONNECTION_LOST = "connection lost"
# The drive holding the updates folder is full.
NO_SPACE = "no space"
# The updates folder or the file in it could not be written.
CANNOT_SAVE = "cannot save"
# Anything else.
COULD_NOT_DOWNLOAD = "could not download"

# It finished, and hashed to something other than what the signed index said.
# Either the file was damaged in transit or it is not the file we were
# promised. Nothing is run.
WRONG_CHECKSUM = "wrong checksum"

# The user asked for it to stop. Separate from a failure, because nothing has
# gone wrong and the offer is still good: the next check finds the same
# version and asks again.
CANCELLED = "cancelled"

# Generous on purpose: nobody is waiting on this, and a short timeout turns a
# slow connection into a user who can never update. It is a per-read timeout
# rather than a budget for the whole transfer, so a working connection is
# never cut off part way.
TIMEOUT = 60

_BLOCK = 1 << 20


class Watcher:
    """What the caller wants to know while a download runs, and the one
    question the download asks back.

    One object rather than three callbacks because the three belong together:
    anything watching the progress wants the stage change and the chance to
    stop it. The default answers nothing and refuses nothing, so a caller with
    no interface to drive passes none of this.

    `checking` marks the point where the bar stops moving: the hash of a 91 MB
    file takes long enough that a wait showing no movement has to be
    explained, or it reads as the one that has hung.
    """

    def progress(self, received, total):
        """`total` is 0 when the server did not say, which a caller showing a
        bar has to treat as "no percentage", not as "nothing yet"."""

    def checking(self):
        """The bytes are in and the file on disk is about to be hashed."""

    def cancelled(self):
        """Asked once per block and once more before the file is handed
        back, so a cancel during the hash is still honoured."""
        return False


class _Stopped(Exception):
    """Unwinds the read loop on a cancel. Private: a cancel is an outcome
    rather than a fault, and it never leaves this module."""


def file_name_for(version):
    """The installer's name on disk (`installer.file_name`)."""
    from .installer import file_name

    return file_name(version)


def download(index, folder, open_url=None, watcher=None):
    """Download the installer into `folder` and check it. Returns
    (outcome, path), where path is set only for READY.

    Raises nothing. Everything that can go wrong here is ordinary, and comes
    back as the outcome that names it, so the user hears what to do."""
    open_url = open_url or _open_url
    watcher = watcher or Watcher()
    target = os.path.join(folder, file_name_for(index.version))
    # A PART FILE, RENAMED ONLY ONCE IT HAS PASSED. A half-written download
    # left under the final name would be picked up as already downloaded, and
    # worse, offered to the user as "the installer is still on disk, run it by
    # hand" after a failure.
    part = target + ".part"

    try:
        _saving(os.makedirs, folder, exist_ok=True)

        # ALREADY HERE AND ALREADY RIGHT: say so rather than fetching it
        # again. This is the retry path after an install that failed, which is
        # exactly when the user is least willing to wait for a second download
        # of a file they already have.
        if os.path.isfile(target):
            watcher.checking()
            if _hash_matches(target, index.sha256):
                log(f"already downloaded and matching: {target}")
                return _ready_unless_stopped(target, watcher)

        _write_to(index.url, part, open_url, watcher)

        watcher.checking()
        if not _hash_matches(part, index.sha256):
            log(f"{part} did not match the checksum in the index")
            _delete(part)
            return WRONG_CHECKSUM, None

        # Replaced rather than moved onto: a leftover from an earlier attempt
        # would make the move fail, and the file we are holding is the one
        # that has just passed.
        _saving(os.replace, part, target)
        log(f"downloaded and verified: {target}")
        return _ready_unless_stopped(target, watcher)
    except _Stopped:
        log("the download was cancelled")
        _delete(part)
        return CANCELLED, None
    except _Failed as failed:
        log(f"download failed, {failed.outcome}: {failed}")
        _delete(part)
        return failed.outcome, None
    except Exception as exc:
        log(f"download failed: {type(exc).__name__}: {exc}")
        _delete(part)
        return COULD_NOT_DOWNLOAD, None


def _ready_unless_stopped(target, watcher):
    """The last chance to stop. The hash of a large file runs for a second or
    so with the bar still, which is exactly when a cancel gets pressed, and a
    cancel answered by starting the installer anyway would be the worst
    possible reading of the button."""
    if watcher.cancelled():
        log("the download was cancelled after it had been checked")
        return CANCELLED, None
    return READY, target


def _open_url(url):
    return http.opened(url, TIMEOUT)


def _length_of(response):
    """How many bytes the server says are coming, or 0 if it did not say. A
    chunked or compressed response legitimately has no length, and a caller
    showing a bar needs to tell that from a zero-byte file."""
    try:
        return max(0, int(response.headers.get("Content-Length") or 0))
    except (AttributeError, TypeError, ValueError):
        return 0


def _write_to(url, path, open_url, watcher):
    try:
        response = open_url(url)
    except Exception as exc:
        raise _Failed(_reach_failure(exc), exc) from exc
    with response, _saving(open, path, "wb") as out:
        total = _length_of(response)
        received = 0
        watcher.progress(0, total)
        while True:
            if watcher.cancelled():
                raise _Stopped()
            try:
                block = response.read(_BLOCK)
            except Exception as exc:
                raise _Failed(NO_ANSWER if isinstance(exc, TimeoutError)
                              else CONNECTION_LOST, exc) from exc
            if not block:
                break
            _saving(out.write, block)
            received += len(block)
            watcher.progress(received, total)
    # A CONNECTION THAT CLOSES EARLY DOES NOT RAISE. http.client's read(n)
    # returns b"" at the close even when Content-Length promised more, so the
    # loop ends normally on a short file. Unchecked, that file fails its hash
    # and the user hears the tampering sentence for a dropped connection.
    if total and received < total:
        raise _Failed(CONNECTION_LOST, EOFError(
            f"the connection closed after {received} of {total} bytes"))


class _Failed(Exception):
    """Unwinds the download with the outcome that says why it failed."""

    def __init__(self, outcome, cause):
        super().__init__(f"{type(cause).__name__}: {cause}")
        self.outcome = outcome


def _reach_failure(exc):
    """Why asking for the file failed. urllib wraps most failures to connect
    in a URLError whose `reason` is the real one; an HTTPError is a URLError
    too, so it is told apart first."""
    if isinstance(exc, urllib.error.HTTPError):
        return SERVER_ERROR
    reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    if isinstance(reason, TimeoutError):
        return NO_ANSWER
    # A certificate failure is an OSError too, and checking the internet
    # would not help with it.
    if isinstance(reason, OSError) and not isinstance(reason, ssl.SSLError):
        return UNREACHABLE
    return COULD_NOT_DOWNLOAD


def _saving(action, *args, **kwargs):
    """Run one step that writes to the disk, and fail it as NO_SPACE or
    CANNOT_SAVE. Windows' disk-full errors arrive with errno ENOSPC."""
    try:
        return action(*args, **kwargs)
    except OSError as exc:
        raise _Failed(NO_SPACE if exc.errno == errno.ENOSPC else CANNOT_SAVE,
                      exc) from exc


def _hash_matches(path, expected):
    """Does the file on disk hash to what the index promised? Compared
    case-insensitively against a hash the index has already lower-cased, which
    is belt and braces rather than redundancy: this is the comparison that
    decides whether an executable runs, and a case mismatch silently failing
    EVERY update is a worse failure than comparing one extra way."""
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as handle:
            for block in iter(lambda: handle.read(_BLOCK), b""):
                digest.update(block)
    except OSError:
        # Unreadable counts as not matching. A file we cannot hash is a file
        # we must not run.
        return False
    return digest.hexdigest().lower() == (expected or "").lower()


def _delete(path):
    """Best-effort. A file we cannot remove is not worth failing an update
    over, and the part file is overwritten by the next attempt anyway."""
    try:
        os.remove(path)
    except OSError:
        pass
