"""The same key pressed several times is one step.

  - ONE ANNOUNCEMENT, NOT ONE PER PRESS: arrowing down a list to an item
    would otherwise say the same sentence for every press.
  - STOP_ON STOPS THE MOMENT FOCUS REACHES THE ITEM, so the count can be a
    ceiling rather than a guess.
  - A PRESS THAT NO LONGER MOVES FOCUS ENDS IT: the end of a list.
  - STOP_ON NEEDS FOCUS TO BE READABLE: with none nothing is sent, and once
    it can no longer be read no more presses are.
  - IT NEVER GOES ON INTO ANOTHER WINDOW, or past the user's own pause.
"""

import pytest

from helpers import FakeGate, QuietChannel, ToolRun, bare_run, call_tool
from selfdrive.channel import ActionResult, Channel, ChannelError, Target
from win.selfdrive import native, uia


def place(name):
    return uia.Focus(name, name, "tree item", "", None)


@pytest.fixture
def keyboard(monkeypatch):
    """A NativeChannel whose focus walks through `focus` one press at a time."""
    monkeypatch.setattr(native.win32gui, "IsWindow", lambda _hwnd: True)
    sent = []
    focus = []

    def focus_in(**_kwargs):
        # One reading before the first press, then one per press.
        index = min(len(sent), len(focus) - 1)
        return focus[index] if focus else None

    monkeypatch.setattr(native, "_send", lambda events: sent.append(events))
    monkeypatch.setattr(native, "_drain", lambda _hwnd: None)
    monkeypatch.setattr(native, "_witness", lambda _hwnd: None)
    monkeypatch.setattr(native, "_FOCUS_SETTLE", 0)
    monkeypatch.setattr(native.uia, "focus_in", focus_in)
    monkeypatch.setattr(native, "_REPLACED_WITHIN", 0)
    monkeypatch.setattr(native.win32gui, "GetForegroundWindow", lambda: 7)
    channel = native.NativeChannel()
    monkeypatch.setattr(channel, "_require_focus", lambda _target: 7)
    return channel, sent, focus


TARGET = Target(7, "Hydra")


def test_it_stops_on_reaching_the_item(keyboard):
    channel, sent, focus = keyboard
    focus[:] = [place("Inbox"), place("Drafts"), place("Sent"), place("Spam"),
                place("Trash")]
    result = channel.send_key(TARGET, "down", times=6, stop_on="spam")
    assert len(sent) == 3
    assert result.landed is True
    assert result.detail.startswith("pressed down 3 times, and focus moved to")
    assert "Spam" in result.detail
    assert "never reached" not in result.detail


def test_the_end_of_a_list_ends_it(keyboard):
    channel, sent, focus = keyboard
    focus[:] = [place("Inbox"), place("Drafts"), place("Drafts")]
    result = channel.send_key(TARGET, "down", times=6)
    assert len(sent) == 2
    assert "did not move focus" in result.detail


def test_an_item_never_reached_is_said(keyboard):
    channel, sent, focus = keyboard
    focus[:] = [place("Inbox"), place("Drafts"), place("Sent")]
    result = channel.send_key(TARGET, "down", times=2, stop_on="Spam")
    assert len(sent) == 2
    assert "Focus never reached anything called 'Spam'." in result.detail


def test_stop_on_with_no_readable_focus_sends_nothing(keyboard):
    channel, sent, _focus = keyboard
    with pytest.raises(ChannelError, match="exact number"):
        channel.send_key(TARGET, "down", times=6, stop_on="Spam")
    assert sent == []


def test_stop_on_stops_once_focus_can_no_longer_be_read(keyboard):
    channel, sent, focus = keyboard
    focus[:] = [place("Inbox"), place("Drafts"), None]
    result = channel.send_key(TARGET, "down", times=6, stop_on="Spam")
    assert len(sent) == 2
    assert "could not be read" in result.detail
    assert "never reached" not in result.detail


def test_an_exact_count_is_sent_though_focus_cannot_be_read(keyboard):
    channel, sent, focus = keyboard
    focus[:] = [place("Inbox"), None]
    channel.send_key(TARGET, "down", times=4)
    assert len(sent) == 4


def test_a_single_press_is_one_batch(keyboard):
    channel, sent, focus = keyboard
    focus[:] = [place("Inbox"), place("Drafts")]
    result = channel.send_key(TARGET, "down")
    assert len(sent) == 1
    assert result.detail.startswith("pressed down, and focus moved to")


def test_presses_are_capped(keyboard):
    channel, sent, focus = keyboard
    focus[:] = [place(str(n)) for n in range(200)]
    channel.send_key(TARGET, "down", times=500)
    assert len(sent) == native.MOST_PRESSES


@pytest.mark.parametrize("readable", [True, False])
def test_another_window_in_front_ends_it(keyboard, monkeypatch, readable):
    """Ctrl+W on a window with two tabs closes it at the second press, and a
    third would close something in the app behind it."""
    channel, sent, focus = keyboard
    focus[:] = [place("One"), place("Two"), place("Inbox"), place("Sent")]
    if not readable:
        focus[:] = []
    monkeypatch.setattr(native.win32gui, "IsWindow",
                        lambda _hwnd: len(sent) < 2)
    monkeypatch.setattr(native.win32gui, "GetForegroundWindow",
                        lambda: 7 if len(sent) < 2 else 99)
    result = channel.send_key(TARGET, "ctrl+w", times=5)
    assert len(sent) == 2
    assert "no longer the window in front" in result.detail


def test_a_dialog_the_key_opens_does_not_get_the_rest(keyboard, monkeypatch):
    # Owned by the target, so `in_front` would call it the target.
    channel, sent, focus = keyboard
    focus[:] = [place("Report"), place("Yes"), place("No")]
    monkeypatch.setattr(native.win32gui, "GetForegroundWindow",
                        lambda: 7 if not sent else 8)
    result = channel.send_key(TARGET, "delete", times=3)
    assert len(sent) == 1
    assert "Yes" in result.detail


def test_a_pause_ends_it_and_is_not_judged_by_focus(keyboard):
    # Focus is in the pause dialog by then.
    channel, sent, focus = keyboard
    focus[:] = [place(str(n)) for n in range(9)]
    channel.interrupted = lambda: len(sent) == 3
    result = channel.send_key(TARGET, "down", times=8)
    assert len(sent) == 3
    assert result.detail.startswith("pressed down 3 times. The user inter")
    assert result.landed is None


def test_the_run_tells_its_channel_of_a_pause_or_a_stop():
    run = bare_run(QuietChannel(), gate=FakeGate())
    assert not run._interrupted()
    run._gate.paused = lambda: True
    assert run._interrupted()
    run._gate = None
    assert not run._interrupted()
    assert not Channel().interrupted()


class KeyRun(ToolRun):
    """A run that is its own channel, recording each key sent."""

    def __init__(self):
        super().__init__(self, TARGET)
        self.keys = []

    def send_key(self, _target, key, times, stop_on):
        self.keys.append((key, times, stop_on))
        return ActionResult(True, "moved", "pressed")


def test_the_tool_makes_one_step_of_it():
    run = KeyRun()
    call_tool(run, "send_key", {
        "key": "down", "times": 6, "stop_on": "Spam",
        "description": "press Down arrow up to 6 times to reach Spam"})
    assert run.steps == ["press Down arrow up to 6 times to reach Spam"]
    assert run.keys == [("down", 6, "Spam")]
