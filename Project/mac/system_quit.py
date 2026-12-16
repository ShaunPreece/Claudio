"""macOS's system quit (`system_quit`): the quit Apple Event, which System
Settings' Quit and Reopen and a log out send.

WITH A MODAL DIALOG UP, APPKIT'S OWN HANDLING DOES NOT QUIT CLAUDIO for it:
Quit and Reopen leaves setup running behind its waiting dialog. So the
event's handler is replaced. Replacing it cannot be undone, as
AppKit's own handler cannot be read back, so once watching stops the
replacement asks AppKit to terminate, as its own would."""

import objc
from AppKit import NSApplication
from Foundation import NSAppleEventManager, NSObject

from applog import log


def _code(text):
    return int.from_bytes(text.encode("ascii"), "big")


_CORE_EVENTS = _code("aevt")
_QUIT = _code("quit")


class _QuitHandler(NSObject):

    def handleQuit_withReply_(self, _event, _reply):
        on_quit = _state["on_quit"]
        log(f"system quit: asked{', setup handles it' if on_quit else ''}",
            name="setup")
        if on_quit is not None:
            on_quit()
        else:
            NSApplication.sharedApplication().terminate_(None)

    handleQuit_withReply_ = objc.selector(
        handleQuit_withReply_, signature=b"v@:@@")


_state = {"handler": None, "on_quit": None}


def watch(on_quit):
    _state["on_quit"] = on_quit
    if _state["handler"] is None:
        _state["handler"] = _QuitHandler.alloc().init()
        NSAppleEventManager.sharedAppleEventManager() \
            .setEventHandler_andSelector_forEventClass_andEventID_(
                _state["handler"], "handleQuit:withReply:", _CORE_EVENTS,
                _QUIT)


def stop():
    _state["on_quit"] = None
