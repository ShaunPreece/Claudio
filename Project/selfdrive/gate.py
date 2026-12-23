"""The gate a Self Drive run waits at: where approval, pause and stop are
enforced in code.

The user answers in a dialog (`ui/drive_dialog.py`), never with keys pressed
inside the app being driven, so nothing has to be learned and nothing held
down can reach the target. The run owns the dialog; the gate only says when
one is needed (`on_ask`, `on_pause_change`) and takes the answer (`answer`).
"""

import threading

from applog import log as _log

from . import narrator
from .choices import ABORT, CONTINUE, MODES, SKIP, STEP_BY_STEP, SUPERVISED, TAKE_OVER
from .narrator import CUE_ACK, CUE_ASK, Aborted


# The longest a step is held for the user talking (`Gate.user_speaking`), in
# case the word that the talking is over never comes.
SPEECH_HOLD_MAX_S = 20.0


class Gate:
    """Blocks a driving step until the user answers, or lets it straight through.

    Held for the length of a run. Every action passes through `ask` or `hold`.
    """

    def __init__(self, narrator, mode=STEP_BY_STEP, on_abort=None):
        if mode not in MODES:
            raise ValueError(f"Unknown Self Drive mode: {mode!r}")
        self._narrator = narrator
        self._mode = mode
        # Called when the user chooses Stop. The gate can refuse the NEXT
        # action; only the owner of the turn can end the one already in flight.
        self._on_abort = on_abort
        self._answer = None
        self._answered = threading.Event()
        self._aborted = threading.Event()
        # SET means running; cleared by a pause.
        self._running = threading.Event()
        self._running.set()
        # How many times the run has been paused, for telling that a pause
        # came during something, even one already over.
        self.pauses = 0
        # Cleared while the run's opening block is being spoken. The prompt is
        # sent before the opening, so the model thinks during it, but an ACTION
        # there would land a page load between two lines and the reader would
        # talk over the rest. Reads are not held, only actions.
        self._opening = threading.Event()
        self._opening.set()
        # Cleared while the user is talking to the drive by voice, so a step
        # does not happen in the seconds between "wait" being said and it
        # being recognised. See `user_speaking`.
        self._not_speaking = threading.Event()
        self._not_speaking.set()
        # The question on screen right now, or None.
        self._asking = None
        # Called with the question when a step needs the user's answer. The
        # run opens the dialog; `answer` brings the choice back.
        self.on_ask = None
        # Called with True on pause and False on resume, so the run can show
        # the pause, rearm the presence watcher and mark the plan stale.
        self.on_pause_change = None
        # Called when the user asks to take over FROM a pause. The gate cannot
        # collect a sentence itself: that needs a window, which the run owns.
        self.on_paused_take_over = None
        # What paused the run, while it is paused: "keyboard", "mouse" or
        # "voice".
        self.paused_by = None

    def answer(self, action):
        """The user's choice in a dialog, on any thread."""
        _log(f"gate: answer {action}, "
             f"{'paused' if not self._running.is_set() else 'running'}, "
             f"{'asking' if self._asking is not None else 'not asking'}")
        if action == ABORT:
            self.abort()
            # CANCEL THE TURN, not just the next step: otherwise every tool
            # call the model had planned still runs, each answered "stopped",
            # until the model chooses to end. NOT part of `abort`, so a caller
            # that has already cancelled the turn is not called back into it.
            if self._on_abort is not None:
                try:
                    self._on_abort()
                except Exception as exc:
                    # The flag is set, so the run still stops the slow way.
                    _log(f"gate: on_abort failed: {type(exc).__name__}: {exc}")
            return
        if not self._running.is_set():
            # Continue resumes the RUN; it is not agreement to a step, which
            # is refused as planned before the pause (`Run._out_of_date`).
            if action == CONTINUE:
                self.resume()
            elif action == TAKE_OVER and self.on_paused_take_over is not None:
                try:
                    self.on_paused_take_over()
                except Exception as exc:
                    _log(f"gate: paused take over failed: "
                         f"{type(exc).__name__}: {exc}")
            return
        if (action in (CONTINUE, SKIP, TAKE_OVER) and self._asking is not None
                and not self._answered.is_set()):
            self._answer = action
            self._answered.set()

    def abort(self):
        """Stop the run and cut off whatever is being said. Stop's own work,
        minus cancelling the turn, which is the caller's to do. Public because
        the dialog is not the only way a run is stopped."""
        # Before `release`, so the woken step finds speech already purged and
        # "Stopped." is not cut off by it.
        try:
            self._narrator.abort()
        finally:
            self.release()

    def release(self):
        """Wake anything waiting because the run is being wound up.

        Unlike `abort` it purges no speech, which would swallow the handback the
        teardown is about to say. The pause and opening are released too, or a
        step held by either never wakes to find the run stopped.
        """
        self._aborted.set()
        self._running.set()
        self._opening.set()
        self._not_speaking.set()
        self._answer = ABORT
        self._answered.set()

    def aborted(self):
        return self._aborted.is_set()

    def paused(self):
        return not self._running.is_set()

    def asking(self):
        """Whether a step's question is on screen."""
        return self._asking is not None

    def start_opening(self):
        """Hold every action until `finish_opening`."""
        self._opening.clear()

    def finish_opening(self):
        """The opening block has been heard. Actions may happen."""
        self._opening.set()

    def hold(self, description=None):
        """Wait out the opening block and any pause, then raise if stopped.

        APPLIES TO EVERY ACTION, approved or free: a step that ran through a
        pause would act while the user believed the machine was theirs.
        `description` is logged when a pause holds the step.
        """
        self._opening.wait()
        if not self._not_speaking.wait(SPEECH_HOLD_MAX_S):
            _log("gate: the user's speech never ended, so the step goes on")
        if description is not None and not self._running.is_set():
            _log(f"gate: {description!r} waits out the pause")
        self._running.wait()
        if self._aborted.is_set():
            raise Aborted("Run aborted.")

    def user_speaking(self):
        """Hold actions while the user talks to the drive. Any thread."""
        self._not_speaking.clear()

    def user_spoke(self):
        """What they said has been acted on, or was nothing. Any thread."""
        self._not_speaking.set()

    def pause(self, what):
        """Hold the run because the user touched the machine or said "wait".
        `what` is "keyboard", "mouse" or "voice". True if it paused.

        Called from the presence watcher's thread. Says nothing: the dialog
        the run opens is read by the screen reader, and our own voice is cut
        off first so it does not talk over it.
        """
        if (self._aborted.is_set() or not self._running.is_set()
                or self._asking is not None):
            return False
        self.pauses += 1
        self._running.clear()
        self.paused_by = what
        _log(f"gate: paused by {what}")
        try:
            self._narrator.fall_silent()
            self._narrator.cue(CUE_ACK, aloud=True)
        except Exception as exc:
            _log(f"gate: quieting the pause failed: {type(exc).__name__}: {exc}")
        self._notify_pause(True)
        return True

    def resume(self):
        """Let a paused run carry on."""
        self.paused_by = None
        self._running.set()
        self._notify_pause(False)

    def _notify_pause(self, paused):
        if self.on_pause_change is None:
            return
        try:
            self.on_pause_change(paused)
        except Exception as exc:
            _log(f"gate: pause notification failed: {type(exc).__name__}: {exc}")

    def ask(self, description, always=False):
        """Put an action to the user if the mode asks, and return the answer.

        Returns CONTINUE, SKIP or TAKE_OVER, and raises Aborted if the run was
        stopped. A step that is not asked about is announced instead.

        `always` makes a SUPERVISED run ask anyway, for a step that cannot be
        undone. An UNATTENDED run ignores it: nobody is there to answer.
        """
        self.hold(description)
        self._answered.clear()
        self._answer = None
        # A stop landing between `hold` and the clear above set the answer
        # just wiped, and the wait below would never end.
        if self._aborted.is_set():
            raise Aborted("Run aborted.")
        asking = (self._mode == STEP_BY_STEP
                  or (always and self._mode == SUPERVISED))
        if not asking:
            self.announce_step(description)
            return CONTINUE
        if self.on_ask is None:
            # Nothing could ever answer, and the step would wait for ever.
            raise RuntimeError("Self Drive has no dialog to ask in.")
        asked = narrator.as_intent(description)
        if self._mode == SUPERVISED:
            # Why a run that has not asked for ten steps is asking now.
            asked = f"This one cannot be undone, so I am asking. {asked}"
        self._asking = asked
        try:
            # Our voice stops before the dialog opens, so the screen reader
            # reading it is heard alone. The cue says a question is coming.
            self._narrator.fall_silent()
            self._narrator.cue(CUE_ASK)
            self.on_ask(asked)
            self._answered.wait()
        finally:
            self._asking = None
        if self._answer == ABORT:
            raise Aborted("Run aborted.")
        if self._answer == SKIP:
            self._narrator.say("Skipped.")
        return self._answer

    def announce_step(self, description):
        """Say what is about to be done, without asking, and return once it has
        been heard: True, or False when a pause cut it short, once the run
        carries on.

        A PAUSED STEP'S LINE IS NOT SAID AGAIN: the step was planned before
        the pause and is refused after it (`Run._paused_during`), and the user
        would hear a step that never happens. One cut short by the user
        talking is still to be done, so it is.

        EVERY MODE HEARS THE LINE OUT, unattended too. Acting as the line starts
        saves about two seconds a step, but the target app's own speech then
        talks over the rest of the line.
        """
        text = narrator.as_intent(description)
        pauses = self.pauses
        while True:
            self._narrator.announce(text, cue=narrator.CUE_STEP,
                                    interrupt=True)
            talking = not self._not_speaking.is_set()
            if self.pauses == pauses and not talking:
                return True
            self.hold(description)
            if self.pauses != pauses:
                return False
