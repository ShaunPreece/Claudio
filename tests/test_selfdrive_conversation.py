"""Driving from an ordinary conversation: the refusals, and the way in.

  - THE TOOLS ARE REGISTERED FROM THE START and refuse until a drive starts. An
    MCP server is fixed when its engine is built, and rebuilding the engine
    would end the conversation this mode exists to keep.
  - A REFUSAL IS WORDS, NOT AN EXCEPTION. Raised at the model it reads as a
    crash, and a model that believes its tooling is broken retries.
  - THE BRIEFING IS THE TOOL'S RESULT, because the engine's system prompt
    belongs to a conversation that is not always driving.
  - THE SENTENCE WINS, THE SETTING FILLS IN: a mode named in the request beats
    the saved default.
  - OPENING AND LOOKING NEED NO DRIVE. The `UNDRIVEN` tools work before one
    starts, say nothing aloud, and still go through the run once one has.
  - NO TOOL ACCEPTS A KEY IT DOES NOT DEFINE, so an invented option is refused
    rather than dropped in silence.
"""

import pytest

from helpers import FakeEngine, FakeNarrator, call_tool, patch_driver, settle
from selfdrive import choices, guide, system, tools
from selfdrive import driver as drivers
from selfdrive.channel import MOVED, ActionResult, Channel, Target
from win.selfdrive import apps


NOT_DRIVING = "No drive is under way"
# The tools that open or read without a drive, through `outside()`.
UNDRIVEN = {"list_targets", "open_app", "open_url", "see_window"}


@pytest.fixture
def conversation(monkeypatch):
    made = patch_driver(monkeypatch, FakeNarrator())
    driver = drivers.Driver(options=drivers.Options(rehearse=True))
    pending = tools.Pending(driver)
    items = {one.name: one for one in tools.build_tools(pending)}

    def call(tool_name, **args):
        return call_tool(pending, tool_name, args)

    yield driver, items, call, made
    driver.finish()


def text(out):
    return out["content"][0]["text"]


def test_every_driving_tool_is_registered(conversation):
    _driver, items, _call, _made = conversation
    assert set(items) == {
        "list_targets", "open_app", "open_url", "choose_target", "look", "read",
        "wait_for", "see", "activate", "set_field", "your_turn", "click", "drag",
        "type_text", "send_key", "scroll", "say",
        "start_drive", "end_drive", "see_window", "help"}


def test_no_tool_accepts_a_key_it_does_not_define(conversation):
    # An unknown key is dropped in silence, so `unattended: true` where the key
    # is `mode` reads as a call that worked and the drive runs in the opposite
    # mode to the one that was asked for.
    _driver, items, _call, _made = conversation
    for tool_name, one in sorted(items.items()):
        schema = one.input_schema
        assert isinstance(schema, dict), f"{tool_name} uses the shorthand"
        assert schema.get("additionalProperties") is False, tool_name


def test_an_invented_option_on_start_drive_is_refused(conversation):
    _driver, _items, call, made = conversation
    out = call("start_drive", task="do it", unattended=True)
    assert out.get("is_error") is True
    assert "start_drive has no unattended" in text(out)
    assert "mode" in text(out)
    assert not made


def test_every_driving_tool_refuses_in_words_before_a_drive(conversation):
    # EVERY tool, not a sample: the guard is applied by a loop, and a tool added
    # outside it would be the one that raises.
    _driver, items, call, _made = conversation
    driving = set(items) - {"start_drive", "end_drive", "help"} - UNDRIVEN
    for tool_name in sorted(driving):
        out = call(tool_name, number=1, description="press it", text="x",
                   key="tab", url="http://x", name="x", x=1, y=1, amount=1)
        assert out.get("is_error") is True, tool_name
        assert NOT_DRIVING in text(out), tool_name
    assert "No drive was under way" in text(call("end_drive", summary="nothing"))


def test_turned_off_refuses_and_says_where(conversation):
    driver, _items, call, _made = conversation
    assert driver.allowed
    driver.allowed = False
    out = call("start_drive", task="check the settings")
    assert out.get("is_error") is True
    assert "App settings" in text(out)


