"""startup_trace: timed from the requesting window when one asked, and the
request's time never passed on to this window's own children."""

import os

import pytest

import startup_trace


@pytest.fixture
def lines(monkeypatch):
    written = []
    monkeypatch.setattr(startup_trace, "log",
                        lambda line, name: written.append((name, line)))
    monkeypatch.setattr(startup_trace, "_started", None)
    monkeypatch.setattr(startup_trace, "_steps_over", False)
    return written


def _texts(lines):
    return [line.split(" ", 1)[1] for _name, line in lines]


def test_timed_from_the_request_and_the_request_is_consumed(lines, monkeypatch):
    monkeypatch.setenv(startup_trace.ASKED_AT_ENV, "100.0")
    monkeypatch.setattr(startup_trace.time, "time", lambda: 103.5)
    startup_trace.begin(101.25)
    texts = _texts(lines)
    assert texts[0] == "--- timed from the request"
    assert texts[1] == "  1.25s  Python running"
    assert texts[2] == "  3.50s  app loaded"
    assert startup_trace.ASKED_AT_ENV not in os.environ
    assert all(name == "launch" for name, _line in lines)
    assert all(line.startswith(f"{os.getpid()} ") for _name, line in lines)


def test_without_a_request_timed_from_python_starting(lines, monkeypatch):
    monkeypatch.delenv(startup_trace.ASKED_AT_ENV, raising=False)
    monkeypatch.setattr(startup_trace.time, "time", lambda: 52.0)
    startup_trace.begin(50.0)
    assert _texts(lines) == ["--- timed from Python starting",
                             "  2.00s  app loaded"]


def test_front_names_what_holds_it(lines, monkeypatch):
    monkeypatch.delenv(startup_trace.ASKED_AT_ENV, raising=False)
    monkeypatch.setattr(startup_trace.time, "time", lambda: 10.0)
    startup_trace.begin(10.0)
    startup_trace.front(7, (1, 7, "Mine"), "shown")
    startup_trace.front(7, (2, 9, "Other"), "a second later")
    startup_trace.front(7, None, "late")
    assert _texts(lines)[-3:] == [
        "  0.00s  shown: this window is in front",
        "  0.00s  a second later: NOT in front, 'Other' (pid 9) is",
        "  0.00s  late: nothing in front"]


def test_front_still_written_once_finished(lines, monkeypatch):
    monkeypatch.delenv(startup_trace.ASKED_AT_ENV, raising=False)
    now = [10.0]
    monkeypatch.setattr(startup_trace.time, "time", lambda: now[0])
    startup_trace.begin(10.0)
    startup_trace.finished("Claude ready")
    now[0] = 11.5
    startup_trace.front(7, (2, 9, "Other"), "a second later")
    assert _texts(lines)[-1] == (
        "  1.50s  a second later: NOT in front, 'Other' (pid 9) is")


def test_front_silent_if_nothing_began(lines):
    startup_trace.front(7, None, "shown")
    assert lines == []


def test_silent_once_finished(lines, monkeypatch):
    monkeypatch.delenv(startup_trace.ASKED_AT_ENV, raising=False)
    monkeypatch.setattr(startup_trace.time, "time", lambda: 1.0)
    startup_trace.begin(1.0)
    startup_trace.finished("Claude ready")
    count = len(lines)
    startup_trace.mark("after")
    startup_trace.finished("again")
    assert len(lines) == count
