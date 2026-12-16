"""What the target says to a screen reader on its own: UIA notifications and
live region changes.

An action's own evidence says what the control did. This is what the user
would have HEARD, which is the half a test of an accessible app is about: a
command that works and announces nothing has failed it.

  - ITS OWN THREAD, IN THE MULTI-THREADED APARTMENT. UIA calls an event handler
    on a thread of its own, and a handler registered from a single-threaded
    apartment is called through that apartment's message queue instead, which
    no worker thread here pumps. The driving calls stay on their own threads
    and their own automation object (`uia.automation`).
  - REGISTERED ON THE DESKTOP, FILTERED BY PROCESS. A dialog the target opens
    is a separate top-level window, outside the target's own subtree. The
    process of every window inside the target counts as well, because a
    WebView2 page runs in msedgewebview2.exe rather than its host's process.
  - THE HANDLER OBJECTS ARE NEVER FREED. An event already in flight can arrive
    after removal returns, and a callback into a freed ctypes thunk takes the
    whole process down. They are a few hundred bytes per target.
"""

import ctypes
import threading
import time
from ctypes import POINTER, byref, c_int, c_long, c_ulong, c_void_p

from applog import log
from selfdrive.heard import TEXT_LIMIT, Heard
from win.guid import guid

from . import uia, windows


_ole32 = ctypes.windll.ole32

COINIT_MULTITHREADED = 0x0
S_OK = 0
E_NOINTERFACE = -0x7FFFBFFE  # 0x80004002 as a signed HRESULT

# CUIAutomation8, not the CUIAutomation `uia` uses: only it answers the newer
# interfaces, and notifications arrive through IUIAutomation5.
CLSID_CUIAUTOMATION8 = "{E22AD333-B25F-460C-83D0-0581107395C9}"
IID_IUIAUTOMATION5 = "{25F700C8-D816-4057-A9DC-3CBDEE77E256}"
IID_IUNKNOWN = "{00000000-0000-0000-C000-000000000046}"
IID_EVENT_HANDLER = "{146C3C17-F12E-4E22-8C27-F894B9B79C69}"
IID_NOTIFICATION_HANDLER = "{C7CB2637-E6C2-4D0C-85DE-4948C02175C7}"

EVENT_LIVE_REGION_CHANGED = 20024
PROPERTY_PROCESS_ID = 30002
PROPERTY_NAME = 30005
TREE_SUBTREE = 0x07  # Element, Children and Descendants

# IUIAutomation slots, from the IDL. 3 to 57 are IUIAutomation itself; 68 and
# 69 follow the ten that IUIAutomation2, 3 and 4 add.
_GET_ROOT_ELEMENT = 5
_CREATE_CACHE_REQUEST = 20
_CREATE_TRUE_CONDITION = 21
_ADD_AUTOMATION_EVENT_HANDLER = 32
_REMOVE_AUTOMATION_EVENT_HANDLER = 33
_ADD_NOTIFICATION_EVENT_HANDLER = 68
_REMOVE_NOTIFICATION_EVENT_HANDLER = 69

# How long the set of processes counted as the target is trusted before it is
# worked out again. A page can load into a new process at any time.
_PIDS_FOR = 2.0

# How long registration is given before the drive goes on without it.
_START_TIMEOUT = 5.0

_QI = ctypes.WINFUNCTYPE(c_long, c_void_p, c_void_p, POINTER(c_void_p))
_REFCOUNT = ctypes.WINFUNCTYPE(c_ulong, c_void_p)
_HANDLE_EVENT = ctypes.WINFUNCTYPE(c_long, c_void_p, c_void_p, c_int)
_HANDLE_NOTIFICATION = ctypes.WINFUNCTYPE(
    c_long, c_void_p, c_void_p, c_int, c_int, c_void_p, c_void_p)

# See the module docstring: never emptied.
_retired = []


class _ComObject(ctypes.Structure):
    _fields_ = [("vtable", c_void_p)]


def _iid_bytes(text):
    return bytes(guid(text))


class _Handler:
    """A COM object with one method beyond IUnknown, built in ctypes.

    Its lifetime is Python's, not its reference count's: AddRef and Release
    only answer, and the object is kept in `_retired` once it is finished
    with.
    """

    def __init__(self, iid, proto, method):
        self._iids = {_iid_bytes(IID_IUNKNOWN), _iid_bytes(iid)}
        self._functions = [
            _QI(self._query_interface),
            _REFCOUNT(lambda _this: 1),
            _REFCOUNT(lambda _this: 1),
            proto(method),
        ]
        self._vtable = (c_void_p * len(self._functions))(
            *[ctypes.cast(f, c_void_p) for f in self._functions])
        self._object = _ComObject(ctypes.cast(self._vtable, c_void_p))

    @property
    def pointer(self):
        return ctypes.addressof(self._object)

    def _query_interface(self, this, iid, out):
        if ctypes.string_at(iid, 16) in self._iids:
            out[0] = this
            return S_OK
        out[0] = None
        return E_NOINTERFACE