def test_no_engine_to_attach_to_is_refused_in_words(conversation):
    _driver, _items, call, _made = conversation
    assert call("start_drive", task="check the settings").get("is_error") is True


def test_a_drive_that_fails_to_start_for_a_bug_is_logged(conversation,
                                                        monkeypatch):
    driver, _items, call, _made = conversation
    recorded = []

    def broken(*_args):
        raise KeyError("briefing")

    monkeypatch.setattr(driver, "attach", broken)
    monkeypatch.setattr(tools.crash_log, "record",
                        lambda exc, where: recorded.append(where))
    out = call("start_drive", task="check the settings")
    assert out.get("is_error") is True
    assert recorded == ["Self Drive: start_drive"]


def test_a_refused_drive_is_answered_without_a_crash_log(conversation,
                                                         monkeypatch):
    driver, _items, call, _made = conversation
    recorded = []

    def taken(*_args):
        raise drivers.DriverError("the watcher was refused")

    monkeypatch.setattr(driver, "attach", taken)
    monkeypatch.setattr(tools.crash_log, "record",
                        lambda exc, where: recorded.append(where))
    out = call("start_drive", task="check the settings")
    assert "the watcher was refused" in text(out)
    assert recorded == []


def test_start_and_end_a_drive(conversation):
    driver, _items, call, made = conversation
    driver.borrow_engine(FakeEngine())
    out = call("start_drive", task="check the settings")
    briefing = text(out)
    assert out.get("is_error") is None
    assert "SELF DRIVE" in briefing
    assert "check the settings" in briefing
    assert "end_drive" in briefing
    assert NOT_DRIVING not in text(call("look"))
    # The default mode, and the briefing says so.
    assert made[-1].mode == choices.SUPERVISED
    assert "SUPERVISED: only an action that spends" in briefing

    # THE DRIVE ENDS AT end_drive, NOT AT THE END OF THE TURN, which can run on
    # for minutes holding the keyboard and every reply.
    call("end_drive", summary="The setting is on.")
    assert driver.run is None
    assert driver._engine is not None
    assert NOT_DRIVING in text(call("look"))


def test_ending_a_paused_drive_waits_and_hands_back_an_instruction(conversation):
    # The user paused and took over with an instruction: ending the drive
    # under them would throw it away.
    driver, _items, call, made = conversation
    driver.borrow_engine(FakeEngine())
    call("start_drive", task="check the settings")
    made[-1].pending = "nothing was in the message box"
    out = text(call("end_drive", summary="Done."))
    assert ("wait_out_pause", None) in made[-1].calls
    assert "nothing was in the message box" in out
    assert driver.run is made[-1]
    call("end_drive", summary="Done.")
    assert driver.run is None


def test_a_silent_drive_is_unattended_and_speaks_only_a_failure(conversation):
    driver, _items, call, made = conversation
    driver.borrow_engine(FakeEngine())
    briefing = text(call("start_drive", task="record the demo", silent=True))
    assert made[-1].mode == choices.UNATTENDED
    assert "SILENT" in briefing
    # Unattended, but the user is sitting there recording, so the briefing must
    # not say they are away.
    assert "UNATTENDED: the user is at the machine" in briefing
    assert "away" not in briefing
    speaker = driver._narrator
    call("end_drive", summary="Saved.")
    assert settle(lambda: speaker.said == ["Saved."])
    assert speaker.aloud == []

    call("start_drive", task="record the demo", silent=True)
    call("end_drive", summary="Save was not there.", failed=True)
    assert settle(lambda: speaker.aloud == ["Save was not there."])


def test_a_silent_drive_refuses_a_mode_that_asks(conversation):
    # A question nobody hears is a run that waits for ever.
    driver, _items, call, _made = conversation
    driver.borrow_engine(FakeEngine())
    out = call("start_drive", task="record the demo", silent=True,
               mode=choices.SUPERVISED)
    assert out.get("is_error") is True
    assert "unattended" in text(out)
    assert driver.run is None
    with pytest.raises(drivers.DriverError):
        driver.attach("record the demo", choices.STEP_BY_STEP, silent=True)


