"""The installer download, and the proof that what is on disk is the file the
signed index promised.

Every rule here is a failure that is SILENT if it is got wrong: a half-written
file offered to the user as "run this by hand", a second full download of
something already on disk, or a damaged exe run because the stream hashed
right on its way past.
"""

import errno
import hashlib
import http.client
import io
import pathlib
import socket
import ssl
import urllib.error

import pytest

from selfupdate import downloader


class Fake:
    """An index, as far as the downloader is concerned."""

    def __init__(self, body=b"installer bytes", sha256=None):
        self.body = body
        self.url = "https://updates.example.com/ClaudioSetup.exe"
        self.sha256 = sha256 or hashlib.sha256(body).hexdigest()
        self.version = "1.29.0"


def serving(body, fail=None):
    """A stub `open_url`. `fail` is raised instead, as a dead connection or a
    server error reaches us."""
    def open_url(_url):
        if fail is not None:
            raise fail
        return io.BytesIO(body)
    return open_url


def test_a_good_download_lands_on_disk_and_is_named_for_its_version(tmp_path):
    index = Fake()
    outcome, path = downloader.download(index, str(tmp_path),
                                        serving(index.body))
    assert outcome == downloader.READY
    # Named after the version, though the one in the bucket deliberately is
    # not: a user running one of these by hand needs to tell which is which.
    assert path.endswith(downloader.file_name_for("1.29.0"))
    assert "1.29.0" in path
    assert pathlib.Path(path).read_bytes() == index.body


def test_a_file_that_hashes_wrong_is_rejected_and_not_left_on_disk(tmp_path):
    index = Fake(sha256="c" * 64)
    outcome, path = downloader.download(index, str(tmp_path),
                                        serving(index.body))
    assert outcome == downloader.WRONG_CHECKSUM and path is None
    assert list(tmp_path.iterdir()) == []


def test_a_connection_that_dies_is_an_ordinary_failure_not_a_raise(tmp_path):
    index = Fake()
    outcome, path = downloader.download(
        index, str(tmp_path), serving(index.body, fail=OSError("gone")))
    assert outcome == downloader.UNREACHABLE and path is None


class Truncated(io.BytesIO):
    """What urllib hands back when the server closes part way: the length
    promised in full, then the bytes that arrived, then b"" with no error."""

    def __init__(self, body, promised):
        super().__init__(body)
        self.headers = {"Content-Length": str(promised)}


def test_a_connection_closed_part_way_is_a_failed_download_not_a_checksum(
        tmp_path):
    """The checksum sentence is the one reserved for tampering."""
    index = Fake()
    outcome, path = downloader.download(
        index, str(tmp_path),
        lambda _url: Truncated(index.body[:5], len(index.body)))
    assert outcome == downloader.CONNECTION_LOST and path is None
    assert list(tmp_path.iterdir()) == []


class Breaks(io.BytesIO):
    """A response whose first read raises `error`."""

    def __init__(self, error):
        super().__init__(b"")
        self.error = error
        self.headers = {"Content-Length": "100"}

    def read(self, *_args):
        raise self.error


@pytest.mark.parametrize("fail, outcome", [
    (urllib.error.HTTPError("u", 503, "Unavailable", {}, None),
     downloader.SERVER_ERROR),
    (urllib.error.URLError(socket.gaierror(11001, "getaddrinfo failed")),
     downloader.UNREACHABLE),
    (urllib.error.URLError(ConnectionRefusedError()), downloader.UNREACHABLE),
    (urllib.error.URLError(TimeoutError("timed out")), downloader.NO_ANSWER),
    (TimeoutError("timed out"), downloader.NO_ANSWER),
    (urllib.error.URLError(ssl.SSLCertVerificationError()),
     downloader.COULD_NOT_DOWNLOAD),
])
def test_a_failure_to_get_the_file_says_why(tmp_path, fail, outcome):
    index = Fake()
    got, path = downloader.download(index, str(tmp_path),
                                    serving(index.body, fail=fail))
    assert got == outcome and path is None


