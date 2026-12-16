"""Work run off the GUI thread and answered on it.

The GUI thread must never wait on a subprocess, a pipe or a download, and wx
may only be touched from the GUI thread, so slow work runs on a thread and its
result comes back through `wx.CallAfter`. `run_off_ui` is that shape written
once, with the failure path that a hand-written copy tends to leave out: a
worker that raises and never calls back leaves the window saying "please
wait" for good. `when_answered` is the same for work already running
elsewhere, such as a request to the engine, that hands back a future.
"""

import concurrent.futures
import threading

import wx

import crash_log


def _for_owner(owner, callback):
    """`callback`, made to do nothing once `owner` has been destroyed."""
    def answer(value):
        # A destroyed wx window is falsy.
        if owner is not None and not owner:
            return
        callback(value)
    return answer


def when_answered(future, done, failed, *, owner=None):
    """Call `done(result)` on the GUI thread once the concurrent.futures
    `future` has a result, or `failed(exc)` if it raised or was cancelled.

    Always through `wx.CallAfter`, even for a future already settled, so the
    caller has returned before either runs. `owner` is as for `run_off_ui`.
    """
    done = _for_owner(owner, done)
    failed = _for_owner(owner, failed)

    def settled(f):
        if f.cancelled():
            wx.CallAfter(failed, concurrent.futures.CancelledError())
            return
        exc = f.exception()
        if exc is not None:
            wx.CallAfter(failed, exc)
        else:
            wx.CallAfter(done, f.result())

    future.add_done_callback(settled)


def run_off_ui(work, done, failed=None, *, owner=None, name=None):
    """Run `work()` on a daemon thread, then `done(result)` on the GUI thread.

    If `work` raises, the error goes to crash.log and `failed(exc)` is called
    on the GUI thread instead of `done`. Leave `failed` out only where nothing
    is waiting for the answer.

    `owner` is the window the answer is for. If it has been destroyed by the
    time the answer arrives, neither callback runs.
    """

    def run():
        try:
            result = work()
        except Exception as exc:
            crash_log.record(exc, f"Background work failed: {name or 'unnamed'}")
            if failed is not None:
                wx.CallAfter(_for_owner(owner, failed), exc)
            return
        wx.CallAfter(_for_owner(owner, done), result)

    thread = threading.Thread(target=run, name=name, daemon=True)
    thread.start()
    return thread
