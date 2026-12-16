"""macOS's speech through the screen reader (`ui.announce`): an accessibility
announcement posted on the application, which VoiceOver speaks while the app
is active.

VOICEOVER HAS NO QUEUE. Every announcement cuts off the one being spoken,
whatever its priority, and a polite live region in a web view does the same
(DevTools/live_region_probe.py), so a reply sent in pieces is heard as its
last piece only. So "queued" lines wait here, in one queue for the whole
app, each posted once the line before it has finished. VoiceOver says
nothing about which sound is whose, so a line counts as finished when
VoiceOver goes quiet, heard through a tap on its audio (`mac.voiceover_tap`).
Where the tap cannot hear, VoiceOver's output state (`mac.voiceover_audio`)
stands in; it stays on through long silences once VoiceOver has spoken, so
a line can hold the queue until `LONGEST_WAIT`. With nothing of Claudio's
being spoken, the next line goes at once, whatever else VoiceOver is
saying. "latest" lines are posted at once and cut off whatever is being
said, as they do on Windows.

Any key pressed in Claudio empties the queue, as on Windows, where a key
stops the screen reader and drops what it had queued: the rest of a reply is
left unread in the conversation. Opening one of the app's menus ends the line
being spoken and holds the rest until the menu closes. Control is
VoiceOver's own stop key, pressed by the user or by
`speech_channels.ControlTapSilencer`. `name` and `activity`
have no counterpart.
"""

import time
from collections import deque

import wx
from AppKit import (
    NSAccessibilityAnnouncementKey,
    NSAccessibilityAnnouncementRequestedNotification,
    NSAccessibilityPostNotificationWithUserInfo,
    NSAccessibilityPriorityHigh,
    NSAccessibilityPriorityKey,
    NSAccessibilityPriorityMedium,
    NSApplication,
    NSEvent,
    NSEventMaskFlagsChanged,
    NSEventMaskKeyDown,
    NSEventModifierFlagControl,
    NSEventTypeKeyDown,
    NSMenuDidBeginTrackingNotification,
    NSMenuDidEndTrackingNotification,
)
from Foundation import NSNotificationCenter

from mac import voiceover_tap
from mac.voiceover_audio import VoiceOverAudio


_PRIORITY = {"queued": NSAccessibilityPriorityMedium,
             "latest": NSAccessibilityPriorityHigh}

# How long VoiceOver must stay quiet before a line counts as finished. The
# tap holds each sound 0.15 s (`voiceover_tap._HOLD_S`), so with this the
# 0.2 s between the sentences of one line does not end it.
QUIET_FOR = 0.2
# A line whose sound has not started by then is taken as finished: VoiceOver
# dropped it, or its speech is muted.
STARTS_WITHIN = 1.5
# When VoiceOver's output cannot be read, a line is given the time it takes
# at a brisk speaking rate.
CHARS_PER_SECOND = 15
# Beyond a line's own length, how long it may hold the queue: output that
# never stops must not silence the app for good.
LONGEST_WAIT = 15.0
POLL_MS = 50


