"""Tool approvals asked and answered by voice, for a conversation the user is
not looking at.

The question is spoken, and the answer is either said (the voice key,
then "yes", "no" or "always") or given with a key on Claudio's chord,
held only while a question is waiting. Plain number keys are not an option:
Windows holds Control+Windows+Shift with every digit, and a bare digit taken
machine-wide would approve a command for whoever typed a 1 in another app. On
a Mac the chord is Control+Command+Shift (`global_hotkeys.CHORD_NAME`).

Requests are asked ONE AT A TIME. Parallel tool calls arrive together, and two
questions in flight would leave the user answering one while the other waits
for ever, holding the turn up.

Every request and answer is logged to voice.log: "it keeps asking" and "it
can't hear me" sound identical from the outside. The words asked and heard are
logged only as `voice_log` allows.
"""

import asyncio
import functools
import time

import sounds
from applog import log
from engine import ALLOW_FOR_CONVERSATION
from global_hotkeys import CHORD_NAME, HotkeyError, Hotkeys

from . import keys as voice_keys
from . import policy, voice_log


KEYS = {policy.YES: ord("Y"), policy.NO: ord("N"), policy.ALWAYS: ord("A")}
KEY_NAMES = {
    policy.YES: f"{CHORD_NAME}, Y",
    policy.NO: f"{CHORD_NAME}, N",
    policy.ALWAYS: f"{CHORD_NAME}, A",
}

# Same reasoning as Self Drive's gate: silence while waiting is
# indistinguishable from a crash, and a nag while the user thinks is worse.
# Counted only while nothing is heard: not while the question is still being
# spoken, and not while the microphone is open, since a reminder spoken over
# the user is recorded with their answer and heard as a no.
FIRST_REMINDER_S = 6
# Quiet after the one reminder, after which the question counts as a no: a
# user who has let it go twice has chosen not to answer, and a question
# repeated indefinitely holds up the conversation.
GIVE_UP_S = 10
# The answer when nobody gave one.
UNANSWERED = "unanswered"
UNANSWERED_REASON = ("The user did not answer, so it was not done. Do not "
                     "ask again unless they bring it up.")
# How often a held reminder looks again.
BUSY_POLL_S = 0.5


class _Question:
    def __init__(self, tool_name, loop, future):
        self.tool_name = tool_name
        self.loop = loop
        self.future = future
        # The user said "stop", so its withdrawal is not announced.
        self.stood_down = False


def _settle(future, value):
    if not future.done():
        future.set_result(value)


def _release(hotkeys, started):
    # Read so a refusal is not logged as an exception never retrieved; the
    # keys were not taken then, and stop() does nothing.
    started.exception()
    hotkeys.stop()


