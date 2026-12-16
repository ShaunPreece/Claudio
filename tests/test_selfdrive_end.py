"""The end of a drive (`Run.end`): the screen reader is let finish the last
step before the user's window is put back, and a failed wait never stops the
closing line and the handback."""

from helpers import FakeNarrator, QuietChannel, bare_run
from selfdrive import system


class Gate:
    def __init__(self):
        self.released = False

    def aborted(self):
        return self.released

    def release(self):
        self.released = True


class Narrator(FakeNarrator):
    def clear_abort(self):
        pass


class Channel(QuietChannel):
    def listen(self, target):
        pass


class Reader:
    def stop(self):
        pass


class Bracket:
    def __init__(self):
        self.closed_with = None

    def __exit__(self, exc_type, exc, tb):
        self.closed_with = exc_type
        return False


def _ending(monkeypatch, wait):
    gate = Gate()
    run = bare_run(Channel(), gate=gate, narrator=Narrator(),
                   reader=Reader())
    run._bracket = bracket = Bracket()
    monkeypatch.setattr(system, "wait_until_quiet",
                        lambda listener, since=None, check=None: wait(gate))
    return run, bracket


def test_the_reader_is_waited_for_before_the_run_is_released(monkeypatch):
    seen = []

    def wait(gate):
        seen.append(gate.released)
        return 0.0

    run, bracket = _ending(monkeypatch, wait)
    run.end()
    # Released first, the wait would stop at its first poll.
    assert seen == [False]
    assert bracket.closed_with is None


def test_a_failed_wait_still_closes_the_drive(monkeypatch):
    def wait(gate):
        raise RuntimeError("the reader went away")

    run, bracket = _ending(monkeypatch, wait)
    run.end()
    assert bracket.closed_with is None
