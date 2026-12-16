"""crash_log: each route an unhandled error takes reaches crash.log."""

import asyncio
import gc
import logging
import sys
import threading

import pytest
import wx

import applog
import crash_log


@pytest.fixture
def written(monkeypatch):
    """Install the hooks, collecting what they write; every hook and the
    logging handler are put back afterwards."""
    lines = []
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    monkeypatch.setattr(
        applog, "log", lambda line, name="selfdrive": lines.append((name, line)))
    root = logging.getLogger()
    before = list(root.handlers)
    crash_log.install()
    yield lines
    root.handlers[:] = before


def _crash_text(lines):
    assert lines, "nothing was written"
    assert all(name == crash_log.LOG_NAME for name, _ in lines)
    return "\n".join(line for _, line in lines)


def test_record_writes_the_traceback_under_a_heading(written):
    try:
        raise ValueError("bad value")
    except ValueError as exc:
        crash_log.record(exc, "Checking")
    text = _crash_text(written)
    assert text.startswith("Checking\n")
    assert "Traceback" in text and "ValueError: bad value" in text


# The hook also hands the error on to pytest's, as it would to a console.
@pytest.mark.filterwarnings(
    "ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_an_error_ending_a_thread_is_recorded(written):
    def work():
        raise RuntimeError("thread failed")

    thread = threading.Thread(target=work, name="account-info")
    thread.start()
    thread.join()
    text = _crash_text(written)
    assert "thread account-info" in text
    assert "RuntimeError: thread failed" in text


def test_a_thread_ending_with_system_exit_is_not_recorded(written):
    thread = threading.Thread(target=sys.exit)
    thread.start()
    thread.join()
    assert written == []


def test_an_error_in_a_wx_callback_is_recorded_and_the_loop_carries_on(
        app, written):
    """wxPython reports a callback's error through sys.excepthook and keeps
    running: the call after the failing one still happens."""
    ran = []

    def fail():
        raise KeyError("payload")

    wx.CallAfter(fail)
    wx.CallAfter(ran.append, "next")
    app.ProcessPendingEvents()
    assert ran == ["next"]
    text = _crash_text(written)
    assert "Unhandled error" in text and "KeyError: 'payload'" in text


def test_an_asyncio_task_error_nobody_read_is_recorded(written):
    async def fail():
        raise OSError("pipe closed")

    loop = asyncio.new_event_loop()
    try:
        task = loop.create_task(fail())
        loop.run_until_complete(asyncio.sleep(0))
    finally:
        loop.close()
    del task
    gc.collect()
    text = _crash_text(written)
    assert "asyncio" in text and "OSError: pipe closed" in text


def test_a_warning_is_not_recorded(written):
    logging.getLogger("claude_agent_sdk").warning("just a warning")
    assert written == []
