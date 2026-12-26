"""The voice half of the assistant's window: a spoken prompt goes in, and the
reply comes back sentence by sentence in the assistant's own voice while
Claude is still writing it.

Only a turn the user SPOKE is spoken back. Something typed into the assistant's
window, when it is shown, is answered in the conversation like any other
window.
"""

import time

import wx

import settings
import sounds
import turn_end
from applog import log
from ui.claude_updates import PAUSED_FOR_UPDATE
from voice import commands
from voice.approvals import VoiceApprovals
from voice.sentences import SentenceSplitter


class VoiceTurns:
    # The thinking tick during a spoken turn. Tighter than a window's, since
    # nothing else tells somebody in another app that Claude is still on it.
    BLIP_DELAY = 2
    BLIP_EVERY = 2

    def __init__(self, frame, speaker):
        self.frame = frame
        self.speaker = speaker
        # The turn in flight answers something spoken.
        self.active = False
        # A spoken prompt is waiting for the turn it interrupted to end. That
        # turn's last words are dropped and its ending is not announced.
        self.replacing = False
        # The user said "stop" and the turn has not ended yet. Its last words
        # and its ending are dropped: the stop cue was the answer.
        self.stopping = False
        self._listening = False
        self._splitter = SentenceSplitter()
        self.approvals = VoiceApprovals(self.say, self.silence,
                                        self._speaking_aloud,
                                        self._trust_commands)
        # When the conversation last finished a turn, by the monotonic clock,
        # or None while it has none.
        self._last_turn_at = None
        # The speaker's `cuts` as the spoken turn began. A screen reader
        # that cuts a line off ends the answer: the speaker drops what is
        # queued, and the rest of the reply, still being written, is left
        # unsaid here, or the user would hear it resume past a gap.
        self._cuts_at = self._cuts()

    def _cuts(self):
        return self.speaker.cuts if self.speaker is not None else 0

    def _cut_off(self):
        return self._cuts() != self._cuts_at

    def _answering(self):
        """A spoken prompt is on its way: its reply is spoken."""
        self.active = True
        self._cuts_at = self._cuts()

    def say(self, text):
        if self.speaker is not None:
            self.speaker.say(text)

    def silence(self):
        if self.speaker is not None:
            self.speaker.silence()

    def _speaking_aloud(self):
        return self.speaker is not None and self.speaker.speaking

    def _trust_commands(self):
        wx.CallAfter(self.frame.models.set_for_conversation, "auto")

    # ---- the microphone ----------------------------------------------------

    def listening(self):
        """The microphone has opened. Whatever was being said has already been
        silenced; what Claude writes meanwhile is dropped, or the reply would
        resume mid-thought once the recording ends."""
        self._listening = True
        self._splitter = SentenceSplitter()

    def heard(self, text, locked=False):
        """`locked`: the listen lock heard the words. It hears the whole
        room, so there only a bare "stop" or "cancel" stops, and a running
        turn is waited for rather than interrupted, so a remark to somebody
        else cannot cancel Claude's work."""
        self._listening = False
        # Ahead of the approvals: "stop" would otherwise answer a waiting
        # question with a no, and the turn would carry on to talk about it.
        if (commands.wants_lock_stop(text) if locked
                else commands.wants_stop(text)):
            self.stop()
            return
        if self.approvals.answer_heard(text):
            return
        if commands.wants_new_conversation(text):
            self.say("New conversation." if self._start_afresh()
                     else PAUSED_FOR_UPDATE)
            return
        frame = self.frame
        busy = bool(frame.engine and frame.engine.is_busy())
        if not busy and self._quiet_too_long() and self._start_afresh():
            log("new conversation after a quiet spell", name="voice")
            self._answering()
            # Held until the new session is ready, without the "not ready
            # yet" line: the wait is ours, not something to explain.
            frame.send_spoken(text, after_turn=True)
            return
        self._answering()
        if busy:
            # Sent once the turn has ended; sent into the running turn, it
            # would be cancelled along with it. Either way the rest of that
            # turn's reply goes unspoken: the user talked over it.
            self.replacing = True
            if not locked:
                frame.engine.interrupt()
        frame.send_spoken(text, after_turn=busy)

    def stop(self):
        """End the turn, a question it is waiting on, and anything spoken
        that was waiting to follow it. The voice key opening the microphone
        has already silenced the speech, so a request still being worked on
        is all that is left to stop."""
        self.approvals.stand_down()
        self.replacing = False
        self.frame.discard_queued()
        if self.frame.stop_by_voice():
            self.stopping = True
        else:
            self.active = False

    def _quiet_too_long(self):
        """No turn for longer than the setting. A request after a long gap
        rarely follows on from the last one, and carrying the old
        conversation makes every turn slower and dearer."""
        minutes = settings.ASSISTANT_FRESH_AFTER.get()
        if not minutes or self._last_turn_at is None:
            return False
        return time.monotonic() - self._last_turn_at >= minutes * 60

    def _start_afresh(self):
        """False, changing nothing, while Claude is paused for an update,
        whose end brings back the conversation it paused."""
        if self.frame.updates.paused:
            return False
        self.active = False
        self.replacing = False
        self.stopping = False
        self._last_turn_at = None
        self.frame.new_conversation()
        return True

    def nothing(self):
        self._listening = False

    # ---- the reply ---------------------------------------------------------

    def _speaking(self, idle):
        return (self.active and not idle and not self.replacing
                and not self.stopping and not self._listening
                and not self._cut_off())

    def on_delta(self, text, idle):
        if self._speaking(idle):
            for sentence in self._splitter.feed(text):
                self.say(sentence)

    def on_block_end(self, idle):
        if self._speaking(idle):
            for sentence in self._splitter.flush():
                self.say(sentence)

    def on_turn_complete(self, result, got_reply):
        """`result`: the turn's `engine_events.TurnResult`. Speak how a spoken
        turn ended, when the reply did not say it already. True if this was a
        spoken turn, so the window says nothing of its own, which nobody would
        hear."""
        # Every turn, typed ones included, counts as the conversation in use.
        self._last_turn_at = time.monotonic()
        if not self.active:
            return False
        if self.replacing or self.stopping or self._cut_off():
            return True
        reason = result.reason
        problem = turn_end.explain(reason, result.is_error, result.api_status)
        if problem:
            sounds.play_full("error")
            self.say(problem)
        elif reason in turn_end.STOPPED and not got_reply:
            self.say("Stopped.")
        elif not got_reply:
            self.say("Done.")
        return True

    def on_busy(self, busy):
        if busy:
            return
        self._splitter = SentenceSplitter()
        self.stopping = False
        if self.replacing:
            # The interrupted turn is over; the spoken prompt waiting behind
            # it opens the next one, which is spoken.
            self.replacing = False
        else:
            self.active = False
