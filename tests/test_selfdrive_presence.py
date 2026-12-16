"""Approving a step never pauses the run; the user really typing always does.

The approval chord is four keys a hand presses tens or hundreds of milliseconds
apart, so NO prefix of it may pause. The rule has no timing in it and these
tests pass no time values: if one ever needs to, the rule has regressed.
"""

import ctypes
import threading

import pytest

from helpers import settle
from selfdrive.channel import WATCH_FAILED
from win.selfdrive import presence


VK_LCONTROL = 0xA2
VK_LSHIFT = 0xA0
VK_LWIN = 0x5B
VK_RETURN = 0x0D
VK_A = ord("A")
VK_CAPITAL = 0x14
VK_LMENU = 0xA4

HELD = lambda: True  # noqa: E731
NOT_HELD = lambda: False  # noqa: E731


def _approved(vk=VK_RETURN):
    """A judge that has just seen the chord answer a step with `vk`."""
    judge = presence.KeyJudge()
    assert judge.down(vk, 0, HELD) == presence.PASS
    return judge


@pytest.mark.parametrize("vk, chord_held", [
    (VK_LCONTROL, NOT_HELD),
    (VK_LWIN, NOT_HELD),
    (VK_LSHIFT, NOT_HELD),
    (VK_RETURN, HELD),
], ids=["ctrl", "win", "shift", "enter with all three held"])
def test_approval_chord_never_pauses(vk, chord_held):
    assert presence.KeyJudge().down(vk, 0, chord_held) == presence.PASS


@pytest.mark.parametrize("vk", [VK_LMENU, VK_CAPITAL, VK_LSHIFT],
                         ids=["alt", "caps lock", "shift"])
def test_modifier_alone_never_pauses(vk):
    assert presence.KeyJudge().down(vk, 0, NOT_HELD) == presence.PASS


@pytest.mark.parametrize("vk", [VK_A, VK_RETURN], ids=["letter", "enter"])
def test_injected_key_never_pauses(vk):
    judge = presence.KeyJudge()
    assert judge.down(vk, presence.LLKHF_INJECTED, NOT_HELD) == presence.PASS


def test_injected_click_never_pauses():
    assert not presence.is_user_click(presence.LLMHF_INJECTED)


@pytest.mark.parametrize("vk", [VK_A, VK_RETURN], ids=["letter", "enter"])
def test_real_key_pauses(vk):
    # Enter without the chord held covers a fumbled approval too: Windows does
    # not claim it, so it goes into the app being driven, and pausing is right.
    assert presence.KeyJudge().down(vk, 0, NOT_HELD) == presence.PAUSE


def test_real_click_pauses():
    assert presence.is_user_click(0)


def test_held_chord_repeat_is_swallowed_after_modifiers_forced_up():
    # The step has forced Ctrl, Win and Shift up, so the chord no longer
    # reads as held, while Enter keeps repeating under the finger.
    judge = _approved()
    for _ in range(3):
        assert judge.down(VK_RETURN, 0, NOT_HELD) == presence.SWALLOW


def test_held_chord_repeat_is_swallowed_while_still_held():
    judge = _approved()
    assert judge.down(VK_RETURN, 0, HELD) == presence.SWALLOW


def test_repeat_ends_at_the_real_release():
    judge = _approved()
    judge.up(VK_RETURN, 0)
    assert judge.down(VK_RETURN, 0, NOT_HELD) == presence.PAUSE


def test_injected_release_does_not_end_the_repeat():
    # A step that presses Enter itself releases it while the finger is down.
    judge = _approved()
    judge.up(VK_RETURN, presence.LLKHF_INJECTED)
    assert judge.down(VK_RETURN, 0, NOT_HELD) == presence.SWALLOW


def test_injected_press_of_the_held_key_passes():
    judge = _approved()
    assert (judge.down(VK_RETURN, presence.LLKHF_INJECTED, NOT_HELD)
            == presence.PASS)


def test_another_key_while_holding_still_pauses():
    judge = _approved()
    assert judge.down(VK_A, 0, NOT_HELD) == presence.PAUSE
    # And the chord key is no longer treated as repeating.
    assert judge.down(VK_RETURN, 0, NOT_HELD) == presence.PAUSE


def test_modifier_repeat_does_not_end_the_swallowing():
    judge = _approved()
    assert judge.down(VK_LCONTROL, 0, NOT_HELD) == presence.PASS
    assert judge.down(VK_RETURN, 0, NOT_HELD) == presence.SWALLOW


def test_only_input_to_the_target_is_noted_and_only_acting_keys_named():
    # Keys in Claudio's dialog or in another app say nothing about the app
    # being driven; reading in it touches it but does not act on it.
    watcher = presence.Watcher(lambda _what: None)
    watcher.target_pid = 7
    watcher._note(8, "Enter")
    assert watcher.take_input() == ([], False)
    watcher._note(7, None)
    watcher._note(7, "Space")
    assert watcher.take_input() == (["Space"], True)
    assert watcher.take_input() == ([], False)


def test_the_keys_that_act_are_named():
    assert presence._ACTING_KEYS[0x0D] == "Enter"
    assert 0x41 not in presence._ACTING_KEYS


def _press(watcher, vk):
    """One real key-down through the hook, as Windows delivers it."""
    info = presence._KbdLLHookStruct(vk, 0, 0, 0, None)
    return watcher._on_key(0, presence.WM_KEYDOWN, ctypes.addressof(info))


def test_in_the_users_turn_only_escape_pauses_and_it_never_reaches_the_app():
    paused = []
    watcher = presence.Watcher(paused.append)
    watcher.turn(True)
    assert _press(watcher, VK_A) != 1
    assert _press(watcher, VK_RETURN) != 1
    # `_fire` disarms on the hook's own thread, before delivering on another,
    # so a pause would show here even though `paused` is still empty.
    assert watcher._armed.is_set()
    assert _press(watcher, 0x1B) == 1
    assert settle(lambda: paused == ["keyboard"])


def test_a_click_in_the_users_turn_does_not_pause():
    paused = []
    watcher = presence.Watcher(paused.append)
    watcher.turn(True)
    info = presence._MsllHookStruct()
    watcher._on_mouse(0, 0x0201, ctypes.addressof(info))
    assert watcher._armed.is_set()
    watcher.turn(False)
    watcher._on_mouse(0, 0x0201, ctypes.addressof(info))
    assert settle(lambda: paused == ["mouse"])


def test_a_watcher_that_fails_to_start_says_so_rather_than_hanging(
        monkeypatch):
    def broken(self):
        raise OSError("no hooks")

    monkeypatch.setattr(presence.Watcher, "_watch", broken)
    watcher = presence.Watcher(lambda what: None)
    outcome = []

    def start():
        try:
            watcher.start()
        except RuntimeError as exc:
            outcome.append(str(exc))

    thread = threading.Thread(target=start, daemon=True)
    thread.start()
    thread.join(2)
    assert outcome == [WATCH_FAILED]