@pytest.mark.parametrize("fail, outcome", [
    (TimeoutError("timed out"), downloader.NO_ANSWER),
    (ConnectionResetError(), downloader.CONNECTION_LOST),
    (http.client.IncompleteRead(b"", 100), downloader.CONNECTION_LOST),
])
def test_a_failure_part_way_says_why(tmp_path, fail, outcome):
    index = Fake()
    got, path = downloader.download(index, str(tmp_path),
                                    lambda _url: Breaks(fail))
    assert got == outcome and path is None
    assert list(tmp_path.iterdir()) == []


def test_a_full_disk_is_named_as_one(tmp_path, monkeypatch):
    index = Fake()

    def full(*_args, **_kwargs):
        raise OSError(errno.ENOSPC, "There is not enough space on the disk")

    monkeypatch.setattr(downloader, "open", lambda *_a, **_k: full(),
                        raising=False)
    got, path = downloader.download(index, str(tmp_path), serving(index.body))
    assert got == downloader.NO_SPACE and path is None


def test_no_part_file_survives_a_failure(tmp_path):
    index = Fake()
    downloader.download(index, str(tmp_path),
                        serving(index.body, fail=OSError("gone")))
    assert [p.name for p in tmp_path.iterdir()] == []


def test_a_file_already_on_disk_and_already_right_is_not_fetched_again(
        tmp_path):
    index = Fake()
    target = tmp_path / downloader.file_name_for(index.version)
    target.write_bytes(index.body)

    def refuse(_url):
        raise AssertionError("the file was already here and already right")

    outcome, path = downloader.download(index, str(tmp_path), refuse)
    assert outcome == downloader.READY and path == str(target)


def test_a_file_on_disk_that_no_longer_matches_is_replaced(tmp_path):
    index = Fake()
    target = tmp_path / downloader.file_name_for(index.version)
    target.write_bytes(b"something else entirely")

    outcome, path = downloader.download(index, str(tmp_path),
                                        serving(index.body))
    assert outcome == downloader.READY
    assert pathlib.Path(path).read_bytes() == index.body


def test_a_half_written_part_file_is_overwritten_rather_than_trusted(tmp_path):
    index = Fake()
    part = tmp_path / (downloader.file_name_for(index.version) + ".part")
    part.write_bytes(b"half of an earlier attempt")

    outcome, path = downloader.download(index, str(tmp_path),
                                        serving(index.body))
    assert outcome == downloader.READY
    assert not part.exists()
    assert pathlib.Path(path).read_bytes() == index.body


def test_the_hash_comparison_ignores_case(tmp_path):
    body = b"installer bytes"
    index = Fake(body, sha256=hashlib.sha256(body).hexdigest().upper())
    outcome, _path = downloader.download(index, str(tmp_path), serving(body))
    assert outcome == downloader.READY


def test_the_hash_is_taken_from_the_file_on_disk(tmp_path, monkeypatch):
    """Between the wire and the disk sits antivirus, which really does
    quarantine, truncate and replace freshly downloaded executables. Hashing
    the bytes as they stream past would pass this; hashing the finished file
    catches it, which is the only version of the check that tests the thing
    that is about to run."""
    index = Fake()
    real = downloader._write_to

    def write_then_quarantine(url, path, open_url, watcher):
        real(url, path, open_url, watcher)
        with open(path, "wb") as handle:
            handle.write(b"removed by your antivirus")

    monkeypatch.setattr(downloader, "_write_to", write_then_quarantine)
    outcome, path = downloader.download(index, str(tmp_path),
                                        serving(index.body))
    assert outcome == downloader.WRONG_CHECKSUM and path is None
    assert list(tmp_path.iterdir()) == []


