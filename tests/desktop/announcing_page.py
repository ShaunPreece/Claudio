"""A WebView2 page that announces things, listened to and read the way a run
does. Prints what was heard and read as JSON, for `test_announcements.py`.

A separate process so its wx.App is its own. ON SCREEN, NOT PARKED OFF IT:
WebView2 renders nothing at -6000, -6000 and its page never enters the UIA
tree. Shown without activating, so the foreground is left alone.
"""

import json
import os
import sys
import threading
import time


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "Project"))

import wx
import wx.html2

from win.selfdrive import announcements, uia


# How long the page is given to load, and its announcements to arrive.
# WebView2 usually starts within a second, and can take over twenty.
LOADED_WITHIN = 60.0
HEARD_WITHIN = 10.0

# A status region and an assertive region, each changing once, and an
# ariaNotify, which Edge raises as a UIA notification rather than a live
# region change. Run once the listener is listening: an announcement made
# before that is heard by nobody.
PAGE = """<!doctype html><html><body><h1>Announcing page</h1>
<p role="status" id="status">Starting</p>
<div aria-live="assertive" id="alert"></div>
</body></html>"""
ANNOUNCE = """
document.getElementById('status').textContent = 'Status says saved';
setTimeout(function () {
  document.getElementById('alert').textContent = 'Assertive region text';
}, 500);
setTimeout(function () {
  if (document.ariaNotify) document.ariaNotify('Notified text');
}, 1000);
"""


def wait_for_page(hwnd):
    """Wait until the page's words can be read. The first read is also what
    switches Chromium's accessibility on; until then it raises no events."""
    deadline = time.monotonic() + LOADED_WITHIN
    while "Starting" not in uia.read_text(hwnd).lines:
        if time.monotonic() >= deadline:
            raise TimeoutError(f"the page did not load in {LOADED_WITHIN:.0f} "
                               "seconds")
        time.sleep(0.25)


def main():
    app = wx.App()
    frame = wx.Frame(None, title="Announcing page", pos=(50, 50), size=(500, 400),
                     style=wx.DEFAULT_FRAME_STYLE | wx.FRAME_NO_TASKBAR
                     | wx.FRAME_TOOL_WINDOW)
    view = wx.html2.WebView.New(frame, backend=wx.html2.WebViewBackendEdge)
    view.SetPage(PAGE, "")
    frame.ShowWithoutActivating()
    hwnd = frame.GetHandle()
    result = {}

    def listen():
        # The frame always goes, so a failed read ends the page at once and
        # the error reaches the test instead of a timeout.
        try:
            started = time.monotonic()
            wait_for_page(hwnd)
            result["loaded_after"] = round(time.monotonic() - started, 1)
            listener = announcements.Listener(hwnd)
            listener.start()
            wx.CallAfter(view.RunScriptAsync, ANNOUNCE)
            heard = result["heard"] = []
            deadline = time.monotonic() + HEARD_WITHIN
            while "Notified text" not in heard and time.monotonic() < deadline:
                time.sleep(0.25)
                heard += listener.take()
            result["read"] = uia.read_text(hwnd).lines
            listener.stop()
        except Exception as exc:
            result["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            wx.CallAfter(frame.Destroy)

    threading.Thread(target=listen, daemon=True).start()
    app.MainLoop()
    print(json.dumps(result))


if __name__ == "__main__":
    main()
