"""Every accessibility event a dialog raises as it opens, in order.

A screen reader speaks what Windows tells it, and nothing in the wx source
says what that is for a given dialog: the events are raised by the framework
and by Windows itself. A dialog that raises two focus events on its text, for
example, has its release notes read twice, the second time from wherever the
caret has moved to.

WHAT IT RECORDS. A WinEvent hook on this process, which is the same stream
NVDA, JAWS and Narrator listen to, with the window class behind each event and
the text box's caret position where there is one. A second focus event on the
read-only edit, or a selection moving after the dialog has settled, is the
answer.

    .venv\\Scripts\\python.exe DevTools\\dialog_events_probe.py [--hidden] [--install]

--hidden runs it on a desktop of its own, so it cannot take the keyboard from
what the user is doing. Without it, the dialog opens on the user's desktop,
which is what a screen reader has to be attached to to hear the fault itself.
--install also presses Install and steps through the download to the view
left while the installer runs.
"""

import ctypes
import datetime
import os
import sys
import time
from ctypes import wintypes


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Project"))

import wx

import display_scaling
from _transcript_frame import TranscriptFrame
from selfupdate import indexfile, phrases
from selfupdate.versions import UpdateVersion
from ui.app_update_dialog import AppUpdateDialog


user32 = ctypes.windll.user32

WINEVENT_OUTOFCONTEXT = 0x0000

EVENTS = {
    0x0001: "SYSTEM_SOUND", 0x0002: "SYSTEM_ALERT",
    0x0003: "SYSTEM_FOREGROUND", 0x0010: "SYSTEM_DIALOGSTART",
    0x0011: "SYSTEM_DIALOGEND", 0x0016: "SYSTEM_CAPTURESTART",
    0x0017: "SYSTEM_CAPTUREEND", 0x0020: "SYSTEM_SWITCHSTART",
    0x8000: "OBJECT_CREATE", 0x8001: "OBJECT_DESTROY",
    0x8002: "OBJECT_SHOW", 0x8003: "OBJECT_HIDE",
    0x8004: "OBJECT_REORDER", 0x8005: "OBJECT_FOCUS",
    0x8006: "OBJECT_SELECTION", 0x8007: "OBJECT_SELECTIONADD",
    0x8008: "OBJECT_SELECTIONREMOVE", 0x8009: "OBJECT_SELECTIONWITHIN",
    0x800A: "OBJECT_STATECHANGE", 0x800B: "OBJECT_LOCATIONCHANGE",
    0x800C: "OBJECT_NAMECHANGE", 0x800D: "OBJECT_DESCRIPTIONCHANGE",
    0x800E: "OBJECT_VALUECHANGE", 0x800F: "OBJECT_PARENTCHANGE",
    0x8010: "OBJECT_HELPCHANGE", 0x8011: "OBJECT_DEFACTIONCHANGE",
    0x8012: "OBJECT_ACCELERATORCHANGE", 0x8013: "OBJECT_INVOKED",
    0x8014: "OBJECT_TEXTSELECTIONCHANGED",
    0x8015: "OBJECT_CONTENTSCROLLED",
    0x8016: "SYSTEM_ARRANGMENTPREVIEW",
    0x8017: "OBJECT_CLOAKED", 0x8018: "OBJECT_UNCLOAKED",
    0x8019: "OBJECT_LIVEREGIONCHANGED",
}

# The noise a window makes while it is being drawn, which buries the answer.
IGNORED = {0x800B, 0x8016}

_HOOK_PROC = ctypes.WINFUNCTYPE(
    None, wintypes.HANDLE, wintypes.DWORD, wintypes.HWND,
    wintypes.LONG, wintypes.LONG, wintypes.DWORD, wintypes.DWORD)

EM_GETSEL = 0x00B0


def class_of(hwnd):
    buf = ctypes.create_unicode_buffer(128)
    user32.GetClassNameW(hwnd, buf, 128)
    return buf.value


def text_of(hwnd, limit=40):
    buf = ctypes.create_unicode_buffer(limit + 1)
    user32.GetWindowTextW(hwnd, buf, limit + 1)
    return buf.value