def test_an_unwritable_folder_is_a_failure_to_save(tmp_path, monkeypatch):
    index = Fake()
    monkeypatch.setattr(downloader.os, "makedirs",
                        lambda *a, **k: (_ for _ in ()).throw(
                            OSError("read only")))
    outcome, path = downloader.download(index, str(tmp_path),
                                        serving(index.body))
    assert outcome == downloader.CANNOT_SAVE and path is None


@pytest.mark.parametrize("version", ["1.29.0", "1.29.0-beta.2"])
def test_the_file_name_matches_the_shape_each_build_produces(version):
    # The same shape as ProjectBuilds/output, so the publishing tool and a
    # user looking at the folder see one recognisable kind of file.
    from mac import installer as mac_installer
    from win import installer as win_installer

    assert win_installer.file_name(version) == f"Claudio-Setup-{version}.exe"
    assert mac_installer.file_name(version) == f"Claudio-{version}.dmg"


# ---- what the progress view is driven from --------------------------------

class Watching(downloader.Watcher):
    """Records what a caller showing a bar would be told, and can stop the
    download at a chosen block."""

    def __init__(self, stop_after=None):
        self.ticks = []
        self.checked = 0
        self.stop_after = stop_after
        self.asked = 0

    def progress(self, received, total):
        self.ticks.append((received, total))

    def checking(self):
        self.checked += 1

    def cancelled(self):
        self.asked += 1
        return (self.stop_after is not None
                and self.asked > self.stop_after)


def test_the_bar_is_told_how_far_the_download_has_got(tmp_path):
    index = Fake()
    watcher = Watching()
    downloader.download(index, str(tmp_path), serving(index.body), watcher)
    # Opens at nothing, so a bar starts from a known place rather than from
    # whatever it was left showing.
    assert watcher.ticks[0] == (0, 0)
    assert watcher.ticks[-1][0] == len(index.body)


def test_a_server_that_declares_no_length_is_not_reported_as_empty(tmp_path):
    """A chunked or compressed response legitimately has no length, and a bar
    has to tell that from a zero-byte file: it pulses rather than sitting at
    nothing."""
    index = Fake()
    watcher = Watching()
    downloader.download(index, str(tmp_path), serving(index.body), watcher)
    assert all(total == 0 for _received, total in watcher.ticks)


def test_the_check_of_the_file_is_announced_because_the_bar_stops_for_it(
        tmp_path):
    # The one wait that shows no movement must not look like the one that
    # has hung.
    index = Fake()
    watcher = Watching()
    downloader.download(index, str(tmp_path), serving(index.body), watcher)
    assert watcher.checked == 1


def test_a_file_already_on_disk_is_still_announced_as_being_checked(tmp_path):
    index = Fake()
    (tmp_path / downloader.file_name_for(index.version)).write_bytes(
        index.body)
    watcher = Watching()
    downloader.download(index, str(tmp_path), serving(index.body), watcher)
    assert watcher.checked == 1


def test_a_cancel_stops_the_download_and_leaves_nothing_behind(tmp_path):
    index = Fake()
    outcome, path = downloader.download(index, str(tmp_path),
                                        serving(index.body),
                                        Watching(stop_after=0))
    # A cancel is not a failure: the offer still stands, and the caller must
    # not be told the network let it down.
    assert outcome == downloader.CANCELLED and path is None
    assert outcome != downloader.COULD_NOT_DOWNLOAD
    assert list(tmp_path.iterdir()) == []


def test_a_cancel_during_the_check_is_still_honoured(tmp_path):
    """The hash of a large file runs for a second or so with the bar still,
    which is exactly when the button gets pressed. Answering it by starting
    the installer anyway would be the worst possible reading of Cancel."""
    index = Fake()

    class StopsWhileChecking(Watching):
        def cancelled(self):
            return self.checked > 0

    outcome, path = downloader.download(index, str(tmp_path),
                                        serving(index.body),
                                        StopsWhileChecking())
    assert outcome == downloader.CANCELLED and path is None
