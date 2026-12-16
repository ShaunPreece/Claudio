"""Which screen readers Self Drive silences, and on which thread."""

import threading

import pytest

from win.selfdrive import speech


# Taken at import, before the top-level conftest swaps in a silencer that does
# nothing.
_real_silencer = speech.silencer


class FakeReader:
    def __init__(self, name, running=True, fails=False):
        self.name = name
        self.running = running
        self.fails = fails
        self.silenced = 0

    def available(self):
        return self.running

    def silence(self):
        if self.fails:
            raise OSError("gone")
        self.silenced += 1


@pytest.fixture
def readers(monkeypatch):
    nvda, jaws = FakeReader("NVDA"), FakeReader("JAWS")
    monkeypatch.setattr(speech, "NvdaChannel", lambda: nvda)
    monkeypatch.setattr(speech, "JawsChannel", lambda: jaws)
    monkeypatch.setattr(speech, "reader_running", lambda: True)
    return nvda, jaws


def test_both_readers_running_are_both_silenced(readers):
    nvda, jaws = readers
    _real_silencer().silence()
    assert (nvda.silenced, jaws.silenced) == (1, 1)


def test_one_reader_refusing_keeps_the_other(readers):
    nvda, jaws = readers
    nvda.fails = True
    group = _real_silencer()
    group.silence()
    group.silence()
    assert jaws.silenced == 2
    assert group.name == "JAWS"


def test_the_last_reader_refusing_raises(readers):
    nvda, jaws = readers
    nvda.fails = jaws.fails = True
    with pytest.raises(RuntimeError):
        _real_silencer().silence()


def test_the_reader_we_speak_through_is_not_silenced(readers):
    _nvda, jaws = readers
    jaws.running = False
    # Nor is Ctrl tapped at it, which would cut off our own line.
    assert _real_silencer(excluding="NVDA") is None


def test_excluding_a_reader_that_is_not_running_excludes_nothing(readers):
    # The listen lock always excludes NVDA, which a thread of its own
    # silences: with NVDA not running, JAWS and the Ctrl tap still apply.
    nvda, jaws = readers
    nvda.running = False
    assert _real_silencer(excluding="NVDA") is jaws
    jaws.running = False
    assert isinstance(_real_silencer(excluding="NVDA"), speech.CtrlTapSilencer)


def test_jaws_connects_once_per_thread(monkeypatch):
    # A COM proxy for an out-of-process server works only in the apartment
    # that made it, so a connection made on one thread must not be reused on
    # another.
    import win32com.client

    made = []
    monkeypatch.setattr(win32com.client, "Dispatch",
                        lambda progid: made.append(threading.get_ident()) or object())
    jaws = speech.JawsChannel()
    jaws._connect()
    jaws._connect()
    worker = threading.Thread(target=jaws._connect)
    worker.start()
    worker.join()
    assert len(made) == 2
    assert made[0] != made[1]


class _FakeJawsApi:
    def __init__(self, answer):
        self.answer = answer
        self.calls = []

    def RunFunction(self, name):
        self.calls.append(name)
        return self.answer


def test_jaws_silences_through_the_stopspeech_script_function():
    # The API's StopSpeech method returns without stopping anything, so the
    # script function is the one that must be called.
    jaws = speech.JawsChannel()
    jaws._local.api = _FakeJawsApi(True)
    jaws.silence()
    assert jaws._local.api.calls == ["StopSpeech"]


def test_jaws_refusing_stopspeech_raises_so_it_is_logged():
    jaws = speech.JawsChannel()
    jaws._local.api = _FakeJawsApi(False)
    with pytest.raises(RuntimeError):
        jaws.silence()