class VoiceApprovals:
    def __init__(self, say, silence, speaking, trust_commands,
                 hands_free=False):
        """`say(text)`, `silence()` and `speaking()` use the voice asking,
        from any thread. `trust_commands()` moves the conversation to Auto,
        for "always" to a command; called on the engine loop. `hands_free`:
        asked for the listen lock, where an answer is simply said. May be
        changed between questions."""
        self._say = say
        self.hands_free = hands_free
        self._silence = silence
        self._speaking = speaking
        self._trust_commands = trust_commands
        # Connector tools' own labels, by full name. See `_label`.
        self._labels = {}
        # The keys and how to answer are explained once, on the first question.
        self._explained = False
        # Created on the engine's loop at first use, and dropped with it.
        self._lock = None
        self._pending = None
        # Set from the trigger thread. See `_wait`.
        self._mic_open = False
        self._quiet_since = time.monotonic()

    @property
    def pending(self):
        """A question is waiting for an answer."""
        return self._pending is not None

    def mic_opened(self):
        """The user has started talking. Safe from any thread."""
        self._mic_open = True

    def mic_closed(self):
        self._mic_open = False
        self._quiet_since = time.monotonic()

    def reset(self):
        """A new conversation, on a new engine: the lock belongs to the old
        engine's loop."""
        self._labels.clear()
        self._lock = None

    async def decide(self, tool_name, tool_input, edit_folders,
                     mcp_status=None):
        """True to allow, `ALLOW_FOR_CONVERSATION` to allow the tool from now
        on, False to refuse, or a string to refuse with: the user's own words,
        so Claude can act on them. Runs on the engine loop.

        `mcp_status`, an async callable returning the CLI's MCP status, lets a
        connector tool be judged by its own label instead of its name. A
        request queued behind an "always" for the same tool never gets here:
        the engine answers it (`Engine._can_use_tool`)."""
        label = await self._label(tool_name, mcp_status)
        reason = policy.auto_allowed(tool_name, tool_input, edit_folders,
                                     label)
        if reason:
            log(f"approval: {tool_name} allowed, {reason}", name="voice")
            return True
        # ONE QUESTION AT A TIME: two in flight hang the turn. Made here, on
        # the engine's loop, which is why `reset` drops it.
        if self._lock is None:
            self._lock = asyncio.Lock()
        async with self._lock:
            return await self._ask(tool_name, tool_input)

    async def _label(self, tool_name, mcp_status):
        """The tool's label from its connector, or None if it has none.

        Asked of the CLI again for any tool not yet known: a connector that
        was still starting at the last asking has its tools by now."""
        if mcp_status is None or not tool_name.startswith("mcp__"):
            return None
        if tool_name not in self._labels:
            status = await mcp_status()
            if status:
                self._labels.update(policy.tool_labels(status))
        return self._labels.get(tool_name)

    def answer_heard(self, text):
        """Something the user said. True if it answered a waiting question,
        False if it is an ordinary prompt."""
        question = self._pending
        if question is None:
            return False
        self._resolve(question, policy.parse_answer(text), text)
        return True

    def stand_down(self):
        """The user said "stop": a waiting question is answered no, and
        nothing is said about it, whether the no or the turn being stopped
        reaches it first. Safe from any thread."""
        question = self._pending
        if question is None:
            return
        question.stood_down = True
        self._resolve(question, policy.NO, None)

    # ---- asking -------------------------------------------------------------

    async def _ask(self, tool_name, tool_input):
        loop = asyncio.get_running_loop()
        question = _Question(tool_name, loop, loop.create_future())
        hotkeys = Hotkeys(
            lambda action: self._on_key(question, action),
            bindings=KEYS, key_names=KEY_NAMES,
            purpose="Approvals can still be answered by voice.")
        # Off the loop: start waits for the hotkey thread to register.
        starting = loop.run_in_executor(None, hotkeys.start)
        try:
            await asyncio.shield(starting)
            keys = True
        except HotkeyError as exc:
            log(f"approval keys unavailable: {exc}", name="voice")
            keys = False
        except asyncio.CancelledError:
            # Withdrawn while registering. Cancelling cannot stop the
            # executor thread, so the keys are released once it has
            # registered them, or they stay held machine-wide.
            starting.add_done_callback(functools.partial(_release, hotkeys))
            raise
        asked = policy.question(tool_name, tool_input)
        log(f"approval: asked {tool_name}: {voice_log.words(asked)}",
            name="voice")
        self._pending = question
        self._quiet_since = time.monotonic()
        try:
            sounds.play_full("approval")
            if not self._explained:
                self._explained = True
                asked_first = f"{asked} {self._how_to_answer(keys)}"
            else:
                asked_first = asked
            self._say(asked_first)
            answer, words = await self._wait(question.future, asked)
        except asyncio.CancelledError:
            # The turn was stopped, or the request answered on the phone.
            log(f"approval: {tool_name} withdrawn", name="voice")
            if not question.stood_down:
                self._silence()
                self._say("That request was withdrawn.")
            raise
        finally:
            self._pending = None
            hotkeys.stop()
        if answer == UNANSWERED:
            log(f"approval: {tool_name} unanswered", name="voice")
        else:
            log(f"approval: {tool_name} answered {answer}"
                + (f" from {voice_log.words(words)}" if words is not None
                   else " by key"),
                name="voice")
        if answer == policy.ALWAYS:
            if tool_name in policy.COMMANDS:
                self._trust_commands()
                self._say("I won't ask about commands again in this "
                          "conversation. Risky ones are still checked.")
                return True
            self._say("I won't ask about that again in this conversation.")
            return ALLOW_FOR_CONVERSATION
        if answer == policy.YES:
            return True
        if answer == UNANSWERED:
            self._say("No answer, so I've cancelled it.")
            return UNANSWERED_REASON
        return policy.denial(words) if words else False

    async def _wait(self, future, asked):
        reminded = False
        while True:
            due = GIVE_UP_S if reminded else FIRST_REMINDER_S
            if self._mic_open or self._speaking():
                self._quiet_since = time.monotonic()
                timeout = BUSY_POLL_S
            else:
                quiet = time.monotonic() - self._quiet_since
                if quiet >= due:
                    if reminded:
                        return UNANSWERED, None
                    sounds.play_full("approval")
                    self._say(f"Still waiting for you. {asked} If there's "
                              "no answer, I'll cancel it.")
                    self._quiet_since = time.monotonic()
                    reminded = True
                    continue
                timeout = due - quiet
            done, _pending = await asyncio.wait({future}, timeout=timeout)
            if done:
                return future.result()

    def _how_to_answer(self, keys):
        if self.hands_free:
            say = "Say yes"
        else:
            press = voice_keys.saved().press()
            say = f"{press[0].upper()}{press[1:]} and say yes"
        text = (f"{say}, no, or always, which means yes to this for the rest "
                "of the conversation.")
        if keys:
            text += (f" Or press {KEY_NAMES[policy.YES]} for yes, N for no, "
                     "or A for always.")
        return text

    # ---- answers, from other threads ---------------------------------------

    def _on_key(self, question, action):
        # The hotkey thread. Acknowledged at once, and whatever is being said
        # is cut off: the question has been answered.
        sounds.play_full("voice_stop")
        self._silence()
        self._resolve(question, action, None)

    @staticmethod
    def _resolve(question, answer, words):
        question.loop.call_soon_threadsafe(
            _settle, question.future, (answer, words))