def test_the_users_keys_pause_only_when_not_asked_otherwise(conversation):
    # A demo can need a key Self Drive cannot send, pressed by the user mid
    # drive. Only a silent drive lets it through: anywhere else a stray key is
    # the user coming back.
    driver, _items, call, made = conversation
    driver.borrow_engine(FakeEngine())
    out = call("start_drive", task="record the demo", user_presses_keys=True)
    assert out.get("is_error") is True
    assert driver.run is None
    with pytest.raises(drivers.DriverError):
        driver.attach("record the demo", choices.UNATTENDED, keys_pause=False)

    out = call("start_drive", task="record the demo", silent=True,
               user_presses_keys=True)
    assert "DO NOT PAUSE" in text(out)
    assert made[-1].kwargs["keys_pause"] is False
    call("end_drive", summary="Done.")

    call("start_drive", task="record the demo", silent=True)
    assert made[-1].kwargs["keys_pause"] is True
    call("end_drive", summary="Done.")


def test_a_rehearsal_is_for_one_drive_only(conversation, monkeypatch):
    # THE REHEARSAL BELONGS TO THE DRIVE. Kept on the driver, it would turn
    # every later drive, and open_app with no drive, into announcements that
    # never act.
    driver, _items, call, _made = conversation
    driver.options.rehearse = False
    driver.borrow_engine(FakeEngine())

    class Acting:
        acts = True
        name = "native"

        def list_targets(self):
            return []

        def list_tray(self):
            return []

    monkeypatch.setattr(system, "ActingChannel", Acting)
    briefing = text(call("start_drive", task="check the form", rehearse=True))
    assert "REHEARSAL" in briefing
    assert isinstance(driver._channel, system.RehearsalChannel)
    call("end_drive", summary="That is the plan.")
    assert isinstance(driver.new_channel(), Acting)

    briefing = text(call("start_drive", task="check the form"))
    assert "REHEARSAL" not in briefing
    assert isinstance(driver._channel, Acting)
    call("end_drive", summary="Done.")


def test_a_rehearsal_cannot_be_silent(conversation):
    driver, _items, call, _made = conversation
    driver.borrow_engine(FakeEngine())
    out = call("start_drive", task="record the demo", silent=True,
               rehearse=True)
    assert out.get("is_error") is True
    assert driver.run is None
    with pytest.raises(drivers.DriverError):
        driver.attach("record the demo", choices.UNATTENDED, silent=True,
                      rehearse=True)


def test_help_is_the_guide_and_needs_no_drive(conversation):
    driver, _items, call, _made = conversation
    driver.allowed = False
    out = call("help")
    assert out.get("is_error") is None
    assert text(out) == guide.GUIDE
    assert "Stop drive" in text(out)


def test_an_attached_drive_is_busy_from_the_start(conversation):
    # The conversation's busy signal fires before the drive exists, and the
    # main window mutes its own heartbeat while a drive is on, so a drive that
    # waited to be told would leave the turn with no thinking tick at all.
    driver, _items, call, _made = conversation
    driver.borrow_engine(FakeEngine())
    call("start_drive", task="check the settings")
    assert driver.busy
    call("end_drive", summary="Done.")
    assert not driver.busy