def caret_of(hwnd):
    """Where the caret is in an edit control, as (start, end). The second
    reading starting from the middle of the notes would show here."""
    start, end = wintypes.DWORD(), wintypes.DWORD()
    user32.SendMessageW(hwnd, EM_GETSEL, ctypes.byref(start), ctypes.byref(end))
    return start.value, end.value


class Watch:
    """A WinEvent hook on this process, logging what it hears."""

    def __init__(self):
        self.seen = []
        self._started = time.monotonic()
        self._proc = _HOOK_PROC(self._event)
        self._hook = user32.SetWinEventHook(
            0x00000001, 0x80FF, None, self._proc,
            os.getpid(), 0, WINEVENT_OUTOFCONTEXT)

    def _event(self, _hook, event, hwnd, obj, child, _thread, _ms):
        if event in IGNORED or not hwnd:
            return
        cls = class_of(hwnd)
        line = (f"{time.monotonic() - self._started:6.3f}s  "
                f"{EVENTS.get(event, hex(event)):<26} {cls:<20} "
                f"obj={obj} child={child}")
        if cls == "Edit":
            line += f"  caret={caret_of(hwnd)}  name={text_of(hwnd)!r}"
        elif cls in ("Button", "Static"):
            line += f"  name={text_of(hwnd)!r}"
        self.seen.append(line)

    def stop(self):
        if self._hook:
            user32.UnhookWinEvent(self._hook)
            self._hook = None


def offer():
    return indexfile.parse(
        b'{"version": "1.31.0", '
        b'"url": "https://updates.example.com/ClaudioSetup.exe", '
        b'"sha256": "' + b"a" * 64 + b'", '
        b'"notes": "The first line of the notes.\\n\\n'
        b'A second paragraph, long enough to wrap more than once so that a '
        b'reading which starts anywhere but the beginning is obvious from '
        b'where it starts.", '
        b'"released": "2026-10-24"}')


class Probe(TranscriptFrame):
    """The dialog's real parent, with focus in the message box, as it is in
    the app."""

    def __init__(self, watch, through_to_the_end=False):
        super().__init__("Dialog events probe", theme="dark")
        self._watch = watch
        self._through_to_the_end = through_to_the_end
        self.view.append("Claude", "Focus is in the conversation, as it is "
                                   "when the update dialog opens.")
        self.view.focus_input()
        wx.CallLater(2000, self.open_dialog)

    def open_dialog(self):
        index = offer()
        dialog = AppUpdateDialog(
            self, phrases.confirm_title(index.version),
            phrases.confirm_heading(index.version),
            phrases.confirm_body(UpdateVersion.parse("1.30.2"), index,
                                 datetime.date(2026, 10, 25)),
            lambda: None)
        print("--- dialog built, about to show")
        sys.stdout.flush()
        if self._through_to_the_end:
            # Install, a stage, and then the view the user is left in front
            # of while the installer runs: what Windows does with focus when
            # the only control that can take it is taken away.
            wx.CallLater(1500, dialog._begin)
            wx.CallLater(2000, dialog.say, phrases.DOWNLOADING)
            wx.CallLater(2500, dialog.nothing_left_to_do)
            wx.CallLater(3000, dialog.say, phrases.READY_STAGE)
        # Closed from a timer, so nobody has to answer it.
        wx.CallLater(4000, dialog.EndModal, wx.ID_CANCEL)
        dialog.ShowModal()
        dialog.Destroy()
        self._watch.stop()
        print("--- events, oldest first")
        for line in self._watch.seen:
            print(line)
        sys.stdout.flush()
        self.Close()


def on_a_desktop_of_its_own(args):
    from run_silent_tests import PYTHON, run_hidden

    code, output = run_hidden([PYTHON, os.path.abspath(__file__), *args])
    sys.stdout.write(output)
    return code


def main(argv):
    if "--hidden" in argv:
        return on_a_desktop_of_its_own(
            [a for a in argv if a != "--hidden"])
    display_scaling.declare()
    app = wx.App()
    watch = Watch()
    Probe(watch, through_to_the_end="--install" in argv).Show()
    app.MainLoop()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