class Listener(Heard):
    """Collects what one target announces, from `start` until `stop`, for
    `take` (`selfdrive.heard`)."""

    def __init__(self, hwnd):
        super().__init__()
        self._hwnd = hwnd
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._thread = None
        self._pids = set()
        self._pids_at = 0.0
        # Built on the listening thread and used from UIA's: `uia.automation`
        # belongs to the driving threads and must not be reached from these.
        self._everything = None
        self._handlers = [
            _Handler(IID_EVENT_HANDLER, _HANDLE_EVENT, self._on_event),
            _Handler(IID_NOTIFICATION_HANDLER, _HANDLE_NOTIFICATION,
                     self._on_notification),
        ]

    def start(self):
        self._thread = threading.Thread(target=self._listen, daemon=True,
                                        name="selfdrive-announcements")
        self._thread.start()
        if not self._ready.wait(_START_TIMEOUT):
            log("announcements: registration did not finish in time")

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(_START_TIMEOUT)
            self._thread = None
        _retired.extend(self._handlers)

    # ---- the listening thread -------------------------------------------

    def _listen(self):
        _ole32.CoInitializeEx(None, COINIT_MULTITHREADED)
        automation = root = cache = None
        registered = []
        try:
            automation = self._automation()
            root = self._root(automation)
            cache = self._cache_request(automation)
            self._everything = self._true_condition(automation)
            event, notification = self._handlers
            if automation._try(
                    _ADD_AUTOMATION_EVENT_HANDLER,
                    ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, c_int, c_void_p,
                                       c_int, c_void_p, c_void_p),
                    EVENT_LIVE_REGION_CHANGED, root._ptr, TREE_SUBTREE,
                    cache._ptr, c_void_p(event.pointer)):
                registered.append("live regions")
            if automation._try(
                    _ADD_NOTIFICATION_EVENT_HANDLER,
                    ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, c_void_p, c_int,
                                       c_void_p, c_void_p),
                    root._ptr, TREE_SUBTREE, cache._ptr,
                    c_void_p(notification.pointer)):
                registered.append("notifications")
            log(f"announcements: listening for {', '.join(registered) or 'nothing'} "
                f"from window {self._hwnd}")
        except (uia.UiaError, OSError) as exc:
            log(f"announcements: could not listen: {exc}")
        finally:
            self._ready.set()
        try:
            self._stop.wait()
        finally:
            self._unregister(automation, root, cache, registered)
            _ole32.CoUninitialize()

    @staticmethod
    def _automation():
        out = c_void_p()
        result = _ole32.CoCreateInstance(
            byref(guid(CLSID_CUIAUTOMATION8)), None,
            uia.CLSCTX_INPROC_SERVER, byref(guid(IID_IUIAUTOMATION5)),
            byref(out))
        if result != S_OK or not out.value:
            raise uia.UiaError(
                f"UI Automation 5 would not start: 0x{result & 0xFFFFFFFF:08x}")
        return uia._Interface(out.value)

    @staticmethod
    def _root(automation):
        out = c_void_p()
        automation.call(_GET_ROOT_ELEMENT,
                         ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p,
                                            POINTER(c_void_p)),
                         byref(out))
        return uia._Element(out.value)

    @staticmethod
    def _true_condition(automation):
        out = c_void_p()
        automation.call(_CREATE_TRUE_CONDITION,
                         ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p,
                                            POINTER(c_void_p)),
                         byref(out))
        # Kept for good, like the handlers: an event in flight may use it.
        _retired.append(uia._Interface(out.value))
        return out.value

    @staticmethod
    def _cache_request(automation):
        """What every sender is delivered with. AN EVENT'S SENDER MAY ANSWER
        NOTHING LIVE: a window's host provider answers every Current property
        with UIA_E_ELEMENTNOTAVAILABLE from inside the handler. So what the
        filter needs is cached at registration, as UIA advises for handlers."""
        out = c_void_p()
        automation.call(_CREATE_CACHE_REQUEST,
                         ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p,
                                            POINTER(c_void_p)),
                         byref(out))
        cache = uia._Interface(out.value)
        add_property = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, c_int)
        for property_id in (PROPERTY_PROCESS_ID, PROPERTY_NAME):
            # IUIAutomationCacheRequest::AddProperty, its first method.
            cache.call(3, add_property, property_id)
        return cache

    def _unregister(self, automation, root, cache, registered):
        event, notification = self._handlers
        try:
            if "live regions" in registered:
                automation._try(
                    _REMOVE_AUTOMATION_EVENT_HANDLER,
                    ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, c_int, c_void_p,
                                       c_void_p),
                    EVENT_LIVE_REGION_CHANGED, root._ptr, c_void_p(event.pointer))
            if "notifications" in registered:
                automation._try(
                    _REMOVE_NOTIFICATION_EVENT_HANDLER,
                    ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, c_void_p,
                                       c_void_p),
                    root._ptr, c_void_p(notification.pointer))
        finally:
            for held in (cache, root, automation):
                if held is not None:
                    held.release()

    # ---- called by UIA, on its own threads -------------------------------
    #
    # EVERY PATH RETURNS S_OK AND NOTHING RAISES. An exception out of a ctypes
    # callback is printed and the return value is undefined. The sender is
    # borrowed: UIA owns the reference, so it is never released here.

    def _on_notification(self, _this, sender, _kind, _processing, text, _activity):
        try:
            if sender and text and self._from_target(uia._Element(sender)):
                self._keep(ctypes.wstring_at(text))
        except Exception as exc:
            log(f"announcements: notification not kept: {exc}")
        return S_OK

    def _on_event(self, _this, sender, _event_id):
        """A live region changed."""
        try:
            if sender:
                element = uia._Element(sender)
                if self._from_target(element):
                    self._keep(self._region_text(element))
        except Exception as exc:
            log(f"announcements: live region not kept: {exc}")
        return S_OK

    def _region_text(self, element):
        return uia.region_text(element, self._everything, TEXT_LIMIT,
                               cached=True)

    def _from_target(self, element):
        return element.cached_process_id() in self._target_pids()

    def _target_pids(self):
        now = time.monotonic()
        if now - self._pids_at < _PIDS_FOR:
            return self._pids
        self._pids, self._pids_at = windows.pids_inside(self._hwnd), now
        return self._pids