def test_work_outside_the_drive_is_announced_once_per_long_stretch(conversation):
    # A command or a fetch speaks nothing, and with the target in front the
    # drive's voice is all the user hears. But most of it is over in seconds,
    # so it is put into words only after a long silence.
    driver, _items, call, _made = conversation
    driver.borrow_engine(FakeEngine())
    call("start_drive", task="find the video")
    speaker = driver._narrator

    def outside_lines():
        return [line for line in speaker.said if "away from the app" in line]

    speaker.quiet = driver.OUTSIDE_AFTER - 1
    driver.note_tool("TodoWrite")
    driver.note_tool("PowerShell")
    assert not settle(lambda: outside_lines(), seconds=1.0)

    driver.note_tool("WebFetch")
    speaker.quiet = 99.0
    assert settle(lambda: len(outside_lines()) == 1)
    assert outside_lines()[0] == ("Still working, away from the app: looking "
                                  "something up online.")
    driver.note_tool("PowerShell")
    assert not settle(lambda: len(outside_lines()) > 1, seconds=1.0)

    driver.note_tool("mcp__selfdrive__look")
    driver.note_tool("Edit")
    assert settle(lambda: len(outside_lines()) == 2)
    assert "editing files" in outside_lines()[1]

    # A driving tool before the silence runs out means nothing is said.
    driver.note_tool("mcp__selfdrive__look")
    speaker.quiet = driver.OUTSIDE_AFTER - 1
    driver.note_tool("Read")
    driver.note_tool("mcp__selfdrive__look")
    speaker.quiet = 99.0
    assert not settle(lambda: len(outside_lines()) > 2, seconds=1.0)

    call("end_drive", summary="Found it.")
    driver.note_tool("PowerShell")
    assert not settle(lambda: len(outside_lines()) > 2, seconds=0.2)


# EVERY BRIEFING NAMES THE MODE THAT IS ACTUALLY RUNNING. A model that asked
# for one mode and got another has only the briefing to find out from.
@pytest.mark.parametrize("named, default, expected, briefing_says", [
    ("step by step", choices.SUPERVISED, choices.STEP_BY_STEP, "STEP BY STEP:"),
    ("Unattended", choices.SUPERVISED, choices.UNATTENDED, "UNATTENDED:"),
    (None, choices.UNATTENDED, choices.UNATTENDED, "UNATTENDED:"),
    ("supervised", choices.UNATTENDED, choices.SUPERVISED, "SUPERVISED:"),
])
def test_named_mode_beats_the_saved_default(conversation, named, default,
                                            expected, briefing_says):
    driver, _items, call, made = conversation
    driver.borrow_engine(FakeEngine())
    driver.default_mode = default
    args = {"task": "do it"} if named is None else {"task": "do it",
                                                     "mode": named}
    out = call("start_drive", **args)
    assert made[-1].mode == expected
    assert briefing_says in text(out)


def test_unknown_mode_is_refused_in_words(conversation):
    driver, _items, call, _made = conversation
    driver.borrow_engine(FakeEngine())
    out = call("start_drive", task="do it", mode="carefully")
    assert out.get("is_error") is True


class FakeChannel(Channel):
    """A channel for the undriven tools: records what was opened."""

    def __init__(self, targets=(), front=None):
        self.targets = list(targets)
        self.front = front
        self.performed = []

    def list_targets(self):
        return self.targets

    def is_front(self, target):
        return target is self.front

    def front_name(self):
        return ""

    def launch(self, path):
        self.performed.append(("launch", path))
        return ActionResult(True, MOVED, "opened Notepad")

    def launch_url(self, url):
        self.performed.append(("launch url", url))
        return ActionResult(True, MOVED, f"opened {url} in the browser")

    def see(self, target, grid=True):
        self.performed.append(("see", target.name, grid))
        return FakeShot()


class FakeShot:
    png = b"png"
    self_drawn = False
    title = ""


@pytest.fixture
def undriven(conversation, monkeypatch):
    driver, _items, call, _made = conversation
    channel = FakeChannel()
    monkeypatch.setattr(driver, "new_channel", lambda _rehearse=False: channel)
    monkeypatch.setattr(system, "default_browser", lambda: "Firefox")
    monkeypatch.setattr(tools.sounds, "play", lambda _name: None)
    return channel, call


def test_open_url_needs_no_drive(undriven):
    channel, call = undriven
    out = call("open_url", url="example.com", description="open the site")
    assert out.get("is_error") is None
    assert channel.performed == [("launch url", "https://example.com")]
    assert "nothing was said aloud" in text(out)
    assert "choose_target" not in text(out)


