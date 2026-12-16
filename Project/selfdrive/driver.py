"""One Self Drive, from the opening block to the handback.

A drive rides an ordinary conversation: its engine is lent to the driver
(`borrow_engine`), and the drive starts inside a turn already in flight
(`attach`) and ends with that turn or at `end_drive`, whichever comes first.

NOTHING HERE MAY IMPORT wx. Callbacks fire on whatever thread the work happened
on, and a UI caller marshals inside them.

The caller owns showing the transcript and asking the take-over question. This
owns the voice, the run, the briefing, which of Claude's words are spoken, the
thinking tick, and winding up.
"""

import threading
import time

import sounds
from applog import log as _log
from markdown_speech import markdown_to_speech

from . import channel as channels
from . import choices, doctrine, system, tools
from . import narrator as narration
from . import run as runs


_DRIVING_PREFIX = f"mcp__{tools.SERVER_NAME}__"
# What a tool outside the drive is doing, in words. See `Driver.note_tool`.
_OUTSIDE_WORK = {
    "Bash": "Running a command",
    "PowerShell": "Running a command",
    "WebFetch": "Looking something up online",
    "WebSearch": "Looking something up online",
    "Read": "Reading files",
    "Grep": "Reading files",
    "Glob": "Reading files",
    "Edit": "Editing files",
    "Write": "Editing files",
}
# Bookkeeping that finishes at once, so there is no stall to explain.
_UNANNOUNCED_TOOLS = frozenset(("TodoWrite", "ToolSearch"))


class DriverError(RuntimeError):
    """A run that could not be started. Distinct from one that started and then
    went wrong, which is reported through the transcript and spoken aloud."""


class Options:
    """How a run should behave, as a plain record a caller with no UI can
    build. The saved preferences come from `preferences.options`; `attach`
    sets the mode, `silent` and `keys_pause` for each drive.

    `rehearse` makes EVERY channel this driver builds a rehearsal, which is
    how a check runs the loop against the real desktop without touching it.
    A single rehearsal drive asks through `attach` instead."""

    def __init__(self, voice_name=None, rate=3, mode=choices.STEP_BY_STEP,
                 rehearse=False, silent=False, keys_pause=True):
        # None is the system default voice.
        self.voice_name = voice_name
        self.rate = rate
        self.mode = mode
        # Speak only errors. See `attach`.
        self.silent = silent
        # Whether the user's own keys pause the run. See `attach`.
        self.keys_pause = keys_pause
        self.rehearse = rehearse


