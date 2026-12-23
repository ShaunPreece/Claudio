"""One Self Drive run: the order of events, enforced.

Every action goes through `Run.act` or `Run.do`: announce, wait on the gate,
perform, record, in that order. Nothing else may call a channel's acting
methods, because the order IS the safety property.

  - THE OPENING AND THE HANDBACK BELONG TO THE RUN, not to each action, or a
    three-keystroke drive says nineteen things.
  - THE USER'S WINDOW IS FOUND BEFORE ANYTHING IS BROUGHT FORWARD, or the focus
    restore hands them back the app that was being driven.
  - THE RUN NEVER RETRIES. A channel reports evidence; deciding what to do about
    a weak answer is Claude's, out loud, with the gate in front of it.
"""

import re
import threading
import time

import applog
import foreground

from . import channel as channels
from . import choices, system
from .gate import Gate
from .narrator import CUE_ASK, CUE_SHUTTER, CUE_TURN_DONE, Aborted, Bracket, as_intent


# What a step did, for the transcript in the window and for Claude's own record.
WAITING = "waiting"
PAUSED = "paused"
DONE = "done"
SKIPPED = "skipped"
TAKEN_OVER = "taken over"
REFUSED = "refused"
# Went wrong part way through, so whether it happened is not known. Distinct
# from REFUSED, which means nothing was sent.
FAILED = "failed"

# Outcomes after which Claude's other planned steps cannot be trusted, and why,
# as the refusal of the next one puts it.
_PLAN_BREAKERS = {
    REFUSED: "the step before this was refused",
    SKIPPED: "the user skipped the step before this",
    TAKEN_OVER: "the user took over",
    FAILED: "the step before this went wrong part way through",
}


def front_handle():
    """The handle of the window in front, to give back when a drive ends, or
    0 when nothing is."""
    front = foreground.front_window()
    return front[0] if front else 0


# A sentence on how to finish a turn, which Claude sometimes adds to the
# field's name although the line already ends with one.
_FINISH = re.compile(r"[.,;]\s*(?:then\s+|and\s+)?(?:press\s+)?tab\b[^.]*"
                     r"\.?\s*$", re.IGNORECASE)


def _without_finish(field):
    """The field's name as said after "Your turn", without a closing
    sentence on how to finish."""
    return _FINISH.sub("", field.strip()).strip().rstrip(".")


class Step:
    """One line of the run's history."""

    def __init__(self, description, outcome, detail=""):
        self.description = description
        self.outcome = outcome
        self.detail = detail


