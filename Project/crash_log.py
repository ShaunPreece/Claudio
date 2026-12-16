"""Unhandled errors recorded in crash.log.

The installed build is windowed, so `sys.stderr` is None, and Python's own
report of an unhandled error goes nowhere. Three routes carry one:

- `sys.excepthook`: an error escaping `main()`, and one raised in a wx event
  handler or a `wx.CallAfter` callback, which wxPython reports through
  `PyErr_Print` and so through this hook, after which the app carries on.
- `threading.excepthook`: an error ending a worker thread.
- the `logging` module at ERROR and above: asyncio's "Task exception was never
  retrieved", and the Agent SDK's own reports (the message reader failing, an
  in-process MCP server such as Self Drive's raising).

`install` replaces all three for the whole process, so only `main.py` calls it,
when run as a program: importing `main` from a test must not send pytest's own
thread error reports here.
"""

import logging
import sys
import threading
import traceback

import applog


LOG_NAME = "crash"


def record(exc, where=""):
    """Write one exception's traceback to crash.log, headed by `where`."""
    try:
        text = "".join(traceback.format_exception(exc)).rstrip()
    except Exception:
        text = repr(exc)
    applog.log(f"{where}\n{text}" if where else text, name=LOG_NAME)


class _ErrorHandler(logging.Handler):
    def emit(self, entry):
        try:
            applog.log(self.format(entry), name=LOG_NAME)
        except Exception:
            # This is the last place an error is written, so a failure to
            # write it has nowhere left to go.
            pass


def install():
    previous_hook = sys.excepthook
    previous_thread_hook = threading.excepthook

    def on_unhandled(kind, value, tb):
        record(value.with_traceback(tb), "Unhandled error")
        # A console run still prints it as usual.
        if sys.stderr is not None:
            previous_hook(kind, value, tb)

    def on_thread_error(args):
        # The default hook ignores SystemExit too.
        if args.exc_type is SystemExit:
            return
        name = args.thread.name if args.thread is not None else "unknown"
        record(args.exc_value, f"Unhandled error in thread {name}")
        if sys.stderr is not None:
            previous_thread_hook(args)

    sys.excepthook = on_unhandled
    threading.excepthook = on_thread_error

    handler = _ErrorHandler(level=logging.ERROR)
    handler.setFormatter(logging.Formatter("%(name)s: %(message)s"))
    logging.getLogger().addHandler(handler)