@pytest.mark.parametrize("url", [
    "file:///C:/Users/someone/Downloads/x.exe",
    "search-ms://query=x",
    "https://a]b",
    "[::1",
])
def test_open_url_refuses_anything_but_a_web_page(undriven, url):
    channel, call = undriven
    out = call("open_url", url=url, description="open the site")
    assert out.get("is_error") is True
    assert channel.performed == []


def test_open_address_refuses_anything_but_a_web_page(monkeypatch):
    opened = []
    monkeypatch.setattr(apps.os, "startfile", opened.append, raising=False)
    with pytest.raises(ValueError):
        apps.open_address("file:///C:/x.exe")
    apps.open_address("https://example.com")
    assert opened == ["https://example.com"]


def test_open_app_needs_no_drive(undriven, monkeypatch):
    channel, call = undriven
    monkeypatch.setattr(system, "find_app",
                        lambda _name: [("Notepad", "notepad.lnk", 1.0)])
    out = call("open_app", name="notepad", description="open Notepad")
    assert out.get("is_error") is None
    assert channel.performed == [("launch", "notepad.lnk")]
    assert "Done (opened Notepad)" in text(out)


def test_see_window_photographs_the_window_in_front_without_a_grid(undriven):
    channel, call = undriven
    behind, front = Target(1, "Behind"), Target(2, "Photos")
    channel.targets, channel.front = [behind, front], front
    out = call("see_window")
    assert out.get("is_error") is None
    assert out["content"][0]["type"] == "image"
    assert "A picture of Photos." in out["content"][1]["text"]
    assert channel.performed == [("see", "Photos", False)]

    # By key, and a key that has gone is refused in words.
    call("see_window", key="1")
    assert channel.performed[-1] == ("see", "Behind", False)
    assert call("see_window", key="9").get("is_error") is True


def test_nothing_open_but_claudio_says_so_rather_than_nothing_found(undriven):
    """Claudio's own windows are never listed, so an empty list is not a
    fault: saying only "no window was found" while the user is looking at
    one reads as the tool being broken."""
    channel, call = undriven
    channel.targets = []

    out = call("see_window")
    assert out.get("is_error") is True
    assert "No application but Claudio has a window open" in text(out)

    assert "No application but Claudio has a window open" in text(
        call("list_targets"))


def test_opening_inside_a_drive_is_a_narrated_step(conversation, undriven):
    driver, _items, _call, made = conversation
    channel, call = undriven
    driver.borrow_engine(FakeEngine())
    call("start_drive", task="check the site")
    run = made[-1]
    done = []
    run.channel = channel
    run.take_pending_message = lambda: ""

    def do(description, perform, guard):
        done.append(description)
        return {"outcome": "done", **perform().as_dict()}

    run.do = do
    out = call("open_url", url="https://example.com", description="open the site")
    assert done == ["open the site in Firefox"]
    assert "choose_target" in text(out)
    assert "nothing was said aloud" not in text(out)
    call("end_drive", summary="Done.")


def test_a_refused_opening_is_not_followed_by_what_to_do_once_open(
        conversation, undriven, monkeypatch):
    # "(started Notepad)" after "Nothing was done" contradicts the refusal.
    driver, _items, _call, made = conversation
    channel, call = undriven
    monkeypatch.setattr(system, "find_app",
                        lambda _name: [("Notepad", "notepad.lnk", 1.0)])
    driver.borrow_engine(FakeEngine())
    call("start_drive", task="open Notepad")
    run = made[-1]
    run.channel = channel
    run.take_pending_message = lambda: ""
    run.look = lambda fn, *args: fn(*args)
    run.do = lambda _description, _perform, guard: {
        "outcome": "refused",
        "detail": "Nothing was done. List the windows again, then decide."}
    out = call("open_app", name="notepad", description="open Notepad")
    assert "List the windows again" in text(out)
    assert "started" not in text(out)
    assert channel.performed == []
    call("end_drive", summary="Done.")
