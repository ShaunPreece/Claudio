"""The tools Claude drives with.

Narration and the confirmation gate are in CODE rather than the system prompt,
because a rule in a prompt is the model's to follow on any given turn, and this
one governs whether the user's mouse moves without warning. Every acting tool
goes through `Run.act` or `Run.do`, so the announcement and the gate happen
before the channel is reached, whatever the model decides.

EVERY ACTING TOOL TAKES A SPOKEN DESCRIPTION, said out loud exactly as written.
It is the user's only account of what is about to happen, so it names the
control in human terms rather than restating coordinates.

The vocabulary is channel-agnostic: a native app reaches Claude in the same form
as a web page.

A TOOL CALL MAY BLOCK FOR MINUTES WHILE THE USER DECIDES, which is what lets the
gate wait for a keypress rather than polling. Measured against Claude Code
2.1.x: a 300 second tool call returns normally, and the SDK's only timeout is 60
seconds for STARTING a server. Other agent frameworks do cancel long tool calls,
so this is a property of this CLI rather than of MCP;
`DevTools/selfdrive_tool_timeout_check.py` re-measures it. Each blocking call
runs in a worker thread, so the asyncio loop stays free to carry the abort.
"""

import asyncio
import base64
import dataclasses
import functools
import time
from typing import Annotated, get_args

from claude_agent_sdk import create_sdk_mcp_server, tool

import crash_log
import sounds
from applog import log as _log
from system_names import APP_LIST, MENU_BAR_KEY, SAVE_CHORD, TRAY
from tool_result import tool_result

from . import approval, choices, guide, names, reports, system, waiting
from .applies import Needs
from .channel import (
    MOST_PRESSES,
    SCOPES,
    ChannelError,
    tray_listing,
)
from .narrator import CUE_SHUTTER, Aborted


SERVER_NAME = "selfdrive"

# Claudio never drives or photographs itself, so its own windows are
# left out of every listing and an empty one means nothing else is up.
_NOTHING_OPEN = (
    "No application but Claudio has a window open, and Claudio never "
    "drives or photographs its own. Open what the user means with "
    "open_app or open_url, or ask them what it is called."
)

# Appended to the system prompt of every conversation that has the driving
# tools. Here rather than only in start_drive's description, because the tools
# are deferred: Claude sees their names alone until it has already chosen one.
CONVERSATION_PROMPT = (
    "\n\nSELF DRIVE\n"
    "The selfdrive tools operate other apps and websites for the user, who "
    "uses a screen reader.\n"
    "- Start a drive (start_drive) only to act INSIDE an app or a web page: "
    "pressing, typing, choosing, filling in, or checking how it behaves. A "
    "drive takes the user's keyboard and narrates every step in its own voice, "
    "which is what they need while another window is in front.\n"
    "- No drive just to open something or look at the screen. open_app and "
    "open_url open an app or a page and hand it to the user, and see_window "
    "photographs a window to describe it: all three work without a drive, "
    "and the reply says what happened. If the user then wants something done "
    "inside what was opened, that is when to start a drive.\n"
    "- Never operate another app's interface with scripts of your own (UI "
    "Automation, simulated keys or clicks): they are silent, and the user "
    "cannot see what they did.\n"
    "- A question about Self Drive itself (what it is, how to start, pause or "
    "stop a drive, its modes and keys) is answered from help, which returns "
    "the user guide's section on it."
)


class NotDriving(RuntimeError):
    """A driving tool was reached with no drive under way. Distinct from a step
    that failed: nothing was attempted and nothing is wrong with the target."""


class Pending:
    """Stands in for the Run that the conversation-mode tools act through.

    An MCP server is fixed when its engine is built, long before any drive is
    asked for. So the tools are registered from the start and reach the run
    through this, which refuses until `start_drive` has started one.
    Withholding the tools instead would mean rebuilding the engine to turn Self
    Drive on, and rebuilding the engine ends the conversation.
    """

    def __init__(self, driver):
        self._driver = driver

    @property
    def driver(self):
        return self._driver

    def outside(self):
        """A channel for a tool that works with no drive under way, or None
        while a drive is under way and the call belongs to it."""
        if self._driver.run is not None:
            return None
        return self._driver.new_channel()

    def __getattr__(self, name):
        run = self._driver.run
        if run is None:
            raise NotDriving(
                "No drive is under way. Call start_drive with the task first, "
                "and say what you are about to do while you are at it."
            )
        return getattr(run, name)


# Said to Claude by every tool once the run has been stopped. `Aborted` raised
# out of a tool reaches Claude as an exception and reads like a crash, and a
# model that thinks its tooling broke tries again.
_STOPPED = "The user stopped the run. Do not try anything else."


async def _through(run, label, call, description, *args):
    """Put a step through the run, and turn a stopped run into an answer."""
    try:
        step = await asyncio.to_thread(call, description, *args)
    except Aborted:
        return {"outcome": "stopped", "detail": _STOPPED}
    step["user_says"] = run.take_pending_message()
    took = step.get("took")
    timing = f" in {took:.2f}s" if took is not None else ""
    # What Claude is told, which an announcement changes, not the channel's
    # own verdict.
    _log(f"{label} {step.get('outcome')}{timing}: {description!r} -> "
         f"{reports.outcome(step, bool(step.get('heard')))!r}")
    return step


async def _gated(run, description, perform, needs=None):
    """An action the gate may put to the user. The irreversible flag is set
    here rather than per tool, so a new acting tool cannot be added without
    it. `needs` is what the step depends on (`applies.Needs`)."""
    return await _through(run, "step", run.act, description, perform,
                          approval.is_irreversible(description), needs)


async def _free(run, description, perform, guard=True, needs=None):
    """Announce and perform, with no approval asked for. See `Run.do`.
    `needs` is taken so either can be passed as `through`, and unused: a
    step nobody is asked about has no question to outlast."""
    return await _through(run, "free", run.do, description, perform, guard)


class _Stopped(Exception):
    """A read that was not done because the run had been stopped. An exception
    so a read cannot forget to check: `_answered` turns it into `_STOPPED`."""


async def _read(fn, *args):
    """Run `fn` off the loop, answering as stopped if the run is stopped."""
    try:
        return await asyncio.to_thread(fn, *args)
    except Aborted:
        raise _Stopped()


def _said(run):
    """Anything the user typed during a take-over, to go in front of a reading.

    A take-over can happen while Claude is between tool calls, so whatever it
    calls next has to carry the instruction, and a reading is the likeliest.
    """
    said = run.take_pending_message()
    if not said:
        return ""
    return reports.took_over(said, "Do what they asked, and do not repeat anything "
                            "they may already have done.\n\n")