class Driver:
    """Runs the drives of one conversation.

    Every callback is optional and every one of them can arrive on a thread
    that is not the caller's:

      - `on_line(text)`   a line for the transcript.
      - `on_take_over(prompt) -> str` passed through to the Run. It BLOCKS
        the run while the user answers, which is what makes take-over a pause.
      - `window` passed through to the Run: where the user answers. See
        `Run`.
      - `on_active(active)` a drive has started (True) or ended (False),
        called once each way, in that order.
    """

    # The thinking tick. A round trip carrying a picture can take 21 seconds of
    # silence, which reads as a stall. Shorter than the main
    # window's delay because the user is in another app with nothing to check;
    # three seconds of quiet is already past what any announcement takes.
    THINK_AFTER = 3.0
    THINK_EVERY = 4.0
    THINK_POLL = 0.5
    # Silence before work outside the drive is put into words. Most of it
    # finishes within a few seconds, and announcing every stretch of it makes
    # a drive mostly talk about itself; the tick already covers a short wait.
    OUTSIDE_AFTER = 15.0

    def __init__(self, options=None, on_line=None, on_take_over=None,
                 window=None, on_active=None):
        self.options = options or Options()
        self._on_line = on_line
        self._on_take_over = on_take_over
        self._window = window
        self._on_active = on_active
        # Whether driving is permitted at all, from App settings. On by
        # default because ASKING IS THE PERMISSION: a drive starts only when
        # the user asks in words, and the opening reads the task back before
        # anything is touched, so a mistaken one is stoppable within seconds.
        # This is the only switch: there is no per-conversation one.
        self.allowed = True
        # The mode a drive from the conversation uses when the request does
        # not name one. Set from App settings by the window that owns this.
        self.default_mode = choices.SUPERVISED
        self._run = None
        self._engine = None
        self._narrator = None
        self._channel = None
        # The window in front when the caller's turn began. See `turn_began`.
        self._turn_window = None
        # The last thing Claude wrote this turn, spoken when the turn ends.
        self._last_text = ""
        # Whether `end_drive` reported the task as not done, which makes its
        # summary an error and so spoken even in a silent drive.
        self._end_failed = False
        # Whether the engine is mid-turn. The tick needs BOTH this and silence:
        # busy alone talks over the announcements, silence alone never stops.
        self._busy = False
        self._last_think_tick = 0.0
        self._stop_ticking = threading.Event()
        self._ticker = None
        # What Claude is doing outside the drive, in words, while it has not
        # been announced yet. None when there is nothing to say. See
        # `note_tool`.
        self._outside_doing = None
        # Whether this stretch of outside work has been announced already.
        self._outside = False
        # The thread winding up the last turn, or None. See `_turn_ended`.
        self._wrapping = None

    # ---- what a caller asks it to do -------------------------------------

    @property
    def active(self):
        """Whether a drive is live.

        THE RUN, NOT THE ENGINE. A conversation's engine is lent to the driver
        when it is built, long before any drive; counting it would hand every
        ordinary reply to a driver with no run to speak it, silencing them all.
        """
        return self._run is not None

    def tool_refusal(self, tool_name):
        """Why a file edit is refused now, or None. Read-only work stays free.

        NO CODE CHANGES WHILE DRIVING. The app under test is already running,
        so a fix cannot reach it until a rebuild, and meanwhile the user's
        machine is held with the target in front and nothing happening. A
        rule in code, not only the briefing: the model forgets.
        """
        if self._run is None:
            return None
        return (f"Refused: {tool_name} is not available while a Self Drive is "
                f"under way. Note the problem, carry on with the drive, and "
                f"make the change after end_drive.")

    @property
    def busy(self):
        return self._busy

    @property
    def run(self):
        """The Run the driving tools act through, or None between drives."""
        return self._run

    def borrow_engine(self, engine):
        """Point the driver at the conversation's engine, so `start_drive` has
        something to attach to. The driver never shuts it down: that would
        destroy the conversation the user is talking to."""
        self._engine = engine
        engine.tool_guard = self.tool_refusal

    def attach(self, task, mode=choices.SUPERVISED, silent=False,
               keys_pause=True, rehearse=False):
        """Drive from a turn that is ALREADY in flight, on somebody else's engine.

        Claude is inside the tool call that asks for this, so there is nothing
        to start and nothing to send, and the user's own Stop reaches the drive.

        Returns the briefing (`_briefing`), which the caller hands back as the
        tool's result.

        Returns as soon as the WATCHER IS RUNNING, not when the opening block
        has been spoken: the gate holds actions until the block finishes and lets
        reads through, so Claude can look around meanwhile.

        `silent` speaks nothing and plays no cues except for an error, so the
        user's screen reader is heard alone, as when a demo is being recorded.
        It is always unattended: a question nobody hears is a run that hangs.

        `keys_pause` False, for a silent drive only, lets the user press keys
        in the target as part of the task, such as a key Self Drive cannot
        send, without pausing the run. Clicks still pause it, and Claudio's
        own Stop still stops it.

        `rehearse` announces every action and performs none, for this drive
        only: the next drive, and the tools that work with no drive, act for
        real. Never silent, since a rehearsal is for hearing the plan.

        REFUSED WHILE A DRIVE IS LIVE. A second bracket would leave the first
        run's watcher and dialog with nothing to end them.
        """
        if self._engine is None:
            raise DriverError(
                "No conversation engine to drive from. borrow_engine first."
            )
        if self._run is not None:
            raise DriverError(
                "A drive is already under way. Carry on with it, or call "
                "end_drive first to start a different one.")
        if mode not in choices.MODES:
            raise DriverError(f"Unknown Self Drive mode: {mode!r}")
        if silent and mode != choices.UNATTENDED:
            raise DriverError("A silent drive cannot ask anything, so it must "
                              "be unattended.")
        self.options.mode = mode
        if not keys_pause and not silent:
            raise DriverError("Only a silent drive can let the user's keys "
                              "through without pausing.")
        if rehearse and silent:
            raise DriverError("A rehearsal is spoken so the plan can be "
                              "heard, so it cannot be silent.")
        self.options.silent = silent
        self.options.keys_pause = keys_pause
        self._await_wrap_up()
        self._build(task, rehearse)
        self._outside = False
        self._outside_doing = None
        # BUSY BY DEFINITION: the caller's busy signal fired when the turn
        # began, before any drive existed to hear it, so without this the
        # thinking tick never plays in a conversation drive.
        self.set_busy(True)
        self._start_ticking()
        briefing = self._briefing()
        self._open_bracket()
        return briefing

    def new_channel(self, rehearse=False):
        """A channel that acts, or a rehearsal if this drive or the options
        ask for one. A drive keeps its own; the tools that work with no drive
        under way take a new one per call, since a channel's numbered readings
        and listener belong to a run."""
        return (system.RehearsalChannel()
                if rehearse or self.options.rehearse
                else system.ActingChannel())

    def note_text(self, text):
        """Hold something Claude wrote, to be spoken when the turn ends.

        The caller's own speech stands down while a run is on: nothing it
        renders can be heard with another app in front, and only the LAST thing
        written in a turn is worth reading out.
        """
        text = (text or "").strip()
        if text:
            self._last_text = text

    def note_tool(self, name):
        """Claude has asked for a tool. Called from a conversation, whose
        model has every tool rather than only the driving ones.

        WORK OUTSIDE THE DRIVE IS PUT INTO WORDS ONLY WHEN IT RUNS LONG. A
        command or a web fetch speaks nothing, and with the target in front the
        drive's voice is all the user hears, so half a minute of it sounds like
        a stall. The tick announces it after `OUTSIDE_AFTER` seconds of
        silence, at most once per stretch; the first driving tool afterwards
        re-arms it.
        """
        if self._run is None or self._narrator is None:
            return
        if name.startswith(_DRIVING_PREFIX):
            self._outside = False
            self._outside_doing = None
            return
        if self._outside or name in _UNANNOUNCED_TOOLS:
            return
        self._outside_doing = _OUTSIDE_WORK.get(name, "Working on something")

    def turn_began(self):
        """The caller's turn has begun: the window in front now is the one to
        give back when a drive in this turn ends.

        NOT THE ONE IN FRONT AT `start_drive`. `open_app`, `open_url` and
        `choose_target` work with no drive under way, so Claude has often
        brought the target forward already, and the handback would put the
        user back in the app it drove."""
        self._turn_window = runs.front_handle()

    def set_busy(self, busy):
        """Tell the driver whether the caller's turn is in flight. Only the
        thinking tick reads it; see `_maybe_tick`."""
        self._busy = bool(busy)
        if busy:
            self._last_think_tick = time.monotonic()

    def notify_turn_ended(self):
        """The caller's turn is over, so the machine goes back: handback
        spoken, focus restored, watcher stopped. See `_turn_ended`."""
        self.set_busy(False)
        self._turn_ended()

    # How long `end_drive` waits for the handback before answering Claude
    # anyway. The closing account is spoken in full first, so this is sized for
    # a long paragraph, not for the handback alone.
    END_WITHIN = 90.0

    def end_drive(self, summary="", failed=False, leave_here=False):
        """End an attached drive NOW, without waiting for the turn to end.

        A turn can run on for minutes after the last step, and until the drive
        ends it watches the user's keys, ticks, and speaks replies in its own
        voice.

        `summary` is the account spoken before the handback. Without one, the
        last thing Claude wrote is spoken instead. `failed` marks it as an
        error, which a silent drive still speaks. `leave_here` leaves the user
        in the target (`Run.leave_user_here`).

        BLOCKS UNTIL THE HANDBACK HAS BEEN SPOKEN and focus restored, so the
        reply Claude writes next cannot be announced over it.

        Returns False if no drive was live.
        """
        if self._run is None:
            return False
        summary = (summary or "").strip()
        if summary:
            self._last_text = summary
        self._end_failed = bool(failed)
        if leave_here:
            self._run.leave_user_here()
        wrapping = self._turn_ended()
        if wrapping is not None:
            wrapping.join(self.END_WITHIN)
        return True

    def abort(self):
        """Cancel the turn in flight. Called by a caller's own Stop.

        Not marshalled: `Engine.interrupt` only schedules a coroutine on the
        engine's own loop.

        BOTH HALVES ARE NEEDED. Interrupting the engine stops Claude asking for
        more steps; aborting the run makes the stop audible and cuts short a
        call already in flight.
        """
        run = self._run
        if run is not None:
            run.abort()
        self._interrupt_turn()

    # ---- spoken to, by voice key or listen lock ----------------------------

    def user_speaking(self):
        """The user has started talking to this conversation. Any thread."""
        run = self._run
        if run is not None:
            run.user_speaking()

    def user_quiet(self):
        """They have stopped talking. Any thread."""
        run = self._run
        if run is not None:
            run.user_quiet()

    def speech_handled(self):
        """What they said was dealt with outside the drive. Any thread."""
        run = self._run
        if run is not None:
            run.speech_handled()

    def spoken_to(self, command):
        """Words said to the drive, as `voice.commands.drive_command` gives
        them. False if no drive is live. On a thread of its own, since
        acting on them can make a pause, which waits for the front."""
        run = self._run
        if run is None:
            return False
        threading.Thread(target=run.spoken_to, args=(command,),
                         name="selfdrive-spoken", daemon=True).start()
        return True

    def _interrupt_turn(self):
        """Cancel the turn and nothing else. The gate calls this for the stop
        key after stopping itself, so `abort` here would go round in a circle."""
        engine = self._engine
        if engine is not None:
            engine.interrupt()

    def finish(self):
        """End any drive without its closing account. Safe to call more than
        once, and it must be: a window closing and a failed start can both
        arrive. The borrowed engine is kept: it outlives every drive in the
        conversation."""
        self._stop_ticking.set()
        self._busy = False
        run, speaker = self._run, self._narrator
        self._run = self._narrator = None
        if run is not None:
            self._tell_active(False)
        if run is None and speaker is None:
            return

        def wind_up():
            # On a thread, because the handback is spoken and blocks.
            try:
                if run is not None:
                    run.end()
            finally:
                if speaker is not None:
                    speaker.shutdown()

        self._wrapping = threading.Thread(target=wind_up, name="selfdrive-windup",
                                          daemon=True)
        self._wrapping.start()

    # ---- starting a drive -----------------------------------------------

    def _build(self, task, rehearse=False):
        """The voice, the channel and the run."""
        try:
            self._narrator = narration.Narrator(
                voice_name=self.options.voice_name, rate=self.options.rate,
                silent=self.options.silent,
            )
        except narration.NarrationError as exc:
            # If it cannot speak it must not drive, and this is before the user
            # has been sent into another app, so it can be reported normally.
            raise DriverError(str(exc)) from exc

        # Held here as well as in the Run: the opening prompt describes it.
        self._channel = channel = self.new_channel(rehearse)
        # A rehearsal the user asked for still gives their window back; a
        # check's (`options.rehearse`) never acts at all.
        handback = (system.ActingChannel()
                    if rehearse and not self.options.rehearse else None)
        self._run = runs.Run(
            self._narrator,
            channel,
            task,
            mode=self.options.mode,
            on_take_over=self._on_take_over,
            on_abort=self._interrupt_turn,
            window=self._window,
            wait_for_reader=self.options.silent,
            keys_pause=self.options.keys_pause,
            handback_channel=handback,
        )
        self._tell_active(True)
        self._line(f"Task: {task}")
        self._line(f"Channel: {channel.name}. "
                   f"Speech: {self._narrator.channel_name}.")

    def _opening_prompt(self):
        """What the model is told before it has looked at anything.

        The window list goes IN it: enumerating costs milliseconds, while
        Claude asking for it costs a round trip of silence after the opening.
        """
        run = self._run
        # UNATTENDED COVERS TWO SITUATIONS, and "the user is away" is only
        # one of them. A silent drive is recording a demo, so the user is at
        # the machine; what is true there is that nothing can reach them,
        # since narrating would be recorded over the top of the app.
        nobody_to_ask = (
            "the user is at the machine, but nothing can be put to them while "
            "the drive is silent"
            if self.options.silent else
            "the user is away and NOTHING will be put to them"
        )
        # EVERY LINE NAMES ITS MODE. The briefing is where a model that asked
        # for one mode and got another finds out: it is handed back the mode
        # that is actually running, and a line that only described the asking
        # could be read as agreeing with whatever it believed it set.
        mode = {
            choices.STEP_BY_STEP:
                "STEP BY STEP: the user continues or skips each action in a "
                "dialog, so every one of them waits for an answer.",
            choices.SUPERVISED:
                "SUPERVISED: only an action that spends, sends, deletes or "
                "overwrites is put to the user. Everything else goes through "
                "without asking, so narrate carefully.",
            choices.UNATTENDED:
                f"UNATTENDED: {nobody_to_ask}, including about actions that "
                "cannot be undone. Do only what the task asked for, and stop "
                "rather than guess.",
        }[run.mode]
        channel = self._channel
        silent = (
            " SILENT: nothing you do or say is spoken, so the user's screen "
            "reader is heard on its own, and the say tool is not heard. Each "
            "action waits for the screen reader to finish speaking first, so "
            "never wait for speech yourself. If the "
            "task cannot be finished, call end_drive with failed set to true "
            "and the reason in the summary: that is spoken aloud."
            if self.options.silent else ""
        )
        if not self.options.keys_pause:
            silent += (
                " THE USER'S KEYS DO NOT PAUSE THIS DRIVE: they will press keys "
                "in the target themselves as part of the task, and nothing "
                "tells you when they have. Where the task has them press one, "
                "wait for the change it makes, then look before acting again."
            )
        rehearsal = (
            "" if channel.acts else
            " REHEARSAL: no action will actually be performed, and every action "
            "will report that it was not sent. That is expected. Work through "
            "the whole task anyway, describing each step as you would for real, "
            "so the user can judge the plan."
        )
        try:
            targets = channel.list_targets()
            listing = "\n".join(f"  {t.listing()}" for t in targets)
            icons = channel.list_tray()
            if icons:
                listing += f"\n  {channels.tray_listing(icons)}"
        # Broad: the listing goes through the system's own interfaces and
        # the channel, whose errors share no base class, and the drive starts
        # without it.
        except Exception as exc:
            _log(f"opening prompt: windows unreadable: {exc!r}")
            listing = "  (could not be read; call list_targets)"
        return (
            f"Task: {run.task}\n\n{mode}{silent}{rehearsal}\n\n"
            f"Open windows right now:\n{listing}\n\n"
            "Choose the one the task names and get on with it."
        )

    # How long `attach` waits for the watcher. Starting takes milliseconds;
    # the budget only stops a wedged watcher thread hanging a tool call for
    # ever.
    CLAIM_WITHIN = 10.0

    def _open_bracket(self):
        """Open the drive's bracket on a thread of its own, since `begin`
        blocks until the opening has been heard.

        Waits until the watcher is RUNNING, so the tool cannot answer before
        the gate exists, and a watcher that cannot start is raised at the
        caller rather than found mid-drive.
        """
        run = self._run
        claimed = threading.Event()
        failure = []

        def go():
            try:
                run.begin(on_claimed=claimed.set,
                          user_window=self._turn_window)
            except Exception as exc:
                failure.append(exc)
                # Set either way, or the caller waits out the whole budget.
                claimed.set()
                self._failed(exc)

        threading.Thread(target=go, name="selfdrive-begin", daemon=True).start()
        if not claimed.wait(self.CLAIM_WITHIN):
            exc = DriverError("The drive could not start watching for you "
                              "in time.")
            self._failed(exc)
            raise exc
        if failure:
            raise DriverError(str(failure[0]))

    def _briefing(self):
        """Everything Claude needs to drive, as the result of one tool call.

        The doctrine cannot ride on the system prompt of a conversation that is
        not always driving, so it is returned, which puts it in context at the
        moment it begins to matter.
        """
        return f"{doctrine.DOCTRINE.strip()}\n\n{self._opening_prompt()}"

    def _turn_ended(self):
        """End the drive: the closing account, then the handback.

        A DRIVE MUST NOT OUTLIVE ITS TURN: left open on a conversation the user
        carries on using, it reads their replies in the drive's voice and ticks
        alongside the window's heartbeat.

        The narrator is torn down INSIDE `wrap_up`, after the closing remark;
        shutting it down on this thread cuts that sentence in half.

        Returns that thread, or None if there was no run.
        """
        run = self._run
        if run is None:
            return None
        final, self._last_text = self._last_text, ""
        failed, self._end_failed = self._end_failed, False
        if run.aborted():
            # The held text is working-out from before the user's Stop, and
            # reading it delays "Stopped".
            final = ""
        speaker = self._narrator
        # Cleared before the thread starts: the conversation's next reply can
        # arrive while the remark is still being spoken.
        self._stop_ticking.set()
        self._busy = False
        self._run = self._narrator = None
        self._tell_active(False)

        def wrap_up():
            # The account first: the handback is what tells the user the
            # machine is theirs again, so it comes last.
            if final and speaker is not None:
                say_safely(speaker, markdown_to_speech(final), aloud=failed)
            run.end()
            if speaker is not None:
                speaker.shutdown()

        thread = threading.Thread(target=wrap_up, name="selfdrive-turn-end",
                                  daemon=True)
        self._wrapping = thread
        thread.start()
        return thread

    def _await_wrap_up(self):
        """Wait for the last drive's wrap-up, before a new bracket opens.

        Its `run.end` stops the watcher and closes the dialog only after the
        closing remark has been spoken.
        """
        wrapping = self._wrapping
        if wrapping is not None and wrapping is not threading.current_thread():
            wrapping.join(self.END_WITHIN)

    def _failed(self, exc):
        """A run that could not open its bracket. The usual cause is a
        watcher the system refused, which must never be found mid-drive."""
        _log(f"driver: could not start: {exc}")
        self._line(f"Could not start: {exc}")
        self.finish()

    # ---- the thinking tick -----------------------------------------------

    def _start_ticking(self):
        self._stop_ticking.clear()
        self._ticker = threading.Thread(target=self._tick,
                                        name="selfdrive-tick", daemon=True)
        self._ticker.start()

    def _tick(self):
        while not self._stop_ticking.wait(self.THINK_POLL):
            self._maybe_tick()

    def _maybe_tick(self):
        """Whether the tick belongs here, apart from the loop so a check can
        exercise it without waiting real seconds.

        NEEDS BUSY AND SILENCE, BOTH. Busy alone ticks over the announcements;
        silence alone never stops, because a drive waiting on Claude is a run
        with nobody talking.
        """
        speaker = self._narrator
        if not self._busy or self._run is None or speaker is None:
            return
        if self._run.paused():
            # A paused user has gone to do something else.
            return
        if speaker.silent:
            return
        quiet = speaker.quiet_for()
        if quiet < self.THINK_AFTER:
            return
        doing = self._outside_doing
        if doing is not None and not self._outside and quiet >= self.OUTSIDE_AFTER:
            self._outside = True
            # Not interrupting: the user may be reading the target meanwhile.
            threading.Thread(
                target=say_safely,
                args=(speaker, f"Still working, away from the app: {doing.lower()}."),
                kwargs={"interrupt": False},
                name="selfdrive-outside", daemon=True,
            ).start()
            return
        now = time.monotonic()
        if now - self._last_think_tick < self.THINK_EVERY:
            return
        self._last_think_tick = now
        sounds.play_heartbeat_full()

    # ---- telling the caller ----------------------------------------------

    def _line(self, text):
        if self._on_line is not None:
            self._on_line(text)

    def _tell_active(self, active):
        if self._on_active is not None:
            self._on_active(active)


def say_safely(speaker, text, interrupt=True, aloud=False):
    """Say something, logging a speech failure.

    INTERRUPTS BY DEFAULT: at the end of a turn the user's reader is usually
    part way through reading what the last action changed.
    """
    try:
        speaker.announce(text, interrupt=interrupt, aloud=aloud)
    except Exception as exc:
        # The run is winding up, or the user aborted mid-sentence.
        _log(f"driver: remark not spoken: {exc}")