class SpeechQueue:
    """Lines posted one at a time, each once the last has finished.
    `post(text, processing)` hands a line to VoiceOver; `playing()` says
    whether VoiceOver is sounding, None when that cannot be told. `tick` is
    called every POLL_MS while it returns True."""

    def __init__(self, post, playing, clock=time.monotonic):
        self._post = post
        self._playing = playing
        self._clock = clock
        self._items = deque()
        self._sent = None
        self._last_sound = None
        self._in_menu = False

    def say(self, owner, text, processing):
        if processing == "latest":
            self._send(text, processing)
        else:
            self._items.append((owner, text, processing))

    def clear(self, owner=None):
        """Drop `owner`'s waiting lines, or every line and the wait on the
        one being spoken."""
        if owner is None:
            self._items.clear()
            self._sent = None
        else:
            self._items = deque(i for i in self._items if i[0] is not owner)

    def menu_opened(self):
        """One of the app's menus has opened. VoiceOver reads the menu over
        the line being spoken, so that line is over; the lines after it wait
        until the menu closes, or they would be read over the menu. Needed
        because the keys used in a menu never reach `_Driver._on_key`."""
        self._in_menu = True
        self._sent = None

    def menu_closed(self):
        self._in_menu = False

    def tick(self):
        if self._in_menu:
            return True
        now = self._clock()
        playing = self._playing()
        if playing:
            self._last_sound = now
        if self._sent is not None:
            if not self._finished(playing, now):
                return True
            self._sent = None
        if not self._items:
            return False
        _owner, text, processing = self._items.popleft()
        self._send(text, processing)
        return True


    def _send(self, text, processing):
        self._post(text, processing)
        self._sent = (self._clock(), text)

    def _finished(self, playing, now):
        sent_at, text = self._sent
        length = len(text) / CHARS_PER_SECOND
        if playing is None:
            return now - sent_at >= length
        if now - sent_at >= length + LONGEST_WAIT:
            return True
        if self._last_sound is None or self._last_sound <= sent_at:
            return now - sent_at >= STARTS_WITHIN
        return now - self._last_sound >= QUIET_FOR


def _post(text, processing):
    NSAccessibilityPostNotificationWithUserInfo(
        NSApplication.sharedApplication(),
        NSAccessibilityAnnouncementRequestedNotification,
        {NSAccessibilityAnnouncementKey: text,
         NSAccessibilityPriorityKey: _PRIORITY[processing]})


class _Driver:
    """The app's one queue, ticked by a wx timer only while it has work."""

    def __init__(self):
        audio = VoiceOverAudio()
        self.queue = SpeechQueue(
            _post, lambda: voiceover_tap.sounding_or(audio.playing))
        self._timer = None
        center = NSNotificationCenter.defaultCenter()
        # The handles are kept, or the observers are released with them.
        self._menu_observers = [
            center.addObserverForName_object_queue_usingBlock_(
                name, None, None, lambda _note, act=act: self._on_menu(act))
            for name, act in ((NSMenuDidBeginTrackingNotification, True),
                              (NSMenuDidEndTrackingNotification, False))]
        # Local: Claudio's own key events only, which needs no permission.
        # The handle is kept, or the monitor is released with it.
        self._monitor = NSEvent.addLocalMonitorForEventsMatchingMask_handler_(
            NSEventMaskFlagsChanged | NSEventMaskKeyDown, self._on_key)

    def say(self, owner, text, processing):
        self.queue.say(owner, text, processing)
        if self._timer is None:
            self._run()

    def _run(self):
        self._timer = None
        if self.queue.tick():
            self._timer = wx.CallLater(POLL_MS, self._run)

    def _on_menu(self, opened):
        if opened:
            self.queue.menu_opened()
        else:
            self.queue.menu_closed()
            if self._timer is None:
                self._run()

    def _on_key(self, event):
        if (event.type() == NSEventTypeKeyDown
                or event.modifierFlags() & NSEventModifierFlagControl):
            self.queue.clear()
        return event


_driver = None


def _get_driver():
    global _driver
    if _driver is None:
        _driver = _Driver()
    return _driver


class _Announcer:
    def __init__(self):
        self.closed = False

    def say(self, text, processing, activity):
        if self.closed or not text:
            return
        _get_driver().say(self, text, processing)

    def hush(self):
        if _driver is not None:
            _driver.queue.clear(self)


def sink(parent, sizer, name, on_destroy):
    """Nothing is added to `sizer`: an announcement needs no window, and an
    empty one would be a stop in VoiceOver's navigation."""
    announcer = _Announcer()

    def destroyed(event):
        if event.GetEventObject() is parent:
            if on_destroy is not None:
                on_destroy()
            announcer.closed = True
            announcer.hush()
        event.Skip()

    parent.Bind(wx.EVT_WINDOW_DESTROY, destroyed)
    return announcer
