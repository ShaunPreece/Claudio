"""A project window that opens behind the one it was asked for from, because
the user went on typing there, has that window say it is ready (`main`)."""

import os
from types import SimpleNamespace

import pytest


pytest.importorskip("wx")

import main  # noqa: E402
from system_names import SWITCH_KEYS  # noqa: E402


OPENER = (4321, 7)


class Inline:
    """A thread whose work runs as it starts."""

    def __init__(self, target, args, **_kwargs):
        self.start = lambda: target(*args)


@pytest.fixture
def told(monkeypatch):
    """What the opener was asked to say, as (pid, handle, text)."""
    said = []
    monkeypatch.setattr(main.threading, "Thread", Inline)
    monkeypatch.setattr(main.peers, "say_line",
                        lambda *line: said.append(line))
    return said


def _settle(monkeypatch, front, opener=OPENER):
    monkeypatch.setattr(main.foreground, "front_window", lambda: front)
    main._settled(SimpleNamespace(cwd=os.path.join("projects", "DeadEyes")),
                  opener)


def test_behind_its_opener_it_is_said_to_be_ready(told, monkeypatch):
    _settle(monkeypatch, (7, 4321, "Claudio"))
    assert told == [(4321, 7, f"DeadEyes is open. Press {SWITCH_KEYS} to go "
                              "to it.")]


def test_in_front_it_speaks_for_itself(told, monkeypatch):
    _settle(monkeypatch, (9, os.getpid(), "DeadEyes"))
    assert told == []


def test_a_window_nothing_opened_tells_nobody(told, monkeypatch):
    _settle(monkeypatch, (7, 4321, "Notepad"), opener=None)
    assert told == []