def _in_front(channel):
    """Where the user's keys go right now, Claudio's own windows included:
    the listing leaves those out, so without this a Self Drive dialog in
    front reads as the first window listed being there."""
    name = channel.front_name()
    if not name:
        return ""
    focus = channel.focus_in_front()
    return (f"In front now: {name}, with the keyboard on {focus}." if focus
            else f"In front now: {name}.")


def _news(run):
    """Everything since the last tool result, to go in front of a reading:
    what the user typed during a take-over, and what the target announced."""
    heard = reports.announced(run.heard(), "Since your last step")
    return _said(run) + (heard + "\n\n" if heard else "")


# What can be waited for, shared by wait_for and the `until` of the acting
# tools. Every field is optional.
_CONDITION_PROPERTIES = {
    "text": {
        "type": "string",
        "description":
            "Words to wait for, ignoring case. A short distinctive part is "
            "safer than a whole sentence.",
    },
    "gone": {
        "type": "boolean",
        "description":
            "With text: wait for the text to DISAPPEAR, such as 'Loading' or "
            "'Refreshing'.",
    },
    "changes": {
        "type": "boolean",
        "description":
            "With text: wait for the line containing it to read differently "
            "from how it reads now. Give words that stay the same, such as "
            "the start of a status line.",
    },
    "focus": {
        "type": "boolean",
        "description": "Wait for keyboard focus to move to another control.",
    },
    "number": {
        "type": "integer",
        "description":
            "A number from look: wait for that control to read differently "
            "from how it reads now.",
    },
    "seconds": {
        "type": "number",
        "description":
            f"The longest to wait. Defaults to {waiting.DEFAULT_SECONDS}, at "
            f"most {waiting.LONGEST_SECONDS}.",
    },
}


def _schema(properties, required=()):
    """A full JSON schema for a tool's arguments.

    The SDK's {name: type} shorthand makes every key required, and several of
    these are meant to be left out.

    NOTHING BUT THESE KEYS IS ACCEPTED. An unknown one is dropped in silence,
    so a model that invents a name for an option it half remembers, `unattended:
    true` where the key is `mode`, gets a call that reads as having worked and
    drives on believing the opposite of what it asked for. Refused, it is told
    at the first attempt.
    """
    return {"type": "object", "properties": properties,
            "required": list(required), "additionalProperties": False}


_JSON_TYPES = {str: "string", int: "integer", float: "number",
               bool: "boolean"}


def _all_of(shorthand):
    """A `_schema` from the SDK's {name: Annotated[type, description]} form,
    with every key required, which is what that form means. Only the schema is
    built here; the form stays as the readable way to write a tool whose
    arguments are all needed."""
    properties = {}
    for name, hint in shorthand.items():
        kind, description = get_args(hint)
        properties[name] = {"type": _JSON_TYPES[kind],
                            "description": description}
    return _schema(properties, shorthand)


# The acting tools' optional wait, started the instant the action is done.
_UNTIL = {
    "type": "object",
    "properties": _CONDITION_PROPERTIES,
    "additionalProperties": False,
    "description":
        "What to wait for once this is done, with the same fields as "
        "wait_for. GIVE IT WHENEVER THE STEP SHOULD MAKE THE APP DO SOMETHING: "
        "a refresh, a send, a save, a load, a dialog opening. The watch is "
        "armed before the action is sent, so even an instant answer is "
        "caught; a separate wait_for starts after your next turn, by which "
        "time a quick refresh is long over. END THE STEP'S DESCRIPTION WITH "
        "WHAT IT WAITS FOR, IN PLAIN WORDS: 'press F5, and wait for the "
        "refresh to finish', never the words being searched for, which mean "
        "nothing heard on their own.",
}


def _with_until(required, optional=None):
    """A `_schema` whose `required` and `optional` map each name to its
    (JSON type, description), with `until` always optional."""
    def prop(kind, text):
        return {"type": kind, "description": text}
    properties = {name: prop(*spec) for name, spec in required.items()}
    properties.update({name: prop(*spec)
                       for name, spec in (optional or {}).items()})
    properties["until"] = _UNTIL
    return _schema(properties, required)


class _Refused(Exception):
    """A wait asked for in a way that cannot be watched. Said to Claude as
    is, and nothing is done."""


def _condition(spec, target, channel, pressed=None):
    """The condition and the time limit a wait asks for. Raises `_Refused`.
    `pressed` is the (control type, name) of a control the action presses."""
    text = (spec.get("text") or "").strip()
    number = spec.get("number")
    if sum((bool(text), number is not None, bool(spec.get("focus")))) > 1:
        raise _Refused("Give one of text, number or focus.")
    if (spec.get("gone") or spec.get("changes")) and not text:
        raise _Refused("gone and changes need text to go with them.")
    if spec.get("gone") and spec.get("changes"):
        raise _Refused("Give gone or changes, not both.")
    seconds = min(max(float(spec.get("seconds") or waiting.DEFAULT_SECONDS),
                      1.0), waiting.LONGEST_SECONDS)
    lines = lambda containing: channel.lines(target, containing)
    if text and spec.get("changes"):
        return waiting.LineChanged(lines, text), seconds
    if text:
        return waiting.TextShown(lines, text,
                                 gone=bool(spec.get("gone"))), seconds
    if number is not None:
        return waiting.ControlChanged(
            lambda: channel.read(target, int(number)), int(number)), seconds
    if spec.get("focus"):
        return waiting.FocusMoved(lambda: channel.focus_now(target),
                                  pressed), seconds
    return waiting.AnythingChanged(
        lines, lambda: channel.focus_now(target), pressed), seconds


def _windows_opened(channel, target):
    """A function giving the titles of windows the target's process has opened
    since this was called."""
    windows = channel.windows_of(target)
    return lambda: [title for hwnd, title in channel.windows_of(target).items()
                    if hwnd not in windows]


