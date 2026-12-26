"""Reading a resumed conversation into the transcript. A long one can take
seconds, and silence for that long sounds like a hang: it is ticked, counted
in the elapsed field, and says what it is doing once it is clear of the focus
move that brought it here.

Live events that arrive mid-load are HELD and replayed after the history.
Rendered as they come, a reply streamed in during the load lands above the
older messages it follows.
"""

import time

import wx

import engine_events as ev
import sounds
from history import load_history
from ui import resume_trace
from ui.worker import run_off_ui


_TICK_EVERY = 2   # soft audible tick, seconds
_SAY_EVERY = 6    # and again, this often, while it runs
# How often all of these are looked at. Fine enough for _SAY_AFTER rather than
# tied to the second the elapsed field counts in, which `show_elapsed` paces
# for itself.
_POLL_MS = 500

# How long the load may be silent before it says what it is doing.
#
# NOT AT ONCE: a screen reader drops speech it has queued when focus moves,
# and the way in here ends with focus going to the message box, so a line
# spoken on the keypress is wiped a moment later: it is raised and never
# heard. This waits until that is behind it.
#
# A load that finishes inside the wait says nothing at all, which is right: a
# pause nobody notices needs no explanation.
_SAY_AFTER = 1.5

_LOADING = "Loading your previous conversation, please wait."
_STILL_LOADING = "Still loading, please wait."

# Events that add to the transcript, and so are held during a load.
_DEFERRABLE = (ev.AssistantText, ev.Thinking, ev.ToolUse, ev.ToolResult,
               ev.TurnResult, ev.Error, ev.StartFailed, ev.Stopped)


class HistoryLoad:
    def __init__(self, frame):
        self.frame = frame
        # While True the frame queues anything typed (`MainFrame._can_send_now`).
        self.loading = False
        self._deferred = []
        self._started = None
        self._last_tick = 0.0
        self._last_say = 0.0
        self._said = False
        # Said ahead of whichever line the load speaks first. See start().
        self._lead = ""
        self._ending = None
        self._after = []
        # Bumped by each start and abandon; a load's answer counts only while
        # its own number is current.
        self._generation = 0
        self._timer = wx.Timer(frame)
        frame.Bind(wx.EVT_TIMER, self._on_tick, self._timer)

    def defer(self, event):
        """Hold an engine event for after the history, if one is loading.
        Returns True if held."""
        if self.loading and isinstance(event, _DEFERRABLE):
            self._deferred.append(event)
            return True
        return False

    def when_loaded(self, callback):
        """Call `callback` once no conversation is loading: at once if none
        is, otherwise after the last chunk is on screen and everything held
        during the load has been replayed."""
        if self.loading:
            self._after.append(callback)
        else:
            callback()

    def start(self, session_id, preface="", lead="", messages=None,
              ending=None):
        """`messages`: the session's messages, when they have been read
        already. `ending`: the line that closes the history and is spoken
        when it is on screen, in place of the usual one.

        `preface` is spoken at once if there is one. The caller has already
        said that a load is under way, before the engine restart that precedes
        this, so saying it again here would talk over the reader.

        `lead` must be the FIRST thing heard, so it is not spoken at once,
        where the focus move that follows would drop it. It opens whichever
        line the load speaks first: the loading line, or the loaded line when
        the load beats it. The preface goes behind it, in the same line."""
        frame = self.frame
        cwd = frame.cwd
        now = time.monotonic()
        self._generation += 1
        generation = self._generation
        self.loading = True
        self._deferred = []
        self._started = self._last_tick = self._last_say = now
        self._said = False
        self._lead = _joined(lead, preface) if lead else ""
        self._ending = ending
        frame.set_status("Loading previous conversation")
        frame.show_elapsed(0)
        if preface and not lead:
            frame.transcript.announce(preface)
        if not self._timer.IsRunning():
            self._timer.Start(_POLL_MS)

        def work():
            lines, points = load_history(session_id, cwd, messages)
            resume_trace.mark(f"{len(lines)} messages read off disk")
            return lines, points

        run_off_ui(work, lambda read: self._show(generation, *read),
                   lambda exc: self._show(
                       generation,
                       [("Error", f"Could not load history: {exc}")], []),
                   owner=frame, name="history-load")

    def abandon(self):
        """The conversation is being replaced, so a load still under way is
        for one that has gone: its result is dropped when it arrives, with
        everything held for it. A `when_loaded` callback waits for whatever
        loads next, or runs once the replacement has settled if nothing
        does."""
        if not self.loading:
            return
        self._generation += 1
        self.loading = False
        self._started = None
        self._deferred = []
        self._lead = ""
        self.close()
        self.frame.show_elapsed(None)
        after, self._after = self._after, []
        for callback in after:
            wx.CallAfter(self.when_loaded, callback)

    def _on_tick(self, _event):
        if not self.loading or self._started is None:
            return
        now = time.monotonic()
        self.frame.show_elapsed(now - self._started)
        # Timestamp-based, so a late or coalesced tick cannot drop or double one.
        if now - self._last_tick >= _TICK_EVERY:
            self._last_tick = now
            sounds.play_heartbeat()
        if now - self._last_say >= (_SAY_EVERY if self._said else _SAY_AFTER):
            self._last_say = now
            self.frame.transcript.announce(
                _STILL_LOADING if self._said else self._take_lead(_LOADING))
            self._said = True

    def _show(self, generation, lines, points=()):
        """The history is off disk. THE LOAD IS NOT OVER: rendering it is the
        slow half, so the hold, the ticks and the elapsed field all run on
        until the last chunk is on screen."""
        if generation != self._generation:
            return
        frame = self.frame
        resume_trace.mark("drawing starts")
        for uuid, text, commands in points:
            frame.checkpoints.add(uuid, text, commands)
        messages = list(lines) + [
            ("System", self._ending
             or "End of the previous conversation. Continue below.")
        ]
        # NOTHING MOVES FOCUS FROM HERE ON. The caller put it in the message
        # box on the way in, and a second move a moment later swallows
        # everything said about the load: a screen reader drops queued speech
        # when focus changes.
        frame.transcript.append_many(
            messages,
            done_text=self._take_lead(
                self._ending
                or "Previous conversation loaded. You are at the end of it, "
                   "continue below."),
            then=lambda: self._on_shown(generation),
        )

    def _take_lead(self, line):
        """`line` with the lead in front of it, the first time only."""
        lead, self._lead = self._lead, ""
        return _joined(lead, line)

    def _on_shown(self, generation):
        """The last chunk is on screen, which is the end of the load."""
        if generation != self._generation:
            return
        frame = self.frame
        resume_trace.finished(resume_trace.DRAWN, "on screen, and the load is over")
        # Stop holding BEFORE the replay, or the replay goes back into the hold.
        self.loading = False
        self._started = None
        self.close()
        frame.show_elapsed(None)
        # Working, if a turn from the phone began during the load.
        frame.show_state()
        deferred, self._deferred = self._deferred, []
        for event in deferred:
            frame.apply_event(event)
        # Anything typed during the load goes after the restored conversation.
        frame.send_waiting()
        after, self._after = self._after, []
        for callback in after:
            callback()

    def close(self):
        if self._timer.IsRunning():
            self._timer.Stop()


def _joined(*sentences):
    return " ".join(s for s in sentences if s)
