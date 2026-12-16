"""run_off_ui and when_answered: the answer always reaches the GUI thread,
failure included."""

import concurrent.futures
import threading

import pytest
import wx

import crash_log
from ui import worker


@pytest.fixture
def recorded(monkeypatch):
    lines = []
    monkeypatch.setattr(crash_log, "record",
                        lambda exc, where="": lines.append((where, exc)))
    return lines


def _settle(app, thread):
    thread.join(5)
    app.ProcessPendingEvents()


def test_the_result_is_answered_on_the_gui_thread(app, recorded):
    got = []
    thread = worker.run_off_ui(
        lambda: 42,
        lambda value: got.append((value, threading.current_thread())))
    _settle(app, thread)
    assert got == [(42, threading.main_thread())]
    assert recorded == []


def test_a_failure_is_recorded_and_answered(app, recorded):
    failed = []

    def work():
        raise OSError("no network")

    thread = worker.run_off_ui(work, lambda value: pytest.fail("done ran"),
                               failed.append, name="update-check")
    _settle(app, thread)
    assert [str(exc) for exc in failed] == ["no network"]
    assert recorded[0][0].endswith("update-check")
    assert isinstance(recorded[0][1], OSError)


def test_a_failure_with_nobody_waiting_is_only_recorded(app, recorded):
    def work():
        raise ValueError("bad")

    thread = worker.run_off_ui(work, lambda value: pytest.fail("done ran"))
    _settle(app, thread)
    assert len(recorded) == 1


def test_no_answer_reaches_a_destroyed_owner(app, recorded):
    # A child window, because a top-level one is only deleted at idle time.
    frame = wx.Frame(None)
    owner = wx.Panel(frame)
    got = []
    thread = worker.run_off_ui(lambda: 1, got.append, got.append, owner=owner)
    owner.Destroy()
    _settle(app, thread)
    frame.Destroy()
    assert got == []


# ---- when_answered ----------------------------------------------------------

def test_a_future_answered_on_another_thread_is_delivered_on_the_gui_thread(
        app):
    future = concurrent.futures.Future()
    got = []
    worker.when_answered(
        future, lambda value: got.append((value, threading.current_thread())),
        lambda exc: pytest.fail("failed ran"))
    thread = threading.Thread(target=future.set_result, args=(7,))
    thread.start()
    _settle(app, thread)
    assert got == [(7, threading.main_thread())]


def test_a_future_already_settled_answers_only_after_the_caller_returns(app):
    future = concurrent.futures.Future()
    future.set_exception(ValueError("refused"))
    failed = []
    worker.when_answered(future, lambda value: pytest.fail("done ran"),
                         failed.append)
    assert failed == []
    app.ProcessPendingEvents()
    assert [str(exc) for exc in failed] == ["refused"]


def test_a_cancelled_future_is_answered_as_a_failure(app):
    future = concurrent.futures.Future()
    failed = []
    worker.when_answered(future, lambda value: pytest.fail("done ran"),
                         failed.append)
    future.cancel()
    app.ProcessPendingEvents()
    assert len(failed) == 1


def test_no_future_answer_reaches_a_destroyed_owner(app):
    frame = wx.Frame(None)
    owner = wx.Panel(frame)
    future = concurrent.futures.Future()
    got = []
    worker.when_answered(future, got.append, got.append, owner=owner)
    owner.Destroy()
    future.set_result(1)
    app.ProcessPendingEvents()
    frame.Destroy()
    assert got == []
