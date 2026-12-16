"""A window's side of being talked to from somewhere else: by the listen lock,
or with the voice key from another app. The background process's listener
sends the words to the project being talked to, and tells its window how
things stand (peers `LOCK_*`, `VOICE_MOVED`).

The window answers in kind: its replies are read by the screen reader even
while another app is in front, and a permission it needs is asked aloud in a
system voice of its own, since a dialog in a window behind is neither seen
nor answered. The reader and the voice are made on first use.

`state` and `answer` are called on the peers thread, `decide` on the engine
loop, and `take` and `take_away` on the GUI thread.
"""

import threading

import wx

import peers
from voice import commands as voice_commands


class ListenLock:
    def __init__(self, frame, hwnd):
        self.frame = frame
        self._hwnd = hwnd
        # The lock is talking to this window.
        self.on = False
        # The spoken permissions (`voice.approvals.VoiceApprovals`), or None
        # until a question is first asked.
        self.approvals = None
        self._reader = None
        self._speaker = None
        # Guards making the reader and the voice, which any thread may ask for.
        self._making = threading.Lock()

    # ---- news from the listener --------------------------------------------

    def state(self, hwnd, state):
        """The listen lock's news of a window (peers `LOCK_*`). False if
        `hwnd` is not this one."""
        if not self.frame.takes_spoken_for(hwnd):
            return False
        drive = self.frame.live_drive()
        if drive is not None:
            # The drive holds its next step while the user talks, and
            # lets it go once their words are acted on (`to_drive`).
            if state == peers.LOCK_HEARING:
                drive.user_speaking()
            elif state == peers.LOCK_QUIET:
                drive.user_quiet()
        if state == peers.LOCK_HEARING:
            # Barge-in. The background silences the screen reader once; the
            # reply's later paragraphs, still to be handed to it, are dropped
            # here, and a reply that finishes while the user is still talking
            # waits, or either is read over the user.
            wx.CallAfter(self._transcript, "hush")
        elif state == peers.VOICE_MOVED:
            wx.CallAfter(self._transcript, state)
        elif state in (peers.LOCK_ON, peers.LOCK_OFF, peers.LOCK_AWAY):
            self.on = state == peers.LOCK_ON
            if state == peers.LOCK_OFF:
                # Ended while its notice was still open: Start listening
                # there would start nothing.
                self.frame.withdraw_notice()
            # Away: talking to something else, so whatever this window says
            # next would talk over it. Off: the user is back, and may be in
            # this window.
            wx.CallAfter(self._transcript, state)
        if state != peers.LOCK_HEARING:
            # After the change above, so going away drops a held reply before
            # it could be read.
            wx.CallAfter(self._transcript, "release")
        if state == peers.LOCK_ON:
            return True
        speaker, approvals = self._speaker, self.approvals
        if speaker is None or approvals is None:
            return True
        if state == peers.LOCK_HEARING:
            # The background silences the screen reader, but only this
            # process can silence its own voice.
            speaker.silence()
            speaker.hold()
            approvals.mic_opened()
        else:
            speaker.release()
            approvals.mic_closed()
        return True

    def _transcript(self, change):
        # Queued from another thread, so the window may have closed since.
        if not self.frame:
            return
        transcript = self.frame.transcript
        if change == "hush":
            transcript.hush()
            transcript.hold_replies()
        elif change == "release":
            transcript.release_replies()
        elif change == peers.LOCK_ON:
            transcript.read_away(self.speak_off_screen)
            self.frame.show_listening(True)
        elif change == peers.LOCK_AWAY:
            transcript.go_quiet()
            self.frame.show_listening(False)
        elif change == peers.VOICE_MOVED:
            transcript.end_away()
        else:
            transcript.end_quiet()
            self.frame.show_listening(False)

    # ---- words heard -------------------------------------------------------

    def take(self, text):
        """Words the lock heard for this window. The lock hears the whole
        room, so only a bare "stop" or "cancel" stops. A running turn is
        joined, as typed words would: held until it ends, a correction such
        as "stop that, do this instead" arrives after the work it was
        meant to stop."""
        frame = self.frame
        approvals = self.approvals
        if voice_commands.wants_lock_stop(text):
            if approvals is not None:
                approvals.stand_down()
            if frame.voice:
                frame.voice.stop()
            else:
                frame.discard_queued()
                frame.stop_by_voice()
            return
        if approvals is not None and approvals.answer_heard(text):
            return
        # Its reply is heard wherever the user is: the lock is for talking
        # from across the room, or from another app. Set again here because
        # typing in the window ends it while the lock stays on.
        frame.transcript.read_away(self.speak_off_screen)
        frame.send_message(text)

    def take_away(self, text):
        """Words said with the voice key in another app, this being the
        project talked to. Its reply, and anything it asks, are heard there,
        until something is typed here or the voice key moves on."""
        frame = self.frame
        frame.transcript.read_away(self.speak_off_screen)
        if self.answer(text):
            return
        which = voice_commands.read_back(text)
        if which:
            frame.read_back(which)
        elif voice_commands.wants_stop(text):
            if frame.voice:
                frame.voice.stop()
            else:
                frame.stop_by_voice()
        else:
            frame.send_message(text)

    def to_drive(self, text, how):
        """Words said while a Self Drive is on, by voice key or listen lock:
        they are the drive's, never a message to Claude (`Run.spoken_to`).
        Unless they stop the drive, a permission asked aloud meanwhile takes
        them as its answer first, and the take over box, when open, as its
        instruction. On the UI thread."""
        from selfdrive import choices
        from ui import take_over_dialog

        frame = self.frame
        drive = frame.live_drive()
        if drive is None:
            # Ended while the words were on their way: ordinary words again.
            frame.take_spoken(self._hwnd, text, how)
            return
        if how in (peers.SPOKEN_LOCK, peers.SPOKEN_AWAY):
            # The reply after the drive is heard where the user is.
            frame.transcript.read_away(self.speak_off_screen)
        command = voice_commands.drive_command(text)
        what, instruction = command or (None, "")
        approvals = self.approvals
        if what == choices.ABORT:
            if approvals is not None:
                approvals.stand_down()
        elif self.answer(text):
            drive.speech_handled()
            return
        if take_over_dialog.box_handle() is not None:
            if what == choices.ABORT:
                take_over_dialog.spoken_into("", cancel=True)
            else:
                # "Take over, use the other folder" said into the box is
                # the instruction without its lead-in.
                said = (instruction if what == choices.TAKE_OVER
                        and instruction else text)
                take_over_dialog.spoken_into(said)
                drive.speech_handled()
                return
        drive.spoken_to(command)

    def answer(self, text):
        """True if `text` answered a permission asked aloud. Any thread."""
        approvals = self.approvals
        return approvals is not None and approvals.answer_heard(text)

    def spoken_to_away(self):
        """Talked to with the voice key from another app, and still not in
        front: a permission is asked aloud rather than in a dialog behind.
        Any thread: it reads `MainFrame.in_front`, not `IsActive`, which
        answers only on the UI thread."""
        return (self.frame.transcript.reading_away
                and not self.frame.in_front)

    # ---- speaking and asking -----------------------------------------------

    def speak_off_screen(self, text):
        """A reply, said with the window not in front: through NVDA or JAWS,
        or with neither (Narrator, which has no way to be handed text, and
        VoiceOver, which reads only the app in front) in the assistant's
        voice in the background Claudio, or this window's own system voice
        when there is no background to say it."""
        self._made_reader().speak(text, fallback=self._say_elsewhere)

    def _say_elsewhere(self, text):
        background = self.frame.background
        if background is not None:
            if background.speak_aloud(text):
                return
        elif peers.speak_aloud(text):
            return
        self._say(text)

    def _say(self, text):
        speaker, _ = self._made_voice()
        speaker.say(text)

    async def decide(self, tool_name, tool_input, mcp_status):
        """A permission, asked aloud. No folder for edits to be allowed in
        without asking: the project's own permission mode has already decided
        to ask. Under the lock it is answered by just speaking; from another
        app, with the voice key or the approval keys."""
        _, approvals = self._made_voice()
        approvals.hands_free = self.on
        return await approvals.decide(tool_name, tool_input, [],
                                      mcp_status=mcp_status)

    def reset(self):
        """The engine was replaced: no question is waiting any more."""
        if self.approvals is not None:
            self.approvals.reset()

    def close(self):
        if self._reader is not None:
            self._reader.close()
        if self._speaker is not None:
            self._speaker.close()

    def _made_reader(self):
        with self._making:
            return self._reader_held()

    def _reader_held(self):
        if self._reader is None:
            from voice.screen_reader import ScreenReader

            self._reader = ScreenReader()
        return self._reader

    def _made_voice(self):
        """The system voice and the spoken permissions that use it."""
        with self._making:
            speaker, approvals = self._speaker, self.approvals
            if speaker is None or approvals is None:
                from voice import kokoro
                from voice.approvals import VoiceApprovals
                from voice.speaker import Speaker

                # The screen reader is silenced as it starts: while a question
                # waits, all the reader can be saying is the end of the reply.
                speaker = Speaker(kokoro.WINDOWS_DEFAULT, allow_natural=False,
                                  before_speaking=self._reader_held().silence)
                approvals = VoiceApprovals(
                    speaker.say, speaker.silence, lambda: speaker.speaking,
                    lambda: wx.CallAfter(self.frame.models.set_for_conversation,
                                         "auto"))
                self._speaker, self.approvals = speaker, approvals
            return speaker, approvals
