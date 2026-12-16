"""Windows' half of the focus log (`focus_log`): every accessibility event
Windows hands a screen reader for one window, through a WinEvent hook, and
every foreground change. A focus event carries the focused control as UI
Automation describes it."""

import ctypes
import queue
import threading
import time
from ctypes import wintypes


# Private instances: the argtypes set below would otherwise apply to every
# module's calls through the shared `ctypes.windll.user32`.
user32 = ctypes.WinDLL("user32")
kernel32 = ctypes.WinDLL("kernel32")

EVENT_SYSTEM_FOREGROUND = 0x0003
EVENT_OBJECT_FOCUS = 0x8005
EVENT_OBJECT_LOCATIONCHANGE = 0x800B
EVENT_OBJECT_LIVEREGIONCHANGED = 0x8019
_EVENT_NAMES = {
    0x0001: "sound", 0x0002: "alert", EVENT_SYSTEM_FOREGROUND: "foreground",
    0x0004: "menu_start", 0x0005: "menu_end", 0x0006: "menu_popup_start",
    0x0007: "menu_popup_end", 0x0010: "dialog_start", 0x0011: "dialog_end",
    0x0012: "scrolling_start", 0x0013: "scrolling_end",
    0x0016: "minimize_start", 0x0017: "minimize_end",
    0x8000: "create", 0x8001: "destroy", 0x8002: "show", 0x8003: "hide",
    0x8004: "reorder", EVENT_OBJECT_FOCUS: "focus", 0x8006: "selection",
    0x8007: "selection_add", 0x8008: "selection_remove",
    0x8009: "selection_within", 0x800A: "state_change",
    0x800C: "name_change", 0x800D: "description_change",
    0x800E: "value_change", 0x800F: "parent_change", 0x8010: "help_change",
    0x8011: "default_action_change", 0x8012: "accelerator_change",
    0x8013: "invoked", 0x8014: "text_selection_changed",
    0x8015: "content_scrolled", 0x8017: "cloaked", 0x8018: "uncloaked",
    EVENT_OBJECT_LIVEREGIONCHANGED: "live_region_changed",
    0x801A: "hosted_objects_invalidated", 0x801B: "drag_start",
    0x801C: "drag_cancel", 0x801D: "drag_complete", 0x8020: "text_edit",
    0x8021: "content_changed",
}
# Fired for every pixel anything moves, and never what a reader speaks from.
_IGNORED = {EVENT_OBJECT_LOCATIONCHANGE}

WINEVENT_OUTOFCONTEXT = 0x0000
GA_ROOT = 2
WM_QUIT = 0x0012
PM_NOREMOVE = 0x0000

_HOOK_PROC = ctypes.WINFUNCTYPE(
    None, wintypes.HANDLE, wintypes.DWORD, wintypes.HWND,
    wintypes.LONG, wintypes.LONG, wintypes.DWORD, wintypes.DWORD)

user32.SetWinEventHook.restype = wintypes.HANDLE
user32.SetWinEventHook.argtypes = [
    wintypes.DWORD, wintypes.DWORD, wintypes.HMODULE, _HOOK_PROC,
    wintypes.DWORD, wintypes.DWORD, wintypes.DWORD]
user32.UnhookWinEvent.argtypes = [wintypes.HANDLE]
user32.GetAncestor.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]


def _class_of(hwnd):
    buf = ctypes.create_unicode_buffer(128)
    user32.GetClassNameW(hwnd, buf, 128)
    return buf.value


def _title_of(hwnd):
    buf = ctypes.create_unicode_buffer(200)
    user32.GetWindowTextW(hwnd, buf, 200)
    return buf.value


class EventWatch:
    """WinEvent hooks for one top-level window, on threads of their own.

    TWO THREADS. The hook thread only queues: an out-of-context callback runs
    inside that thread's message loop, and a UI Automation call made from it
    pumps messages while it waits on the other process, which re-enters the
    callback. The describing thread does the UIA reads, so a focus reading
    trails its event by milliseconds; `late` in each record says by how much.
    """

    def __init__(self, root_hwnd, write):
        self._root = root_hwnd
        self._write = write
        self._queue = queue.Queue()
        self._ready = threading.Event()
        self._thread_id = None
        self._proc = _HOOK_PROC(self._on_event)
        self._hook_thread = threading.Thread(
            target=self._hook_loop, daemon=True, name="focus-log-hooks")
        self._describe_thread = threading.Thread(
            target=self._describe_loop, daemon=True, name="focus-log-describe")

    def start(self):
        self._describe_thread.start()
        self._hook_thread.start()
        self._ready.wait(2.0)

    def stop(self):
        if self._thread_id is not None:
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        self._hook_thread.join(2.0)
        self._queue.put(None)
        self._describe_thread.join(2.0)

    def _hook_loop(self):
        msg = wintypes.MSG()
        # Creates the thread's message queue, so a stop that comes before the
        # first GetMessage still finds somewhere to post WM_QUIT.
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_NOREMOVE)
        self._thread_id = kernel32.GetCurrentThreadId()
        # Every process, for the foreground changes to other apps' windows;
        # the callback keeps only this window's other events.
        hooks = [user32.SetWinEventHook(0x0001, 0x80FF, None, self._proc, 0, 0,
                                        WINEVENT_OUTOFCONTEXT)]
        self._ready.set()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            for hook in hooks:
                if hook:
                    user32.UnhookWinEvent(hook)

    def _on_event(self, _hook, event, hwnd, obj, child, _thread, _ms):
        try:
            if not hwnd or event in _IGNORED:
                return
            # Every foreground change is kept, so focus leaving for another
            # window is in the log; everything else only from this one.
            if (event != EVENT_SYSTEM_FOREGROUND
                    and user32.GetAncestor(hwnd, GA_ROOT) != self._root):
                return
            self._queue.put((time.monotonic(), event, hwnd, obj, child))
        except Exception:
            # An exception escaping a ctypes callback goes to stderr, which
            # the windowed app does not have, so a lost event is dropped here.
            pass

    def _describe_loop(self):
        from .selfdrive import uia

        while True:
            item = self._queue.get()
            if item is None:
                return
            at, event, hwnd, obj, child = item
            try:
                fields = {"event": _EVENT_NAMES.get(event, hex(event)),
                          "class": _class_of(hwnd), "obj": obj, "child": child}
                if event == EVENT_SYSTEM_FOREGROUND:
                    fields["title"] = _title_of(hwnd)
                    fields["ours"] = user32.GetAncestor(hwnd, GA_ROOT) == self._root
                elif event == EVENT_OBJECT_FOCUS:
                    focus = uia.focus_in()
                    fields["focus"] = (focus.describe(with_container=True)
                                       if focus else None)
                fields["late"] = round(time.monotonic() - at, 3)
                self._write("winevent", fields)
            except Exception as exc:
                self._write("winevent", {"error": str(exc)})