def build_tools(run):
    """Every driving tool, bound to one run. A list rather than a server so a
    check can call them; see `build_server`."""

    def on_target(handler):
        """Refuse until a target is chosen, otherwise pass it in."""
        @functools.wraps(handler)
        async def checked(args):
            target = run.target
            if target is None:
                return tool_result(
                    "No target has been chosen yet. Call list_targets, then "
                    "choose_target, before acting.", is_error=True
                )
            gone = await asyncio.to_thread(run.target_closed)
            if gone:
                return tool_result(
                    f"The window {gone} has closed, and the user has been "
                    f"told. A window opened again is a new one: call "
                    f"list_targets and choose_target to drive it.",
                    is_error=True)
            return await handler(args, target)
        return checked

    def outside():
        """The channel for a tool called with no drive under way, or None when
        the call belongs to a run.

        Only list_targets, open_app, open_url and see_window ask for it. None
        of them acts inside an app: they open one and hand it over, or read
        the screen. A drive for these takes the user's keyboard and speaks in
        a second voice to say what the reply says anyway. Inside a drive they
        stay part of it and are narrated like any other step."""
        return run.outside() if isinstance(run, Pending) else None

    async def enquire(channel, fn, *args):
        """A read-only enquiry: straight to a thread with no drive, otherwise
        through the run, which refuses it once stopped."""
        if channel is not None:
            return await asyncio.to_thread(fn, *args)
        return await _read(run.look, fn, *args)

    async def open_with(channel, description, perform, then):
        """Open something, through the run during a drive, or straight away
        with nothing said when there is none: the reply says it instead.
        `then` is what a drive is told to do next, once the opening is done:
        after a refusal or a take over, the report says what to do instead."""
        if channel is None:
            step = await _free(run, description, perform, guard=False)
            if step.get("outcome") != "done":
                return tool_result(reports.report(step))
            run.opened()
            if step.get("target"):
                then = (f"Target is now {step['target']}, so there is no need "
                        f"to choose it. Look before pressing any key.")
            return tool_result(f"{reports.report(step)} {then}".strip())
        result = await asyncio.to_thread(perform)
        if result.landed:
            answer = f"Done ({result.detail})."
        elif result.landed is None:
            answer = (f"Sent, but there is no sign it worked "
                      f"({result.detail}).")
        else:
            answer = f"It did not open ({result.detail})."
        return tool_result(
            f"{answer} No drive is under way, so nothing was said aloud: tell "
            f"the user in your reply. Start a drive only if they want "
            f"something done inside it.")

    def stop_if_stopped():
        if run.aborted():
            raise Aborted("The user stopped the run.")

    async def _acting(args, target, through, perform, pressed=None,
                      needs=None):
        """Put an action through the gate, then, if it asked for one, its
        `until` wait.

        THE WATCH IS PART OF THE ACTION, so it starts the instant the action
        lands rather than a model round trip later: a two second refresh is
        over before a separate wait_for could begin. The baseline is read
        after approval and just before the action, so it is fresh however
        long the user took to answer, and a change during the action itself
        is not missed.
        """
        until = args.get("until") or None
        if not until:
            return tool_result(reports.report(await through(
                run, args["description"], perform, needs=needs)))
        channel = run.channel
        try:
            condition, seconds = _condition(until, target, channel, pressed)
        except _Refused as exc:
            return tool_result(f"Nothing was done. {exc}", is_error=True)
        outcome = {}

        def act_then_watch():
            condition.start()
            opened = _windows_opened(channel, target)
            began = time.monotonic()
            result = perform()
            if result.opened is not None:
                # The target has moved to a window the action opened, and
                # the condition still reads the old one, which may have
                # closed. The new window is the answer the wait was for.
                outcome["moved"] = True
                return result
            outcome["waited"] = waiting.watch(
                condition, run.heard, opened, seconds, stop_if_stopped,
                began=began, paused=run.paused, wait_out=run.wait_out_pause)
            return result

        step = await through(run, reports.with_wait(args["description"], until),
                             act_then_watch, needs=needs)
        if outcome.get("moved"):
            return tool_result(reports.report(step, answered=True))
        waited = outcome.get("waited")
        if waited is None:
            # Not performed: skipped, refused or taken over.
            return tool_result(reports.report(step))
        report = reports.report(step, answered=bool(waited.found))
        answer = reports.waited(waited, condition, "after it was sent")
        if waited.found and waited.found.rstrip(".") in report:
            # A focus wait starts before the key, so the key's own focus move
            # meets it, and the step has already said where focus went.
            answer = ""
        elif waited.found:
            answer = "Then, " + answer
        heard = reports.announced(waited.heard, "While it happened or after")
        return tool_result(" ".join(part for part in (report, answer, heard) if part))

    @tool(
        "list_targets",
        "List the windows that can be driven, each with the app it belongs to, "
        "the one in front first. Read-only, it touches nothing, and it works "
        "with no drive under way.",
        _schema({}),
    )
    async def list_targets(args):
        channel = outside()
        acting = channel if channel is not None else run.channel
        targets = await enquire(channel, acting.list_targets)
        icons = await enquire(channel, acting.list_tray)
        if channel is None:
            run.windows_listed()
        lines = ([t.listing() for t in targets] if targets
                 else [_NOTHING_OPEN])
        if icons:
            lines.append(tray_listing(icons))
        front = await enquire(channel, _in_front, acting)
        if front:
            lines.append(front)
        news = _news(run) if channel is None else ""
        return tool_result(news + "\n".join(lines))

    @tool(
        "open_app",
        f"Start an application, or open the window of one with an icon in "
        f"{TRAY}, by the name the user would say. Works with no drive under "
        f"way: to open an app and hand it to the user, call this alone. In a "
        f"drive, use it when the task names an app and list_targets shows no "
        f"window for it; the window it opens becomes the target. An app with "
        f"an icon in {TRAY} is opened by pressing "
        f"that icon, with no need to open {TRAY} itself. Do NOT drive "
        f"{APP_LIST} or {TRAY} with keystrokes to do this: the name the user "
        f"says rarely matches the shortcut exactly, and this matches it "
        f"properly.",
        _all_of({
            "name": Annotated[str, "What the user called it, e.g. 'Rode Control'."],
            "description": Annotated[
                str, "Said aloud before it happens during a drive, e.g. 'open "
                     "the RODECaster app'."
            ],
        }),
    )
    async def open_app(args):
        channel = outside()
        acting = channel if channel is not None else run.channel
        found = await enquire(channel, system.find_app, args["name"])
        icons = await enquire(channel, acting.list_tray)
        if not found:
            # Not in the Start menu, but perhaps running anyway.
            icon = names.icon_for(args["name"], icons)
            if icon:
                return await _open_from_tray(channel, acting, icon,
                                             args["description"])
            return tool_result(
                f"Nothing called {args['name']} is installed, as far as "
                f"{APP_LIST} knows. Ask the user what it is called.",
                is_error=True,
            )
        # Two close matches are a question, not a coin toss.
        close = [label for label, _path, score in found
                 if score >= found[0][2] * 0.85]
        if len(close) > 1:
            matches = ", ".join(close)
            return tool_result(
                f"More than one thing matches {args['name']}: {matches}. Tell "
                f"the user which you think it is, ask them to confirm, and "
                f"call this again with the exact name."
            )
        label, path, _score = found[0]
        # RUNNING IN THE TRAY: its icon, not a second launch, which a
        # single-instance app may answer by showing nothing at all.
        icon = await enquire(channel, acting.tray_icon_of, label, path)
        if icon:
            return await _open_from_tray(channel, acting, icon,
                                         args["description"])
        # Announced, not gated. Opening the app the task named is the task.
        return await open_with(channel, args["description"],
                               lambda: acting.launch(path), f"(started {label})")

    async def _open_from_tray(channel, acting, icon, description):
        return await open_with(
            channel, description, lambda: acting.open_from_tray(icon),
            "Call list_targets to find its window, then choose_target.")

    @tool(
        "open_url",
        "Open a web address in the user's own default browser. Works with no "
        "drive under way: to open a page and hand it to the user, call this "
        "alone. ALWAYS use this for a web page rather than driving a browser "
        "by hand: it needs no browser window, no address bar, no typing and no "
        "Enter, and it opens the browser they actually use. In a drive, the "
        "browser window it opens becomes the target.",
        _all_of({
            "url": Annotated[str, "The address, e.g. 'https://example.com'."],
            "description": Annotated[
                str,
                "Said aloud before it happens during a drive, naming the SITE "
                "rather than the address, e.g. 'open the Double Tap website'. "
                "A URL read out character by character tells the user very "
                "little.",
            ],
        }),
    )
    async def open_url(args):
        url = (args.get("url") or "").strip()
        if not url:
            return tool_result("No address was given.", is_error=True)
        if "://" not in url:
            # Left to the shell, a bare hostname can open a FILE of that name.
            url = f"https://{url}"
        if not names.is_web_address(url):
            return tool_result(
                "Only a web page can be opened this way, at an address "
                "starting http or https. To start a program, use open_app.",
                is_error=True)
        channel = outside()
        acting = channel if channel is not None else run.channel
        # Not through `_read`: this reads the registry, not the user's screen.
        browser = await asyncio.to_thread(system.default_browser)
        where = f" in {browser}" if browser else ""
        return await open_with(
            channel, f"{args['description']}{where}",
            lambda: acting.launch_url(url),
            "Call list_targets to find the window, then choose_target, before "
            "reading the page.")

    @tool(
        "choose_target",
        "Choose the window to drive and bring it to the front. Announced but "
        "NOT put to the user for approval: opening the app they named is the "
        "task, not a decision, so do it without hesitating.",
        _all_of({
            "key": Annotated[str, "The key from list_targets."],
            "description": Annotated[
                str,
                "Said aloud, as an instruction: 'bring Rode Control to the "
                "front'. NOT 'bringing': it is read out with 'I will' in front "
                "of it, and 'I will bringing' is what that produces.",
            ],
        }),
    )
    async def choose_target(args):
        targets = await _read(run.look, run.channel.list_targets)
        chosen = next((t for t in targets if t.key == str(args["key"])), None)
        if chosen is None:
            return tool_result(
                "That window is no longer there. Call list_targets again.",
                is_error=True,
            )
        step = await _read(run.open_target, chosen, args["description"])
        said = reports.report(step)
        if step.get("outcome") == "done":
            said += f" Target is now {chosen.name}."
            # Said unasked: an app can come forward with focus somewhere other
            # than where its last user left it, such as its menu bar, and a
            # key sent before a look then lands there.
            focus = await _read(run.look, run.channel.focus_now, chosen)
            said += (f" Keyboard focus is on {focus.describe()}." if focus
                     else " Where keyboard focus is could not be told, so "
                          "look before pressing any key.")
        return tool_result(said)

    @tool(
        "look",
        "Describe what is on the target right now. Read-only, so it is never "
        "gated: use it freely, and use it again after anything that did not "
        "report a clear effect. Each control comes with its shortcut key, help "
        "text and id where it has them, the one with focus is marked, and a "
        "focused edit box or document says which line the caret is on. "
        "Documents are listed too, such as a text editor or a web page: that "
        "is where typing goes. A window with a long list in it runs to "
        "hundreds of controls, so narrow it: containing for the controls "
        "whose words you know, within for the ones in the dialog in front or "
        "around where focus is.",
        _schema({
            "containing": {
                "type": "string",
                "description":
                    "Only the controls whose name, role, state, help "
                    "text, id or shortcut has these words in it, "
                    "ignoring case. They keep the numbers they have in "
                    "the whole window.",
            },
            "within": {
                "type": "string",
                "enum": list(SCOPES),
                "description":
                    "Only the controls in one part of the window: "
                    "'dialog' for the dialog in front, 'focus' for the "
                    "dialog, list or group holding keyboard focus. For "
                    "working in a dialog or a form over a long window, "
                    "whose controls would otherwise bury it. They keep "
                    "the numbers they have in the whole window, and it "
                    "combines with containing.",
            },
        }),
    )
    @on_target
    async def look(args, target):
        reading = await _read(run.look, lambda: run.channel.describe(
            target, args.get("containing") or None,
            args.get("within") or None))
        run.looked(empty=reading.empty)
        return tool_result(_news(run) + reading.text)

    @tool(
        "read",
        "Read the WORDS on the target: the text look leaves out, such as a "
        "status line, an error message or a result. Read-only and never gated. "
        "With no number it reads the whole window in order, controls included; "
        "with a number from look it gives everything that one control holds, "
        "in full. A control's name can be a label for text it hides, a status "
        "line named 'Status' for instance, and this reads the text.",
        _schema({
            "number": {
                "type": "integer",
                "description":
                    "A number from look, to read that one control in "
                    "full. Leave it out to read the whole window.",
            },
            "containing": {
                "type": "string",
                "description":
                    "Only the lines with these words in them, ignoring "
                    "case. For a long page, or to check one message.",
            },
        }),
    )
    @on_target
    async def read(args, target):
        number = args.get("number")
        text = await _read(run.look, lambda: run.channel.read(
            target, None if number is None else int(number),
            args.get("containing") or None))
        run.looked()
        return tool_result(_news(run) + text)

    @tool(
        "wait_for",
        "Wait until the target does something, instead of calling look or read "
        "over and over. Give text to wait for a line containing it (an error, "
        "a result), with gone to wait for it to disappear instead, or with "
        "changes to wait for the line containing it to read differently (a "
        "status line whose counts change, given words that stay put). "
        "Give a number from look to wait for that control to change. Give "
        "focus to wait for keyboard focus to move, which is how some apps say "
        "a refresh or a load has finished. Give none of these to wait for any "
        "change at all: the window's words, focus moving, an announcement, or "
        "a new window. NOT for the answer to a step you are about to take: "
        "give that step an until, which watches from the instant it lands. "
        "This is for a step already taken, one that reported no observable "
        "effect or whose answer is still to come, such as a slow sign-in. "
        "It returns the "
        "moment the thing happens, or when the time runs out, and it also "
        "stops early if the app opens a new window, since what you are "
        "waiting for may be in it. Changes nothing, so it is not put to the "
        "user.",
        _schema({
            "description": {
                "type": "string",
                "description":
                    "Said aloud before the wait, as an instruction: 'wait "
                    "for Hydra to finish refreshing'. It is read out with "
                    "'I will' in front of it.",
            },
            **_CONDITION_PROPERTIES,
        }, ["description"]),
    )
    @on_target
    async def wait_for(args, target):
        channel = run.channel
        try:
            condition, seconds = _condition(args, target, channel)
        except _Refused as exc:
            return tool_result(str(exc), is_error=True)
        # Announced before the wait began are the last step's, not this one's,
        # though they may be what this wait is for.
        earlier = run.heard()
        before = reports.announced(earlier, "Before the wait")
        found = waiting.already(condition, earlier)
        if found:
            # Not through `run.wait`, which would say a wait is starting.
            if run.aborted():
                raise _Stopped()
            return tool_result(_said(run) + f"{before} That is what you were "
                         f"waiting for ({found}), so there was no wait.")
        # A WINDOW ALREADY OPEN IS NOT A CHANGE, so a wait for any change
        # sits out its time under a question that came up between the last
        # step and this call, the answer it was waiting for.
        if isinstance(condition, waiting.AnythingChanged):
            try:
                front = await asyncio.to_thread(channel.window_in_front, target)
            except ChannelError:
                front = None
            if front:
                return tool_result(_said(run) + f"{before} The app already has a "
                             f"window open in front: '{front}', so there was "
                             f"no wait. Look at it before anything else.")
        opened = _windows_opened(channel, target)

        def watch(stop):
            return waiting.watch(condition, run.heard, opened, seconds, stop,
                                 paused=run.paused,
                                 wait_out=run.wait_out_pause)

        try:
            waited = await asyncio.to_thread(run.wait, args["description"], watch)
        except Aborted:
            raise _Stopped()
        answer = reports.waited(waited, condition, "after the wait began")
        heard = reports.announced(waited.heard, "While waiting")
        return tool_result(_said(run) + " ".join(
            part for part in (before, answer, heard) if part))

    @tool(
        "see",
        "Look at the target as a PICTURE, when look cannot tell you what is "
        "there. Some applications draw their own controls and report almost "
        "nothing to look: no names, and no positions either. This is the "
        "answer to that, and it is the only way to find something look does "
        "not list. Every control the app gives a position for is outlined "
        "with its number, which is how to tell what a control look lists "
        "with no name is. It is slower than look, and it sends a picture of "
        "the user's window, so reach for look first every time.",
        _schema({}),
    )
    @on_target
    async def see(args, target):
        shot = await _read(run.see, lambda: run.channel.see(target), target.name)
        run.looked()
        return {"content": [
            {"type": "image",
             "data": base64.b64encode(shot.png).decode("ascii"),
             "mimeType": "image/png"},
            {"type": "text", "text": (
                f"{_news(run)}{shot.legend(target.name)} For anything not "
                f"outlined, if you can work out WHAT it is from this, click it "
                f"by its coordinates and name it in the description. If you "
                f"cannot name it, say what you can see and stop: clicking "
                f"something you cannot describe gives the user nothing to "
                f"approve."
            )},
        ]}

    @tool(
        "activate",
        "Operate a control by the number look gave it. THE FIRST CHOICE for "
        "anything with a name, and it does far more than press buttons: it "
        "chooses an option in a list, ticks a checkbox, presses a button, and "
        "opens or closes a dropdown or a group. It needs no coordinates, no "
        "focus and no keystroke, so it cannot be swallowed by a screen reader's "
        "reading mode, cannot land in the wrong window, and behaves the same "
        "whichever reader the user runs. TO USE A DROPDOWN: activate the "
        "dropdown to open it, look again to see the options, then activate the "
        "one you want. Its options are usually not in the reading until it is "
        "open, and an arrow key will not change it. If it is still open once "
        "the option is chosen, activate the dropdown again to close it.",
        _with_until({
            "number": ("integer", "The number from look."),
            "description": (
                "string",
                "Said aloud before it happens, NAMING the control: 'press the "
                "Play video button'. Never a number or a coordinate, which mean "
                "nothing to somebody who cannot see the screen."),
        }),
    )
    @on_target
    async def activate(args, target):
        number = int(args["number"])
        return await _acting(
            args, target, _gated,
            lambda: run.channel.activate(target, number),
            run.channel.numbered(target, number))

    @tool(
        "set_field",
        "Put text into a numbered field without typing it. Preferred over "
        "type_text: nothing is injected, so the user's screen reader does not "
        "read it back one character at a time. FOR TEXT BOXES ONLY. It writes "
        "the value without telling the application anything changed, so on a "
        "dropdown it can report success while the page carries on as before: "
        "use activate to choose from a list.",
        _all_of({
            "number": Annotated[int, "The number from look."],
            "text": Annotated[str, "The text to put in."],
            "description": Annotated[str, "Said aloud before it happens."],
        }),
    )
    @on_target
    async def set_field(args, target):
        step = await _gated(
            run,
            args["description"],
            lambda: run.channel.set_field(
                target, int(args["number"]), args["text"]
            ),
        )
        return tool_result(reports.report(step))

    @tool(
        "your_turn",
        "Hand the user ONE field to fill in themselves, and carry on once "
        "they have: a password, a security code, a card number, or anything "
        "they should type rather than you. Focus goes to the field and they "
        "hear 'Your turn' and the field; their keys go into it without "
        "pausing the drive. It returns when they move focus out of the "
        "field, by Tab, Enter or a click, with no time limit, and says where "
        "focus went and what the field now holds, except a password field, "
        "which is never read. For a run of such fields, call it once for "
        "each. Never ask for these in chat.",
        _all_of({
            "number": Annotated[int, "The field's number from look."],
            "field": Annotated[
                str, "Said after 'Your turn', and often all the user hears "
                     "about the field: an unlabelled field reads to their "
                     "screen reader as just 'edit'. Name it as the page "
                     "shows it, then add any format, limit or hint you can "
                     "see on screen, in words: 'the expiry date, as month "
                     "and year like 08 slash 27', 'the password, 8 to 20 "
                     "characters with a number'. Spell symbols out. Leave "
                     "out how to finish: 'Tab away when done' is added. "
                     "Handing a field back, start with what was wrong: 'the "
                     "security code again, it needs 3 digits and has 1'."],
        }),
    )
    @on_target
    async def your_turn(args, target):
        step = await _through(run, "turn", run.your_turn, args["field"],
                              int(args["number"]))
        report = reports.report(step)
        contents = step.get("contents")
        if not contents:
            return tool_result(report)
        # Here rather than in the description: this is the moment the
        # decision is made, and a model that has just been told the turn
        # is over tends to carry on past a field that does not fit.
        return tool_result(
            f"{report}\n{contents}\nCheck this against what the field asks "
            f"for, and read the page for any message about it; a password "
            f"is judged by such a message alone, since it is never read. If "
            f"it does not fit, do not carry on or end the drive: hand the "
            f"same field back with your_turn, saying in field what is wrong.")

    @tool(
        "click",
        "Click a control on the target. The LAST resort, after activate and "
        "the keyboard: it is the only action that can land somewhere you did "
        "not mean, and a click cannot be taken back or repeated. Give a number "
        "from look or see to click the middle of that control, for one that "
        "activate does not operate. Otherwise give x and y read off see, for "
        "what look does not list.",
        _with_until({
            "control": (
                "string",
                "WHAT is being clicked, named as it appears on screen, e.g. "
                "'Save' or 'the volume slider'. If you cannot name it, do not "
                "click it: say what you can see and stop."),
            "description": (
                "string",
                "Said aloud before the click, naming the control in human terms, "
                "e.g. 'click the Save button, bottom right'. Never just the "
                "coordinates: they tell a blind user nothing."),
        }, {
            "number": ("integer", "A number from look or see. Give this or x "
                                  "and y, not both."),
            "x": ("integer", "X, in the coordinates see gave you. 0 is the "
                             "left edge of the window's content."),
            "y": ("integer", "Y, in the coordinates see gave you. 0 is the "
                             "top edge of the window's content."),
            "button": ("string", "left, right or middle. Defaults to left."),
            "count": ("integer", "1 for a single click, 2 for a double click. "
                                 "Defaults to 1."),
        }),
    )
    @on_target
    async def click(args, target):
        if approval.is_nameless(args.get("control")):
            return tool_result(
                "Refused, because that click has no control name. The user "
                "cannot see the screen, so 'click at 540, 400' gives them "
                "nothing to approve or refuse. Say what you can see and stop, "
                "or look again until you can name it.",
                is_error=True,
            )
        number = args.get("number")
        has_point = args.get("x") is not None and args.get("y") is not None
        if (number is None) != has_point:
            return tool_result("Nothing was done. Give a number, or x and y, not "
                         "both and not neither.", is_error=True)
        button = args.get("button") or "left"
        count = int(args.get("count") or 1)
        channel = run.channel
        # A point off a picture is followed if the window moves while the
        # question is up; a numbered control's is read afresh anyway.
        needs = (Needs(points=[(int(args["x"]), int(args["y"]))])
                 if number is None else None)

        def perform():
            # The position is read after approval, not when the step is
            # proposed: the user can take minutes to answer.
            x, y = (channel.point_of(target, int(number)) if number is not None
                    else needs.points[0])
            return channel.click(target, x, y, button, count)

        pressed = (channel.numbered(target, int(number)) if number is not None
                   else None)
        return await _acting(args, target, _gated, perform, pressed, needs)

    @tool(
        "drag",
        "Press at one point, move to another and release. The gesture that "
        "assigns, reorders, resizes and sets a slider, and in some "
        "applications there is no other route to any of those: assigning an "
        "action to a Stream Deck key is a drag or nothing. Reach for it only "
        "when look and the keyboard have both failed, take the coordinates "
        "from see, and look afterwards, because nothing about a drag can tell "
        "you whether it landed. BOTH ENDS MUST BE INSIDE THE TARGET WINDOW: "
        "dragging a file in from the desktop or a file manager is not "
        "something this can do, so use the application's own Open or Import "
        "instead. Dragging one element onto another INSIDE a web page often "
        "does nothing, because a page's own drag and drop ignores injected "
        "input; if it reports no effect, look for another route rather than "
        "trying again.",
        _all_of({
            "from_x": Annotated[int, "X of the point to press, in the "
                                     "coordinates see gave you."],
            "from_y": Annotated[int, "Y of the point to press."],
            "to_x": Annotated[int, "X of the point to release over."],
            "to_y": Annotated[int, "Y of the point to release over."],
            "what": Annotated[
                str,
                "WHAT is being picked up, named as it appears on screen, e.g. "
                "'the Twitch Live action'. If you cannot name it, do not drag "
                "it: say what you can see and stop.",
            ],
            "onto": Annotated[
                str,
                "WHERE it is going, named the same way, e.g. 'key 3 on the top "
                "row'. Name the destination even when it is a position rather "
                "than a control: 'the far right of the volume slider'.",
            ],
            "description": Annotated[
                str,
                "Said aloud before it happens, naming BOTH ends: 'drag the "
                "Twitch Live action onto key 3, top row'. The user can see "
                "neither end, so a description naming only one of them is half "
                "a warning.",
            ],
        }),
    )
    @on_target
    async def drag(args, target):
        for label, name in (("what is being dragged", args.get("what")),
                            ("where it is going", args.get("onto"))):
            if approval.is_nameless(name):
                return tool_result(
                    f"Refused, because that drag does not name {label}. The "
                    f"user cannot see the screen, so a pair of coordinates "
                    f"gives them nothing to approve or refuse. Look again "
                    f"until you can name both ends, or say what you can see "
                    f"and stop.",
                    is_error=True,
                )
        needs = Needs(points=[(int(args["from_x"]), int(args["from_y"])),
                              (int(args["to_x"]), int(args["to_y"]))])
        step = await _gated(
            run,
            args["description"],
            lambda: run.channel.drag(target, *needs.points[0],
                                     *needs.points[1]),
            needs,
        )
        # SAID EVERY TIME: a drag can only ever answer "cannot tell", and one
        # repeated on a guess moves the thing twice rather than undoing it.
        return tool_result(
            f"{reports.report(step)} A drag can never report whether it landed, so "
            f"look now and say what you find. Do not drag again on a guess: "
            f"a second one moves it a second time rather than undoing the "
            f"first."
        )

    @tool(
        "type_text",
        "Type text into whatever has focus on the target. Confirm separately "
        "before typing into anything that looks like a password field.",
        _all_of({
            "text": Annotated[str, "The text to type."],
            "description": Annotated[
                str, "Said aloud before it happens, e.g. 'type the address into the To field'."
            ],
        }),
    )
    @on_target
    async def type_text(args, target):
        step = await _gated(
            run,
            args["description"],
            lambda: run.channel.type_text(target, args["text"]),
            Needs(caret=True),
        )
        return tool_result(reports.report(step))

    @tool(
        "send_key",
        f"Press a key or a chord on the target, e.g. 'tab', 'enter', "
        f"'{SAVE_CHORD}', or a modifier on its own, e.g. 'ctrl' to stop the "
        f"screen reader speaking, {MENU_BAR_KEY}. "
        "Tab and Shift+Tab only move, so they are announced without stopping "
        "to ask: tab freely to reach a control. Home, End and the Page keys "
        "are free in an edit box or a document, where they move the caret, "
        "and put to the user anywhere else, where they change the value. "
        "Everything else, arrow keys included, is put to the user. TO PRESS "
        "THE SAME KEY SEVERAL TIMES, such as arrowing down a list to an item, "
        "make it ONE call with times, and stop_on to stop the moment focus "
        "reaches the item: one step to announce and approve, not one per "
        "press.",
        _with_until({
            "key": ("string", "The key or chord."),
            "description": (
                "string",
                "Said aloud before it happens. With times, say so once: "
                "'press Down arrow up to 6 times to reach the Spam folder'."),
        }, {
            "times": ("integer", f"How many presses, at most "
                                 f"{MOST_PRESSES}. Defaults to 1. With "
                                 f"stop_on it is the most it will press."),
            "stop_on": ("string", "Stop as soon as focus is on a control whose "
                                  "name contains these words, e.g. 'Spam'."),
        }),
    )
    @on_target
    async def send_key(args, target):
        role = None
        if approval.is_caret_key(args.get("key")):
            focus = await _read(run.look, run.channel.focus_now, target)
            role = focus.role if focus else None
        through = (_gated if approval.key_needs_approval(args.get("key"),
                                                args["description"], role)
                   else _free)
        times = int(args.get("times") or 1)
        stop_on = (args.get("stop_on") or "").strip() or None
        return await _acting(
            args, target, through,
            lambda: run.channel.send_key(target, args["key"], times, stop_on),
            needs=Needs(focus=True, caret=approval.is_caret_key(args.get("key"))))

    @tool(
        "scroll",
        "Scroll the target. A control below the fold cannot be clicked or read, "
        "and that is indistinguishable from it not being there at all. "
        "Announced but not put to the user, since it only changes what is on "
        "show, so scroll freely to find things.",
        _all_of({
            "x": Annotated[int, "X of the point to scroll over, in the same "
                                "coordinates as click."],
            "y": Annotated[int, "Y of the point to scroll over. Pick a point "
                                "inside the thing you want to scroll: the "
                                "wheel turns whatever is under it, not "
                                "whatever has focus."],
            "amount": Annotated[int, "Notches. Negative scrolls up."],
            "description": Annotated[str, "Said aloud before it happens."],
        }),
    )
    @on_target
    async def scroll(args, target):
        step = await _free(
            run,
            args["description"],
            lambda: run.channel.scroll(
                target, int(args["x"]), int(args["y"]), int(args["amount"])
            ),
        )
        return tool_result(reports.report(step))

    @tool(
        "say",
        "Say something to the user that is not an action: what you found, what "
        "you are about to try, or that you are unsure. Speak uncertainty rather "
        "than guessing, since the user cannot glance at the screen to check.",
        _all_of({"text": Annotated[str, "Said aloud, verbatim."]}),
    )
    async def say(args):
        # Through `_read` because it waits out a pause, and a stop during
        # that wait must answer in words. A take-over during it is passed on.
        await _read(run.say, args["text"])
        return tool_result(_news(run) + "Said.")

    driving = [list_targets, open_app, open_url, choose_target, look, read,
               wait_for, see, activate, set_field, your_turn, click, drag,
               type_text, send_key, scroll, say]

    if not isinstance(run, Pending):
        return [_answered(one) for one in driving]

    @tool(
        "start_drive",
        "Begin driving another application on the user's behalf, out loud. Use "
        "it when the user asks you to operate, check or test something INSIDE "
        "an app or a website for them: everything you find and everything you "
        "do is SPOKEN, which is the only way any of it reaches them while "
        "another window is in front. NOT to open an app or a page and hand it "
        "over, or to describe what is on screen: open_app, open_url and "
        "see_window do those with no drive. It can also test an app: read its "
        "status text, "
        "hear what it announces, and time how long something takes by "
        "watching for a change from the instant an action lands. It returns "
        "how to drive, so read the result before you act. Nothing else here "
        "works until you have called it.",
        # `mode` must be LEFT OUT when the user did not name one: a model
        # obliged to fill it picks the cautious value every time, and the
        # saved default is never reached. One `mode`, never two flags such as
        # confirm_each and unattended, which allow a contradictory pair.
        _schema({
            "task": {
                "type": "string",
                "description":
                    "What is to be done, in the user's own terms. Read "
                    "back at the start so they can tell the right task is "
                    "running.",
            },
            "mode": {
                "type": "string",
                "enum": list(choices.MODES),
                "description":
                    "LEAVE THIS OUT unless the user's own words for THIS "
                    "drive name how much to ask; their saved default then "
                    "applies. 'step by step' if they asked to approve each "
                    "action ('ask me before each step'). 'supervised' if "
                    "they want it to stop before anything that spends, "
                    "sends, deletes or overwrites ('check with me before "
                    "anything risky'). 'unattended' if they said they will "
                    "not be there or not to stop for anything ('run it "
                    "unattended', 'don't ask me anything').",
            },
            "silent": {
                "type": "boolean",
                "description":
                    "True ONLY when the user or the task asks for a drive "
                    "with no speech, such as recording a demo, where their "
                    "screen reader must be heard on its own. Nothing is "
                    "spoken and no sounds play, except an error. Always "
                    "unattended, so leave mode out.",
            },
            "user_presses_keys": {
                "type": "boolean",
                "description":
                    "True ONLY on a silent drive where the user says they "
                    "will press keys in the app themselves during it, "
                    "such as a key you cannot send. Their keys then go "
                    "through without pausing the drive.",
            },
            "rehearse": {
                "type": "boolean",
                "description":
                    "True when the user asks for a rehearsal or a dry run: "
                    "every action is announced and none is performed, so "
                    "they hear the plan first. Nothing opens in a rehearsal "
                    "either, so open the app or page with open_app or "
                    "open_url BEFORE start_drive. Never with silent.",
            },
        }, ["task"]),
    )
    async def start_drive(args):
        # The schema refuses an unknown key, but only where the client checks
        # it. Checked here too, because this is the call where a dropped key
        # is worst: a mode invented as its own flag leaves the drive running
        # the saved default while the model believes the opposite.
        unknown = set(args) - set(start_drive.input_schema["properties"])
        if unknown:
            return tool_result(
                f"start_drive has no {', '.join(sorted(unknown))}. How much "
                f"to ask goes in mode, one of: {', '.join(choices.MODES)}.",
                is_error=True,
            )
        driver = run.driver
        if not driver.allowed:
            return tool_result(
                "The user has turned off letting Claude drive apps. It is in "
                "App settings, on the Self Drive tab. Tell them that and stop.",
                is_error=True,
            )
        silent = args.get("silent") is True
        user_keys = args.get("user_presses_keys") is True
        rehearse = args.get("rehearse") is True
        if rehearse and silent:
            return tool_result(
                "A rehearsal is spoken so the user can hear the plan, so it "
                "cannot be silent. Leave silent out.",
                is_error=True,
            )
        if user_keys and not silent:
            return tool_result(
                "user_presses_keys is only for a silent drive. Leave it out, "
                "or set silent as well if the user asked for one.",
                is_error=True,
            )
        named = str(args.get("mode") or "").strip().lower()
        if silent and named and named != choices.UNATTENDED:
            return tool_result(
                "A silent drive cannot ask the user anything, so it is always "
                "unattended. Leave mode out.",
                is_error=True,
            )
        mode = choices.UNATTENDED if silent else (named or driver.default_mode)
        if mode not in choices.MODES:
            return tool_result(
                f"Unknown mode {mode!r}. Use one of: {', '.join(choices.MODES)}.",
                is_error=True,
            )
        # Here rather than at the top: driver imports this module.
        from .driver import DriverError

        try:
            briefing = await asyncio.to_thread(
                driver.attach, args["task"], mode, silent, not user_keys,
                rehearse)
        except DriverError as exc:
            # The usual cause is a watcher the system refused, or a drive
            # already under way.
            return tool_result(f"The drive could not be started: {exc}", is_error=True)
        # Anything else is a bug, recorded with its traceback.
        except Exception as exc:  # noqa: BLE001
            crash_log.record(exc, "Self Drive: start_drive")
            return tool_result(f"The drive could not be started: {exc}", is_error=True)
        return tool_result(
            f"{briefing}\n\n"
            "WHEN THE LAST STEP IN THE TARGET IS DONE, CALL end_drive "
            "STRAIGHT AWAY, before writing anything else or doing any other "
            "work. Until you do, every key the user presses pauses the drive, "
            "and nothing in the conversation can be heard. Put the "
            "account of what you did and found in its summary, and do not "
            "repeat it in chat afterwards."
        )

    @tool(
        "end_drive",
        "End the drive and hand the machine back to the user, the moment the "
        "last step in the target is done. Call it BEFORE writing a reply or "
        "doing any other work: until it is called the drive keeps the user's "
        "keyboard and speaks everything in its own voice.",
        _schema({
            "summary": {
                "type": "string",
                "description":
                    "What you did and what you found, in a sentence or "
                    "two. Spoken aloud before the handback, so it is the "
                    "user's account of the drive. Do not repeat it in chat "
                    "afterwards.",
            },
            "failed": {
                "type": "boolean",
                "description":
                    "True if the task could not be finished, with the "
                    "reason in the summary. A silent drive speaks the "
                    "summary only when this is true.",
            },
            "leave_here": {
                "type": "boolean",
                "description":
                    "True when the drive ends with the user left in the app "
                    "to do something only they should, such as typing a "
                    "password or a code: focus stays where you put it "
                    "instead of returning them to the conversation. Put "
                    "focus there first, and say in the summary where they "
                    "are and what to do.",
            },
        }, ["summary"]),
    )
    async def end_drive(args):
        # A paused drive is the user's to settle. Ending it under the pause
        # window throws away what they choose there, an instruction included.
        driving = run.driver.run
        if driving is not None:
            try:
                await asyncio.to_thread(driving.wait_out_pause)
            except Aborted:
                # A stop during the pause asks for what this call does
                # anyway: the drive ends.
                pass
            said = driving.take_pending_message()
            if said:
                return tool_result(reports.took_over(
                    said, "Do what they asked before ending the drive, and "
                          "look again first: the window may have changed."))
        ended = await asyncio.to_thread(
            run.driver.end_drive, args.get("summary") or "",
            args.get("failed") is True, args.get("leave_here") is True)
        if not ended:
            return tool_result("No drive was under way.")
        if args.get("leave_here") is True:
            return tool_result(
                "The drive is over and the user is in the app, where you left "
                "them. Do not take them away from it: write nothing more "
                "unless they ask, since a reply is read out over what they "
                "are doing.")
        return tool_result(
            "The drive is over and the user has the machine back. Carry on in "
            "the conversation as normal; anything further you write is read "
            "out there. Do not repeat the summary."
        )

    @tool(
        "see_window",
        "Photograph a window to describe what is in it: a picture, a chart, a "
        "layout, or whatever the user asks about on their screen. Read-only, "
        "and it needs no drive, so do not start one just to look. With no key "
        "it photographs the window in front, never Claudio's own; give a key "
        "from list_targets for another. It sends a picture of the user's "
        "window, so use it only when they asked about what is on screen.",
        _schema({
            "key": {
                "type": "string",
                "description":
                    "A key from list_targets. Leave it out for the window "
                    "in front.",
            },
        }),
    )
    async def see_window(args):
        channel = outside()
        acting = channel if channel is not None else run.channel
        targets = await enquire(channel, acting.list_targets)
        key = str(args.get("key") or "").strip()
        if key:
            chosen = next((t for t in targets if t.key == key), None)
        else:
            # The foreground window when it is not Claudio's, otherwise the
            # topmost: from Claudio, that is the window the user was just in.
            chosen = next((t for t in targets if acting.is_front(t)),
                          targets[0] if targets else None)
        if chosen is None:
            # Claudio's own windows are never listed, so an empty list means
            # nothing ELSE is open. Saying only "no window was found" while
            # the user is looking at one reads as a fault in the tool.
            return tool_result("That window is no longer there. Call list_targets "
                         "again." if key else _NOTHING_OPEN, is_error=True)
        if channel is None:
            shot = await _read(run.see, lambda: acting.see(chosen, grid=False),
                               chosen.name)
            news = _news(run)
        else:
            sounds.play(CUE_SHUTTER)
            shot = await asyncio.to_thread(acting.see, chosen, grid=False)
            news = ""
        note = f"A picture of {shot.title or chosen.name}."
        if shot.self_drawn:
            note += (" The window drew it itself rather than it being taken "
                     "off the screen, which some applications do "
                     "incompletely, so an area that looks empty may not be.")
        return {"content": [
            {"type": "image",
             "data": base64.b64encode(shot.png).decode("ascii"),
             "mimeType": "image/png"},
            {"type": "text", "text": news + note},
        ]}

    @tool(
        "help",
        "The user guide's section on Self Drive: what it is, how a drive is "
        "started, paused and stopped, its modes, rehearsals and silent drives, "
        "its keys, and where its settings are. Call it when the user asks "
        "about Self Drive itself, then answer only what they asked, in your "
        "own words. Needs no drive, and works with driving turned off.",
        _schema({}),
    )
    async def help_(_args):
        return tool_result(guide.GUIDE)

    return ([_answered(one) for one in driving]
            + [start_drive, end_drive, _answered(see_window), help_])


def build_server(run):
    """The in-process MCP server the engine is given. Split from `build_tools`
    because the server object keeps its tools to itself, and a check needs to
    call them."""
    return create_sdk_mcp_server(name=SERVER_NAME, tools=build_tools(run))


def _answered(one):
    """The same tool, answering a refusal in words rather than by raising.

    An exception out of a tool arrives as a crash and teaches Claude its tooling
    is broken, so it retries or gives up. Reaching a driving tool before a drive
    has started is a normal thing for a model to try.
    """
    inner = one.handler

    async def guarded(args):
        try:
            return await inner(args)
        except _Stopped:
            return tool_result(_STOPPED, is_error=True)
        except (NotDriving, ChannelError) as exc:
            return tool_result(str(exc), is_error=True)

    return dataclasses.replace(one, handler=guarded)