class Run:
    """Holds everything a single task needs, for as long as it is being driven.

    `on_step` is called for every step, on whatever thread the step happened on,
    so a wx caller marshals inside it. `on_take_over(prompt)` returns the
    correction the user typed, or None; it blocks the run while they type.

    `window` is where the user answers: an object with `ask(text, choose)`
    for a step waiting for approval, `pause(text, choose)` for a pause,
    `answer(action)` to press a button of the dialog open now, returning
    whether one was open, and `close()`, callable from any thread.
    `choose(action)` is called once, on the UI thread, with a `choices`
    answer. A drive cannot begin without
    one: a pause with nothing on screen could never be resumed.

    `on_abort` is called the instant the user chooses Stop, so the caller can
    cancel the turn: STOPPING THE GATE IS NOT STOPPING THE RUN.

    `wait_for_reader` holds each action until the user's screen reader has
    finished speaking, for a silent drive, where its speech is all there is.

    `keys_pause` False lets the user's own keys into the target without
    pausing the run; clicks still pause it.

    `handback_channel` puts the user's window back at the end, when that
    should act although the drive's own channel does not: see
    `_restore_user`. Defaults to the drive's channel.
    """

    def __init__(self, narrator, channel, task, mode=choices.STEP_BY_STEP,
                 on_step=None, on_take_over=None, on_abort=None, window=None,
                 wait_for_reader=False, keys_pause=True,
                 handback_channel=None):
        self._narrator = narrator
        self._channel = channel
        self._handback = handback_channel or channel
        self.task = task
        self.mode = mode
        self._on_step = on_step
        self._on_take_over = on_take_over
        self._on_abort = on_abort
        self._window = window
        self._wait_for_reader = wait_for_reader
        self._keys_pause = keys_pause
        # Started by `begin` and stopped by `end`, like the watcher. See
        # `_let_reader_finish`.
        self._reader = None
        # When the last action finished, by the monotonic clock.
        self._acted_at = None
        # An app or a page has just opened, and nothing has acted since
        # (`opened`).
        self._just_opened = False
        self.steps = []
        self.target = None
        # Whether the user has been told pictures are being used. Once per run.
        self._said_seeing = False
        # Whether the last look found nothing readable (`looked`).
        self._reading_empty = False
        self._user_window = None
        # Set by `leave_user_here`: the drive ends with the user in the
        # target, where it left them to act, rather than back where they were.
        self._leave_here = False
        self._bracket = None
        # Built by `begin` and dropped by `end`, so the watcher is running
        # only while the drive is on.
        self._gate = None
        self._watcher = None
        # Whether the user's own input went into the target since Claude last
        # looked. Reported once, on the next step.
        self._interfered = False
        # Why Claude's plan is out of date, or None. Set when a step is
        # refused, skipped or taken over, or the user's input goes into the
        # target; cleared by `looked`. See `_out_of_date`.
        self._stale = None
        # What the step being asked about depends on (`applies.Needs`), read
        # as its question opens. None for a step that depends on nothing
        # beyond what its own channel call checks.
        self._needs = None
        # A correction typed during a take-over FROM A PAUSE, held because
        # Claude may be mid-round-trip with no tool call for it to answer.
        self._pending_message = None
        # An instruction said by voice ("take over, use the other folder"),
        # which stands in for the take over box once. See `spoken_to`.
        self._spoken_instruction = None
        # Set when the user takes over by voice while the run is going: the
        # pause it makes goes straight to taking over, with no pause dialog.
        self._take_over_on_pause = False
        # The field of the user's turn while one is under way, for the pause
        # dialog (`your_turn`).
        self._turn_field = None
        # Lets go of the speech hold if no words follow the user's speech
        # (`user_quiet`).
        self._speech_timer = None
        self._lock = threading.Lock()

    # ---- lifecycle -------------------------------------------------------

    def begin(self, on_claimed=None, user_window=None):
        """Start watching for the user and open the drive's bracket.

        Raises RuntimeError, before anything has been announced, when there is
        no window to answer in or the presence watcher cannot start. THE
        WATCHER IS REQUIRED: the user's own keyboard and mouse are the only
        way to interrupt a drive short of Claudio's Stop, so a drive that
        cannot see them must not run.

        `on_claimed` runs the moment the watcher is running and before a word
        is spoken, so the model can look around during the opening.

        `user_window` is the window to give back at the end, when the caller
        knows it better than the window in front now: see `Driver.turn_began`.

        THE GATE HOLDS ACTIONS FOR THE WHOLE BLOCK, so the model thinks during
        it but cannot act; a page opened between two lines would be read over
        the rest. Reads are not held.

        ONE BRACKET AT A TIME. A second would overwrite the first's watcher,
        leaving it running with nothing to stop it.
        """
        if self._gate is not None:
            raise RuntimeError("This run's bracket is already open.")
        if self._window is None:
            raise RuntimeError("Self Drive has no window to ask you in.")
        gate = Gate(self._narrator, mode=self.mode, on_abort=self._on_abort)
        watcher = system.PresenceWatcher(gate.pause,
                                         watch_keys=self._keys_pause)
        try:
            watcher.start()
        except RuntimeError as exc:
            applog.log(f"presence watcher failed: {exc}")
            raise RuntimeError(f"{exc} Self Drive needs that to notice you "
                               f"coming back, so it has not started.") from exc
        self._watcher = watcher
        # Found before anything is brought forward.
        self._user_window = user_window or front_handle()
        if self.target is not None:
            self._channel.listen(self.target)
            self._watch_target(self.target)
        self._gate = gate
        self._channel.interrupted = self._interrupted
        # Closed before the prompt is sent.
        gate.start_opening()
        gate.on_ask = self._ask_in_window
        gate.on_pause_change = self._on_pause_change
        gate.on_paused_take_over = self._paused_take_over
        if self._wait_for_reader:
            self._reader = system.ReaderListener()
            self._reader.start()
        # Held from here until the opening lines are done, so the first action
        # announcement queues behind them instead of purging them.
        self._narrator.protect(True)
        if on_claimed is not None:
            on_claimed()
        try:
            self._speak_opening()
        finally:
            # A narration failure mid-block must not leave every action waiting.
            self._narrator.protect(False)
            self._gate.finish_opening()

    def _speak_opening(self):
        """Say the whole opening block. No action can happen until this returns.

        THE OPENING IS THE TASK AND THE MODE, AND NOTHING ELSE: how to answer
        is on screen in the dialog whenever an answer is owed."""
        self._bracket = Bracket(self._narrator, self._opening_line(),
                                restore=self._restore_user)
        self._bracket.__enter__()

    def end(self, exc_type=None, exc=None, tb=None):
        """Close the bracket, speak the handback, restore focus, stop watching."""
        aborted = self.aborted()
        if not aborted:
            # Putting the user's window back would cut off the description
            # of the last step. BEFORE THE RELEASE, which marks the run
            # aborted and so stops the wait at its first poll. A Stop during
            # the wait ends it the same way, and is a stop.
            try:
                self._let_reader_finish()
            except Exception as error:
                applog.log(f"end: reader wait failed: "
                           f"{type(error).__name__}: {error}")
            aborted = self.aborted()
        # A step may be waiting in the gate for an answer that is never coming,
        # holding the run lock.
        if self._gate is not None:
            self._gate.release()
        # CLEARED HERE OR THE RUN ENDS IN SILENCE: while the abort flag is set
        # every utterance raises, "Stopped" and the handback included.
        self._narrator.clear_abort()
        if aborted and exc_type is None:
            # The tools answer an abort rather than raising it, so without this
            # the bracket would close saying "Finished driving".
            exc_type, exc = Aborted, Aborted("The user stopped the run.")
        if self._reader is not None:
            self._reader.stop()
            self._reader = None
        try:
            if self._bracket is not None:
                self._bracket.__exit__(exc_type, exc, tb)
        finally:
            self._bracket = None
            if self._window is not None:
                self._window.close()
            if self._watcher is not None:
                self._watcher.stop()
                self._watcher = None
            # After the drive the target is the user's, and what it says then
            # was not caused by the drive.
            self._channel.listen(None)
            self._gate = None
            self._channel.interrupted = channels.Channel.interrupted

    def _paused_take_over(self):
        """Collect an instruction from a paused user, then let the run carry on.
        On a thread of its own, which is held while they type."""
        threading.Thread(target=self._collect_paused_instruction,
                         name="selfdrive-paused-takeover", daemon=True).start()

    def _collect_paused_instruction(self):
        gate = self._gate
        if self._on_take_over is None or gate is None:
            return
        correction = self._ask_user(
            "Enter what you'd like me to do next.")
        if self._gate is not gate:
            # The drive ended while the dialog was open, so there is nothing
            # to resume and nobody to pass the instruction to.
            applog.log("take over: the drive ended while the user was typing")
            return
        if correction:
            self._pending_message = correction
            self._mark_stale("the user took over")
            self._notify(Step("You took over", TAKEN_OVER, correction))
        # OK on the take-over box is the resume.
        gate.resume()

    def _ask_user(self, prompt):
        """Hand over, collect a correction through `on_take_over`, and put the
        target back in front so the next action does not land on our dialog.

        `prompt` is shown as the label of the box the user fills in, so it
        carries the context as well as the question: nothing else in the
        dialog can be reached with Tab. It opens with "Enter", not "Type",
        so it holds for an answer given by voice, and the user knows they are
        in a box to fill in before the step's description is read.

        An instruction already said by voice is the correction, and no box
        opens."""
        spoken, self._spoken_instruction = self._spoken_instruction, None
        if not spoken:
            self._safe_say("Over to you.", aloud=True)
        gate = self._gate
        correction = spoken
        if spoken or self._on_take_over is not None:
            # DISARMED WHILE THEY TYPE: every character is real input, and
            # the watcher would pause the run over the correction. A spoken
            # correction takes this path too, for the rearm in `finally`:
            # Take over leaves the watcher disarmed from its question.
            watcher = self._watcher
            if watcher is not None:
                watcher.disarm()
            try:
                if not spoken:
                    correction = self._on_take_over(prompt)
            finally:
                if watcher is not None:
                    watcher.rearm()
        # Not after the drive has ended: the window in front is the user's.
        if self.target is not None and self._gate is gate and not self.aborted():
            try:
                self._channel.focus(self.target)
            except Exception as exc:
                applog.log(f"take over: could not refocus target: {exc}")
        return correction

    def _pause_text(self):
        """What the pause dialog says, one short line per fact.

        THE STEP HELD BY THE PAUSE IS NEVER OFFERED AS WHAT COMES NEXT. A
        pause marks the plan stale (`_on_pause_change`), so that step is
        refused on Continue and Claude plans again from a fresh look.
        """
        gate = self._gate
        did = {"mouse": "You used the mouse",
               "voice": "You said wait"}.get(
                   gate.paused_by if gate is not None else None,
                   "You pressed a key")
        turn = self._turn_field
        if turn is not None:
            # Escape is the only key that pauses a turn.
            if did == "You pressed a key":
                did = "You pressed Escape"
            return "\n".join([
                f"{did} during your turn, so Self Drive has paused.",
                f"The task: {self._short_task(self.task)}.",
                f"When you continue, you are back in {turn}."])
        lines = [f"{did}, so Self Drive has paused.",
                 f"The task: {self._short_task(self.task)}."]
        done = [step for step in self.steps if step.outcome == DONE]
        if done:
            lines.append(
                f"The last thing done: {done[-1].description.rstrip('.')}.")
        lines.append("When you continue, Claude looks at the window again "
                     "before doing anything.")
        return "\n".join(lines)

    def _ask_in_window(self, question):
        """Open the dialog for a step's question. Called by the gate on the
        step's thread, which then waits for the answer.

        THE WATCHER IS DISARMED while the dialog is up: the keys pressed in it
        are the user's answer, not the user taking the machine back. It still
        notes what reaches the target meanwhile (`take_input`), which is what
        the step is checked against when the user continues.

        WHAT THE STEP DEPENDS ON IS READ FIRST, while the target is in front
        and nothing has touched it (`applies`)."""
        if self._needs is not None:
            self._needs.read_before(self._channel, self.target)
        if self._watcher is not None:
            self._watcher.take_input()
            self._watcher.disarm()
        self._window.ask(question, self._chosen)

    def _chosen(self, action):
        """A button in the dialog, on the UI thread."""
        threading.Thread(target=self._answer, args=(action,),
                         name="selfdrive-answer", daemon=True).start()

    def _answer(self, action):
        """Put the target back in front, then pass the answer to the gate.

        THE TARGET FIRST: the dialog was in front, so the step the answer lets
        go would be refused for the target not being. A take over opens a box
        of its own and puts the target back after it; Stop gives the user
        their own window back instead."""
        gate = self._gate
        if gate is None:
            return
        if action in (choices.CONTINUE, choices.SKIP):
            if self.target is not None:
                try:
                    self._channel.focus(self.target)
                except Exception as exc:
                    applog.log(f"answer: could not refocus target: {exc}")
            if gate.asking() and self._watcher is not None:
                # A pause rearms it on resume (`_on_pause_change`).
                self._watcher.rearm()
        gate.answer(action)

    # ---- spoken to, by voice key or listen lock ----------------------------

    # Said when words reach the drive that are none of its commands. The
    # listen lock hears the whole room, so they are not taken as an
    # instruction unless they start with "take over" or "no".
    SPOKEN_HINT_ASKING = ("Say continue, skip or stop, or take over and what "
                          "to do instead.")
    SPOKEN_HINT_PAUSED = ("Say continue or stop, or take over and what to do "
                          "instead.")
    SPOKEN_HINT_RUNNING = ("Say wait to pause, stop to end the drive, or take "
                           "over and what to do instead.")
    # How long after the user stops talking a step stays held for their words
    # to be recognised and arrive. Recognition takes under a second for seven
    # seconds of speech, so past this, what was heard is probably nothing.
    RECOGNITION_GRACE_S = 4.0

    def user_speaking(self):
        """The user has started talking to this drive. Cut our voice off and
        hold the next step until what they say has been acted on. Any
        thread."""
        gate = self._gate
        if gate is None:
            return
        self._cancel_speech_timer()
        gate.user_speaking()
        try:
            self._narrator.hush()
        except Exception as exc:
            applog.log(f"spoken: could not hush: {type(exc).__name__}: {exc}")

    def user_quiet(self):
        """They have stopped talking. Let the step go if no words follow.
        Any thread."""
        gate = self._gate
        if gate is None:
            return
        self._cancel_speech_timer()
        timer = threading.Timer(self.RECOGNITION_GRACE_S, gate.user_spoke)
        timer.daemon = True
        self._speech_timer = timer
        timer.start()

    def _cancel_speech_timer(self):
        timer, self._speech_timer = self._speech_timer, None
        if timer is not None:
            timer.cancel()

    def spoken_to(self, command):
        """Act on words said to the drive: `command` as
        `voice.commands.drive_command` gives it, None for words that are none
        of its commands. Blocks while a pause is made, so never on the UI
        thread.

        THE DIALOG'S BUTTONS ARE PRESSED, through `window.answer`, so a spoken
        answer closes the dialog and reaches the gate exactly as a press
        does."""
        from voice.commands import DRIVE_NO, DRIVE_PAUSE

        gate = self._gate
        if gate is None:
            return
        self._cancel_speech_timer()
        what, instruction = command or (None, "")
        state = ("asking" if gate.asking()
                 else "paused" if gate.paused() else "running")
        applog.log(f"spoken: {what or 'nothing it knows'}"
                   f"{' with an instruction' if instruction else ''}, {state}")
        try:
            if gate.asking():
                answer = {choices.CONTINUE: choices.CONTINUE,
                          choices.SKIP: choices.SKIP, DRIVE_NO: choices.SKIP,
                          choices.ABORT: choices.ABORT,
                          choices.TAKE_OVER: choices.TAKE_OVER}.get(what)
                self._answer_spoken(answer, instruction,
                                    self.SPOKEN_HINT_ASKING)
            elif gate.paused():
                answer = {choices.CONTINUE: choices.CONTINUE,
                          choices.ABORT: choices.ABORT,
                          choices.TAKE_OVER: choices.TAKE_OVER}.get(what)
                self._answer_spoken(answer, instruction,
                                    self.SPOKEN_HINT_PAUSED)
            elif what == choices.ABORT:
                gate.answer(choices.ABORT)
            elif what in (DRIVE_PAUSE, DRIVE_NO):
                gate.pause("voice")
            elif what == choices.TAKE_OVER:
                self._spoken_instruction = instruction or None
                self._take_over_on_pause = True
                if not gate.pause("voice"):
                    # A question opened meanwhile, and answers it next time.
                    self._take_over_on_pause = False
                    self._spoken_instruction = None
                    self._safe_say(self.SPOKEN_HINT_ASKING)
            elif what is None:
                self._safe_say(self.SPOKEN_HINT_RUNNING)
            # Continue or Skip with nothing asked: nothing to do.
        finally:
            self.speech_handled()

    def speech_handled(self):
        """What the user said has been dealt with: let the next step go.
        Any thread."""
        self._cancel_speech_timer()
        gate = self._gate
        if gate is not None:
            gate.user_spoke()

    def _answer_spoken(self, answer, instruction, hint):
        if answer is None:
            self._safe_say(hint)
            return
        if answer == choices.TAKE_OVER:
            self._spoken_instruction = instruction or None
        if self._window.answer(answer):
            return
        # No dialog took it, so a later typed take over must not find this
        # instruction waiting.
        self._spoken_instruction = None
        if answer == choices.ABORT and self._gate is not None:
            # Stop still stops: the take over box may be what was open.
            self._gate.answer(choices.ABORT)

    def take_pending_message(self):
        """What the user typed during a take-over, once. None if nothing."""
        said, self._pending_message = self._pending_message, None
        return said

    def _on_pause_change(self, paused):
        """The run has been paused by real input, or let go again."""
        if paused:
            if self._take_over_on_pause:
                self._take_over_on_pause = False
                self._mark_stale("the user took over")
                self._paused_take_over()
                return
            gate = self._gate
            if gate is not None and gate.paused_by == "voice":
                # Nothing went into the target, but the plan is still held
                # stale, so Claude looks again once the user carries on.
                self._mark_stale("the user paused the drive")
                did = "You said wait"
            else:
                self._interfered = True
                self._mark_stale("the user used their own keyboard or mouse")
                did = "You used the keyboard or mouse"
            self._notify(Step(did, PAUSED,
                              "Waiting for you to continue or stop."))
            self._window.pause(self._pause_text(), self._chosen)
            return
        if self._watcher is not None:
            # Rearmed only on resume. The watcher disarms itself after one
            # report, so keys pressed during the pause announcement do not
            # queue a second pause.
            self._watcher.rearm()

    # How much of the task is read back, about eight seconds of speech.
    TASK_SPOKEN_LIMIT = 140

    @staticmethod
    def _short_task(what):
        """Enough of the task to recognise it by: the first sentence, or a cut
        at a word, followed by "and more". Never a fixed phrase, which would
        not tell the right task from the wrong one."""
        what = (what or "").strip().rstrip(".")
        if len(what) <= Run.TASK_SPOKEN_LIMIT:
            return what
        first = re.split(r"(?<=[.!?])\s", what, maxsplit=1)[0].strip().rstrip(".")
        if first and len(first) <= Run.TASK_SPOKEN_LIMIT:
            return f"{first}, and more"
        cut = what[:Run.TASK_SPOKEN_LIMIT].rsplit(" ", 1)[0].rstrip(",;:")
        return f"{cut}, and more"

    def _opening_line(self):
        # The task read back and the mode, and nothing else: only the
        # watcher-failed warning may join it.
        what = self._short_task(self.task)
        if not self._channel.acts:
            # A rehearsal must never sound like a drive.
            return f"Rehearsal. The task is {what}. Nothing will be clicked or typed."
        return f"The task is {what}. {self.mode.capitalize()} mode."

    def leave_user_here(self):
        """End without putting the user's window back: the drive has left
        them in the target to do something only they can, such as typing a
        password, and taking them away loses the place it found."""
        self._leave_here = True

    def _restore_user(self):
        """Put back the window the user was in, through the handback channel's
        focus.

        A bare SetForegroundWindow is refused from a process without recent
        input, which a run's process never has by the end, so it fails nearly
        every time.

        A REHEARSAL STILL HAS SOMETHING TO PUT BACK. It moves nothing itself,
        but its target is opened before it by the no-drive `open_app`, which
        acts, so the target is in front when it ends. A check's rehearsal has
        no handback channel that acts, since a check must never act.
        """
        if self._leave_here:
            applog.log("restore: left in the target, as the drive asked")
            return
        hwnd = self._user_window
        if (not hwnd or not self._handback.acts
                or not foreground.window_exists(hwnd)):
            return
        try:
            target = self._handback.target_for(hwnd,
                                               foreground.window_title(hwnd))
            result = self._handback.focus(target)
            landed = result.landed
            applog.log(f"restore: {target.name!r}: {result.detail}")
        except Exception as exc:
            applog.log(f"restore: {type(exc).__name__}: {exc}")
            landed = False
        if not landed:
            # Said rather than left: the user would type into the wrong window.
            self._safe_say("I could not put your window back in front.",
                           aloud=True)

    def target_closed(self):
        """The target's name if its window has closed, said aloud, else None.

        THE TARGET IS DROPPED, so the next step has to choose a window again,
        and choosing is announced. A window opened again is a new window to
        Windows, and without both halves said the user hears the drive lose
        it and then carry on somewhere unexplained."""
        target = self.target
        if target is None or not self._channel.closed(target):
            return None
        self.target = None
        self._safe_say(f"{target.name} has closed.")
        return target.name

    def _safe_say(self, text, aloud=False):
        try:
            self._narrator.say(text, aloud=aloud)
        except Exception as exc:
            applog.log(f"run: not spoken {text!r}: {type(exc).__name__}: {exc}")

    def _safe_announce(self, text):
        try:
            self._narrator.announce(text, interrupt=True)
        except Exception as exc:
            applog.log(f"run: not spoken {text!r}: {type(exc).__name__}: {exc}")

    # ---- the one path to an action ---------------------------------------

    def act(self, description, perform, always=False, needs=None):
        """Announce, ask, perform, record. The path for anything that may cost
        something.

        `perform` is a callable taking no arguments and returning an
        ActionResult. It is not called at all unless the user approved.
        `always` asks even in supervised mode. See `Gate.ask`. `needs` is
        what the step depends on, checked again once a question about it has
        been answered (`applies.Needs`).
        """
        with self._lock:
            self._let_reader_finish()
            gate = self._live_gate()
            # BEFORE THE CHECKS: during a pause the pause dialog is in front,
            # so the target check would refuse aloud over the pause.
            gate.hold(description)
            refusal = self._out_of_date() or self._target_moved_away()
            if refusal is not None:
                return refusal
            # Shown before it is asked: somebody checking the window for why
            # nothing is happening needs to see what is being waited on.
            self._notify(Step(description, WAITING, "Waiting for your answer."))
            self._needs = needs
            try:
                answer = gate.ask(description, always=always)
            finally:
                self._needs = None
            # AGAIN AFTER THE ASK: the user can pause while it waits and take
            # over with an instruction, which resumes the same ask. Performing
            # then acts on a window they have changed, and their instruction
            # waits behind the step's `until` instead of reaching Claude.
            refusal = self._out_of_date()
            if refusal is not None:
                return refusal
            if answer == choices.SKIP:
                return self._record(description, SKIPPED,
                                    "The user skipped this action.")
            if answer == choices.TAKE_OVER:
                return self._take_over(description)
            refusal = self._no_longer_applies(description, needs)
            if refusal is not None:
                return refusal
            return self._perform(description, perform, settle=True)

    def _no_longer_applies(self, description, needs):
        """Refuse, saying why, a step its question's answer has left behind.
        See `applies`."""
        if needs is None or not needs.read or self.target is None:
            return None
        acted, touched = (self._watcher.take_input() if self._watcher
                          is not None else ([], False))
        why = needs.check(self._channel, self.target, acted, touched)
        if why is None:
            return None
        applog.log(f"applies: refused {description!r}: {why}")
        # Said, or the user hears Continue followed by a fresh question with
        # nothing between.
        self._safe_announce("Something changed while you were deciding, so "
                            "I am looking again.")
        return self._record(
            description, REFUSED,
            f"Nothing was done: {why}, so this step may not apply any more. "
            f"Look or read again, then decide.")

    def do(self, description, perform, guard=True):
        """Announce an action and perform it, without asking for approval.

        For what changes nothing that doing it again cannot undo: opening what
        the task named, moving focus, scrolling. Asking about each would put
        decisions in front of the user that they already made by typing the
        task. Pause and stop still apply through `hold`.

        `guard=False` is for actions with no target yet, such as a launch:
        it skips only the check that the target is in front. Anything that
        sends synthetic input must keep it, since that input follows whatever
        is in front. An out-of-date plan is refused either way: a launch held
        by a pause would otherwise open a second copy of what the user opened
        while they had taken over.
        """
        with self._lock:
            self._let_reader_finish()
            gate = self._live_gate()
            gate.hold(description)
            pauses = gate.pauses
            refusal = self._out_of_date()
            if refusal is None and guard:
                refusal = self._target_moved_away()
            if refusal is not None:
                return refusal
            gate.announce_step(description)
            refusal = self._paused_during(description, pauses)
            if refusal is not None:
                return refusal
            return self._perform(description, perform)

    # How often a turn checks whether focus has left the field.
    TURN_POLL = 0.2
    # What the user pressed or did in a turn that can have acted beyond the
    # field, such as submitting a form, so Claude must look again.
    _TURN_ACTS = frozenset({"Enter", "Return", "a click"})

    def your_turn(self, field, index):
        """Put focus in the numbered field and let the user fill it in, until
        they move focus out of it. Returns a step whose `contents` is the
        field read back, kept out of `detail` because a step's detail is
        logged.

        ENDED BY FOCUS LEAVING THE FIELD WITHIN THE TARGET, never by a key of
        its own: Tab, Enter and a click all work, and nothing has to be
        learnt. Focus going to another app is not the end, since the user may
        be fetching a password from a password manager; behind, the target
        reads no focus at all (`Channel.focus_now`).

        No time limit. The watcher lets the user's keys and clicks through,
        and Escape pauses the drive as any key otherwise would. Continue then
        puts the user back in the field and the turn goes on; a take over's
        instruction ends it. Not put to the gate: it changes nothing the user
        has not just been told about."""
        field = _without_finish(field)
        line = f"Your turn: {field}. Tab away when done."
        with self._lock:
            self._let_reader_finish()
            gate = self._live_gate()
            gate.hold(line)
            refusal = self._out_of_date() or self._target_moved_away()
            if refusal is not None:
                return refusal
            # The plan before the turn. A pause marks it stale, which a turn
            # carried on after Continue has not made true.
            stale = self._stale

            def focus():
                return self._channel.focus_field(self.target, index)

            if not self._channel.acts:
                gate.announce_step(f"hand you {field} to fill in")
                return self._perform(line, focus)
            out = self._perform(line, focus)
            if out["outcome"] != DONE or not out.get("landed"):
                return out
            # From the moment focus is in the field, a pause is a pause in
            # the turn, which Continue goes back to (`_pause_text`).
            self._turn_field = field
            field_focus = self._channel.focus_now(self.target)
            if field_focus is None:
                self._turn_field = None
                return self._record(
                    line, FAILED, "Focus went to the field, but where it is "
                    "could not be read back, so the end of the user's turn "
                    "cannot be told. Look again.")

            def ended(detail):
                return self._record(line, DONE, detail,
                                    result=channels.ActionResult(
                                        True, channels.MOVED, detail))

            watcher = self._watcher
            if watcher is not None:
                watcher.take_input()
                watcher.turn(True)
            try:
                # SAID ONCE THE TURN HAS STARTED, so a key typed during the
                # line goes into the field instead of pausing the drive.
                # Aloud, a silent drive included: the user cannot take a
                # turn nobody told them about.
                self._narrator.announce(line, cue=CUE_ASK, interrupt=True,
                                        aloud=True)
                while True:
                    left_to = self._watch_turn(field_focus)
                    if left_to is not None:
                        self._narrator.cue(CUE_TURN_DONE, aloud=True)
                        break
                    # Paused, with Escape or by voice; Stop raises here.
                    self.wait_out_pause()
                    if self._pending_message is not None:
                        # Reaches Claude as this step's answer (`_through`).
                        return ended(f"The user paused during their turn in "
                                     f"{field} and took over.")
                    self._stale, self._interfered = stale, False
                    if not focus().landed:
                        return ended(f"The user paused during their turn in "
                                     f"{field} and carried on, but focus "
                                     f"could not be put back in the field. "
                                     f"Look again.")
                    self._narrator.announce(
                        f"Back to your turn: {field}.",
                        cue=CUE_ASK, interrupt=True, aloud=True)
            except channels.ChannelError as exc:
                return self._record(line, FAILED, f"The user's turn could "
                                    f"not be followed ({exc}). Look again.")
            finally:
                self._turn_field = None
                if watcher is not None:
                    watcher.turn(False)
            acted = watcher.take_input()[0] if watcher is not None else []
            pressed = sorted(set(acted) & self._TURN_ACTS)
            if pressed:
                self._mark_stale(f"the user pressed {' and '.join(pressed)} "
                                 f"in their turn")
            detail = (f"The user's turn in {field} is over: focus moved to "
                      f"{left_to.describe()}.")
            if pressed:
                detail += (f" They pressed {' and '.join(pressed)}, which may "
                           f"have done more than move on, such as submit the "
                           f"form: look before acting.")
            done = ended(detail)
            try:
                done["contents"] = self._channel.read(self.target, index)
            except channels.ChannelError as exc:
                done["contents"] = f"The field could not be read back ({exc})."
            return done

    def _watch_turn(self, field):
        """Block until focus is on another control of the target, and return
        that reading, or None once the run is paused. Raises Aborted on a
        stop, and ChannelError when the target closes."""
        while True:
            self._stop_if_aborted()
            if self.paused():
                return None
            if self._channel.closed(self.target):
                raise channels.ChannelError("its window closed")
            now = self._channel.focus_left(self.target, field)
            if now is not None:
                return now
            time.sleep(self.TURN_POLL)

    def opened(self):
        """An app or a page has just opened. Until the next action, steps do
        not wait for the screen reader: what it says then is its reading of
        the whole new window or page, which a user would cut short by acting,
        and a step waiting it out starts only once the page has been read."""
        self._just_opened = True

    def _let_reader_finish(self):
        """Hold the next action until the screen reader has finished speaking.

        Before the gate and the checks rather than just before acting: a key
        pressed while waiting pauses the run, and that has to stop this
        action, not the one after it."""
        if self._reader is not None and self._just_opened:
            applog.log("reader quiet: not waited, something has just opened")
        elif self._reader is not None:
            waited = system.wait_until_quiet(self._reader,
                                             since=self._acted_at,
                                             check=self._stop_if_aborted)
            applog.log(f"reader quiet: waited {waited:.2f}s")

    def _perform(self, description, perform, settle=False):
        """Perform, and record what the target announced either side of it.
        Split, because an announcement still arriving from the last step is
        not this one's.

        `settle` gives the target a moment to answer before the step is
        reported; see `Listener.take_settled`. Only for `act`: what `do`
        performs only moves, and an app seldom announces a move, so the wait
        would be added to every Tab for nothing.
        """
        before = self.heard()
        started = time.monotonic()
        try:
            result = perform()
            self._acted_at = time.monotonic()
            self._just_opened = False
        except channels.ChannelError as exc:
            out = self._record(description, REFUSED, str(exc))
        except Aborted:
            raise
        except Exception as exc:
            # A window closing mid-step surfaces as a raw Windows or UI
            # Automation error. Raised on, it reaches Claude as a crash.
            applog.log(f"step {description!r} raised {type(exc).__name__}: {exc}")
            out = self._record(
                description, FAILED,
                f"Something went wrong part way through ({exc}), so it is not "
                f"known whether it happened. Look before doing anything else.")
        else:
            # Before the announcement wait below, which is up to a second on
            # a step the app answers with silence.
            took = time.monotonic() - started
            out = self._record(description, DONE,
                               result.detail or result.evidence, result=result)
            if result.opened is not None:
                # What the task named was opened to be driven, so it becomes
                # the target here: left for Claude to choose, the old window
                # stays the target until then and every step is refused.
                self._set_target(result.opened)
                out["target"] = result.opened.name
            out["heard"] = self.heard(settle)
            out["took"] = took
            if result.warning:
                # Aloud, so a silent drive says it too: it is about the
                # user's own machine, such as their clipboard.
                self._safe_say(result.warning, aloud=True)
        out["heard_before"] = before
        return out

    @property
    def channel(self):
        """The channel the run drives through. Read-only: a run keeps one
        channel for its life."""
        return self._channel

    def looked(self, empty=None):
        """Claude has read the target again, so its next step is planned on
        what is there now, and the user's own input before the reading is
        not reported by the next action as well (`_interfered`).

        Called by look, read and see only: bringing the window forward again
        is not reading it. `empty` is whether look found nothing readable,
        which `see` reports; read and see leave it as it was.

        A method rather than an attribute the tools set, because the tools
        reach the run through `tools.Pending`, which forwards reads and not
        assignments."""
        self._stale = None
        self._interfered = False
        if empty is not None:
            self._reading_empty = empty

    def windows_listed(self):
        """Claude has listed the open windows. With no target that is the only
        fresh look there is, and a launch is planned on it; with a target,
        Claude must still read the target itself."""
        if self.target is None:
            self.looked()

    def _paused_during(self, description, pauses):
        """Refuse a step the user paused while it was being announced.

        A pause in the announcement cuts the speech off, and the step would
        still be performed once the announcement returned: the user hears
        nothing of it, and a window brought forward takes focus from the
        pause dialog. `pauses` is the gate's count from before the
        announcement, so only a pause that arrived during it refuses the
        step. The plan cannot tell: it may have been out of date already."""
        gate = self._live_gate()
        gate.hold(description)
        if gate.pauses == pauses:
            return None
        self._mark_stale("the user paused the drive")
        return self._out_of_date()

    def _mark_stale(self, why):
        # The first cause is kept: the refusal this produces is itself a
        # refused step, and must not replace the reason it was refused.
        if self._stale is None:
            self._stale = why

    def _out_of_date(self):
        """Refuse, silently, an action planned before something changed
        under it.

        Claude often sends several steps at once. When one of them is
        refused, skipped or taken over, the rest were planned on a window
        that is not there any more, and they would otherwise run blind: a
        Control Z sent behind a refused Delete lands on the confirmation
        still open and waits out its `until`. Nothing is announced, because
        nothing happens.
        """
        if self._stale is None:
            return None
        # With no target there is nothing to look at, and only listing the
        # windows clears the plan (`windows_listed`).
        again = ("List the windows again" if self.target is None
                 else "Look or read again")
        return self._record(
            "blocked", REFUSED,
            f"Nothing was done: {self._stale}, so this step was planned on a "
            f"window that may have changed. {again}, then decide.")

    def _target_moved_away(self):
        """Bring the target back if it is no longer the window in front, and
        refuse, out loud, only if it will not come.

        Injected input goes wherever focus is, so after a notification or
        another window takes the foreground the next keystroke would land in
        the wrong app. Checked here rather than in a channel so it applies to
        all of them, and before the announcement so nothing is put to the user
        that was never going to be sent.
        """
        if not self._channel.acts or self.target is None:
            return None
        try:
            if self._channel.is_front(self.target):
                return None
        except Exception as exc:
            # Unanswerable: the channel's own guard has the last word.
            applog.log(f"run: front check failed, not refusing: {exc!r}")
            return None
        if self._bring_target_back():
            return None
        try:
            other = self._channel.front_name()
        except Exception as exc:
            applog.log(f"run: front window unnamed: {exc!r}")
            other = ""
        instead = f": {other} is" if other else ""
        # Said to the user too, but asks nothing of them: any key of theirs
        # pauses the run, so they cannot bring the window back for it.
        message = (
            f"{self._channel.title_of(self.target)} is not in front"
            f"{instead}, and I could not bring it back, so I have not done "
            f"that."
        )
        self._safe_announce(message)
        return self._record("blocked", REFUSED, message)

    def _bring_target_back(self):
        """Bring the target back to the front, whatever took it, and say so.

        THE USER DID NOT TAKE IT: a key or click of theirs pauses the run
        first, so a paused run is never pulled back, and an unpaused one lost
        the front to something nobody chose, such as a notification, a window
        the app opened behind, or Claudio itself. Refusing then would end an
        unattended drive for no reason.
        """
        if self.paused():
            return False
        try:
            notification = self._channel.notification_in_front()
            applog.log(f"run: {self._channel.front_name()!r} took the front, "
                      f"bringing the target back")
            self._channel.focus(self.target)
            if not self._channel.is_front(self.target):
                return False
        except Exception as exc:
            applog.log(f"run: could not bring the target back: {exc!r}")
            return False
        title = self._channel.title_of(self.target)
        # Not interrupting: the screen reader may be reading the notification.
        try:
            self._narrator.announce(
                f"A notification took the front. Back to {title}."
                if notification else f"Back to {title}.")
        except Exception as exc:
            applog.log(f"run: not spoken: {exc!r}")
        return True

    def _take_over(self, description):
        """Hand the machine back and collect a correction, returned as the
        tool's RESULT so Claude carries on with its plan intact."""
        correction = self._ask_user(
            f"Enter what you'd like me to do instead of: "
            f"{description.rstrip('.')}.")
        if not correction:
            return self._record(description, TAKEN_OVER,
                                "The user took over and did not leave an instruction.")
        return self._record(description, TAKEN_OVER,
                            f"The user took over and says: {correction}")

    def _notify(self, step):
        """Show a step without keeping it. Used for the waiting line, which is
        news rather than history: the outcome replaces it a moment later."""
        if self._on_step is not None:
            try:
                self._on_step(step)
            except Exception as exc:
                applog.log(f"run: on_step failed: {type(exc).__name__}: {exc}")

    def _record(self, description, outcome, detail, result=None):
        if outcome in _PLAN_BREAKERS:
            self._mark_stale(_PLAN_BREAKERS[outcome])
        step = Step(description, outcome, detail)
        self.steps.append(step)
        self._notify(step)
        out = {"outcome": outcome, "detail": detail}
        if result is not None:
            out.update(result.as_dict())
        if self._interfered:
            self._interfered = False
            out["interfered"] = True
        return out

    # ---- things that are not actions -------------------------------------

    def look(self, fn, *args):
        """Run a read-only enquiry. No approval, but STOPPED IS STILL CHECKED:
        a read costs time, and time after the stop key reads as stop not
        working. Takes `fn`'s arguments like `asyncio.to_thread`, which the
        undriven path of `tools.enquire` calls with the same ones.

        HELD BY A PAUSE like any step: a reading taken while the user is in
        the target describes a window they are changing, and Claude acts on
        it the moment they let go."""
        self._stop_if_aborted()
        self._wait_out_user_pause()
        return fn(*args)

    def _wait_out_user_pause(self):
        """Hold a read while the user has the run paused, and only then:
        `wait_out_pause` also holds through the opening block, which a read
        need not wait for."""
        gate = self._gate
        if gate is not None and gate.paused():
            gate.hold()

    def wait(self, description, watch):
        """Announce a wait, then watch the target. Ungated, since it changes
        nothing, but ANNOUNCED: a wait can run for a minute, and silence that
        long reads as the run having died. `watch(stop)` is a
        `waiting.watch` with everything but `stop` already given."""
        with self._lock:
            gate = self._live_gate()
            gate.hold(description)
            # A wait is carried on after a pause, not refused like a step, so
            # its line is said until it is heard out.
            while not gate.announce_step(description):
                pass
            waited = watch(self._stop_if_aborted)
            # Not `_record`, which would use up the report that the user's own
            # input went into the target; the next action has to carry that.
            step = Step(description, DONE, waited.found or "time ran out")
            self.steps.append(step)
            self._notify(step)
            return waited

    def _stop_if_aborted(self):
        if self.aborted():
            raise Aborted("The user stopped the run.")

    # Every gate read copies `_gate` once: `end()` clears it on the turn-end
    # thread while a `wait_for` watch, which `asyncio.to_thread` cannot
    # cancel, can still be polling on its own.
    def _live_gate(self):
        """The drive's gate, for a step to read once and use throughout. A
        step that finds it cleared was ended by Stop while it waited."""
        gate = self._gate
        if gate is None:
            raise Aborted("The user stopped the run.")
        return gate

    def paused(self):
        """The user's own input has paused the run, which waits for their
        Continue, Take over or Stop."""
        gate = self._gate
        return gate is not None and gate.paused()

    def _interrupted(self):
        """Whether the user has paused or stopped the drive, for a step that
        is still going (`Channel.interrupted`)."""
        return self.paused() or self.aborted()

    def wait_out_pause(self):
        """Block until the user lets a paused run carry on. Raises Aborted if
        they stop it instead. Returns at once outside the drive."""
        gate = self._gate
        if gate is not None:
            gate.hold()

    def see(self, fn, name):
        """Photograph the target. Ungated like `look`.

        Each picture plays the shutter cue. "No accessibility info found" is
        said once per run, and only when the last look was empty: Claude also
        photographs windows that read perfectly well, to check a result.
        """
        self._stop_if_aborted()
        self._wait_out_user_pause()
        if self._reading_empty and not self._said_seeing:
            self._said_seeing = True
            self._safe_say(
                f"No accessibility info found. Using screenshots and mouse to "
                f"drive {name}."
            )
        try:
            self._narrator.cue(CUE_SHUTTER)
        except Exception as exc:
            applog.log(f"see: shutter cue failed: {exc}")
        return fn()

    def open_target(self, target, description):
        """Bring a target forward. Announced, and NOT gated: opening the app the
        task named is the task, not a decision.

        SILENT WHEN IT IS ALREADY IN FRONT. That is nearly always straight after
        open_url or open_app brought it up, which was announced a moment ago,
        and nothing moves. Bringing a window forward IS announced: focus leaves
        what the user was doing, and the title is where a wrong window choice
        is heard before anything is pressed."""
        self._let_reader_finish()
        # Ungated is not unconditional: pause and stop still apply.
        gate = self._live_gate()
        gate.hold()
        pauses = gate.pauses
        try:
            if self._channel.is_front(target):
                self._set_target(target)
                detail = "It was already at the front, so nothing needed doing."
                return self._record(
                    description, DONE, detail,
                    channels.ActionResult(True, channels.MOVED, detail))
        except Exception as exc:
            # Unanswerable; the focus attempt below settles it.
            applog.log(f"open_target: front check failed: {exc!r}")
        try:
            self._narrator.announce(as_intent(description), interrupt=True)
        except Exception as exc:
            # Logged separately so a speech failure is not mistaken for a
            # window that would not come forward.
            applog.log(f"open_target: narration raised {type(exc).__name__}: {exc}")
            raise
        refusal = self._paused_during(description, pauses)
        if refusal is not None:
            return refusal
        try:
            result = self._channel.focus(target)
        except channels.ChannelError as exc:
            applog.log(f"open_target: focus refused: {exc}")
            return self._record(description, REFUSED, str(exc))
        self._acted_at = time.monotonic()
        self._set_target(target)
        applog.log(f"open_target: landed={result.landed} {result.detail!r}")
        return self._record(description, DONE, result.detail or result.evidence,
                            result=result)

    def _set_target(self, target):
        if target is not self.target:
            self._channel.listen(target)
            self._watch_target(target)
        self.target = target

    def _watch_target(self, target):
        """Tell the watcher which process is being driven, so it can tell
        the user's input to it from input to anything else."""
        if self._watcher is not None:
            try:
                self._watcher.target_pid = self._channel.pid_of(target)
            except Exception as exc:
                applog.log(f"run: no process for the target: {exc!r}")

    def heard(self, settle=False):
        """What the target has announced since this was last asked, with
        `settle` once it has had a moment to answer an action."""
        try:
            if settle:
                return self._channel.heard_settled()
            return self._channel.heard()
        except Exception as exc:
            applog.log(f"run: announcements unreadable: {exc}")
            return []

    def abort(self):
        """Stop the run from outside the dialog, and say so. The caller cancels
        the turn itself; see `Driver.abort`. Harmless outside the drive."""
        gate = self._gate
        if gate is not None:
            gate.abort()

    def aborted(self):
        """Whether the user has stopped the run. False outside the drive,
        when there is no gate."""
        gate = self._gate
        return gate is not None and gate.aborted()

    def say(self, text):
        """Speak something that is not an action, such as what was found.
        Interrupts: it comes after an action, when the reader is busiest.

        HELD THROUGH A PAUSE like an action. A paused user has the machine,
        and a paragraph about the page read over them is the run carrying on
        in all but name."""
        gate = self._gate
        if gate is not None:
            gate.hold()
        self._narrator.announce(text, interrupt=True)
