"""`native._key_event` builds keys the way a physical keyboard sends them.

A screen reader's keyboard hook reads the scan code and the extended flag, not
only the virtual key, so a navigation key sent without the flag arrives as its
number-pad twin and the reader keeps it for itself.
"""

import pytest
import win32con

from win.selfdrive import native


NAVIGATION = [
    win32con.VK_UP, win32con.VK_DOWN, win32con.VK_LEFT, win32con.VK_RIGHT,
    win32con.VK_HOME, win32con.VK_END, win32con.VK_PRIOR, win32con.VK_NEXT,
    win32con.VK_INSERT, win32con.VK_DELETE,
]


def extended(event):
    return bool(event.ki.dwFlags & native.KEYEVENTF_EXTENDEDKEY)


@pytest.mark.parametrize("vk", NAVIGATION)
def test_navigation_keys_are_extended(vk):
    event = native._key_event(vk)
    assert extended(event)
    assert event.ki.wScan != 0


@pytest.mark.parametrize("vk", [win32con.VK_LWIN, win32con.VK_APPS,
                                win32con.VK_RCONTROL, win32con.VK_DIVIDE])
def test_keys_windows_marks_extended_are_extended(vk):
    assert extended(native._key_event(vk))


@pytest.mark.parametrize("vk", [win32con.VK_SHIFT, win32con.VK_CONTROL,
                                win32con.VK_RETURN, win32con.VK_NUMPAD2,
                                ord("A")])
def test_main_block_and_number_pad_keys_are_not_extended(vk):
    event = native._key_event(vk)
    assert not extended(event)
    assert event.ki.wScan != 0


def test_key_up_keeps_the_extended_flag():
    event = native._key_event(win32con.VK_DOWN, flags=native.KEYEVENTF_KEYUP)
    assert event.ki.dwFlags & native.KEYEVENTF_KEYUP
    assert extended(event)


def test_unicode_event_keeps_its_character():
    event = native._key_event(0, ord("é"), native.KEYEVENTF_UNICODE)
    assert event.ki.wScan == ord("é")
    assert event.ki.dwFlags == native.KEYEVENTF_UNICODE


@pytest.mark.parametrize("key", ["down", "k", "shift+k", "7"])
def test_arrows_and_letters_may_be_taken_by_a_reading_mode(key):
    mods, vk = native.parse_key(key)
    assert native._reader_may_take(mods, vk)


@pytest.mark.parametrize("key, mods, vk", [
    ("ctrl", [], win32con.VK_CONTROL),
    ("Alt", [], win32con.VK_MENU),
    ("shift", [], win32con.VK_SHIFT),
    ("win", [], win32con.VK_LWIN),
    ("alt+shift", [win32con.VK_MENU], win32con.VK_SHIFT),
])
def test_a_modifier_can_be_the_key_itself(key, mods, vk):
    assert native.parse_key(key) == (mods, vk)


@pytest.mark.parametrize("key", ["ctrl+z", "alt+f", "f5", "escape", "enter",
                                 "ctrl", "alt", "shift", "win"])
def test_chords_and_other_keys_are_passed_through(key):
    mods, vk = native.parse_key(key)
    assert not native._reader_may_take(mods, vk)


# ---- the approval chord is let go of before anything is injected -----------

def key_state(monkeypatch, down, lift_after=None):
    """Report `down` as the keys Windows believes are held. With `lift_after`,
    they come up once the state has been read that many times."""
    reads = [0]

    def state(vk):
        reads[0] += 1
        lifted = lift_after is not None and reads[0] > lift_after
        return -32768 if vk in down and not lifted else 0

    monkeypatch.setattr(native.win32api, "GetAsyncKeyState", state)
    sent = []
    monkeypatch.setattr(native, "_send", sent.append)
    return sent


def test_nothing_is_sent_when_no_modifier_is_down(monkeypatch):
    sent = key_state(monkeypatch, [])
    assert native._clear_modifiers() == ()
    assert sent == []


def test_a_chord_still_held_is_forced_up_and_named(monkeypatch):
    # Claudio's chord is Ctrl+Windows+Shift, so a step sent the moment one is
    # pressed goes in with the chord still down.
    monkeypatch.setattr(native, "_MODIFIERS_UP_WITHIN", 0)
    held = [win32con.VK_LCONTROL, win32con.VK_LSHIFT, win32con.VK_LWIN]
    sent = key_state(monkeypatch, held)
    assert native._clear_modifiers() == ("Ctrl", "Shift", "Windows")
    # The side that is down, since a key-up cannot name both.
    assert [event.ki.wVk for event in sent[0]] == held
    assert all(event.ki.dwFlags & native.KEYEVENTF_KEYUP for event in sent[0])


def test_a_finger_coming_off_in_time_is_not_forced(monkeypatch):
    monkeypatch.setattr(native, "_POLL", 0)
    sent = key_state(monkeypatch, [win32con.VK_LCONTROL], lift_after=1)
    assert native._clear_modifiers() == ()
    assert sent == []


@pytest.mark.parametrize("held, said", [
    (("Ctrl",), "Ctrl was still held down"),
    (("Ctrl", "Shift"), "Ctrl and Shift were still held down"),
    (("Alt", "Ctrl", "Shift"), "Alt, Ctrl and Shift were still held down"),
])
def test_what_was_held_is_in_the_step_report(held, said):
    # A modifier held through a step is either a chord the user has not let
    # go of or a key stuck down for every other app too.
    result = native.ActionResult(True, native.MOVED, "pressed escape.",
                                 action="pressed escape")
    noted = native._noting_held(result, held)
    assert said in noted.detail and said in noted.action
    assert said.replace(" still", "") in noted.warning
    assert noted.landed is True and noted.evidence == native.MOVED


def test_a_step_with_nothing_held_reads_as_before():
    result = native.ActionResult(True, native.MOVED, "pressed escape.")
    assert native._noting_held(result, ()) is result


# Captured before the autouse guard in conftest replaces it.
_REAL_FORCE_FOREGROUND = native._force_foreground


def test_the_foreground_alt_tap_is_masked(monkeypatch):
    # A lone Alt reaches the app losing the foreground and moves its focus to
    # its menu bar. A key between Alt's down and up makes it a chord.
    import os

    sent = []
    monkeypatch.setattr(native, "_send", lambda events: sent.extend(events))
    monkeypatch.setattr(native.win32gui, "IsIconic", lambda _h: False)
    monkeypatch.setattr(native.win32gui, "GetForegroundWindow", lambda: 7)
    monkeypatch.setattr(native.win32process, "GetWindowThreadProcessId",
                        lambda _h: (1, os.getpid() + 1))
    for name in ("SetForegroundWindow", "BringWindowToTop", "SetActiveWindow"):
        monkeypatch.setattr(native.win32gui, name, lambda _h: None)
    monkeypatch.setattr(native, "_user32", type("U", (), {
        "AllowSetForegroundWindow": staticmethod(lambda _p: True),
        "AttachThreadInput": staticmethod(lambda *_a: False),
        "MapVirtualKeyW": native._user32.MapVirtualKeyW,
    })())
    _REAL_FORCE_FOREGROUND(42)
    keys = [(event.ki.wVk, bool(event.ki.dwFlags & native.KEYEVENTF_KEYUP))
            for event in sent]
    assert keys == [(win32con.VK_MENU, False), (native._VK_MENU_MASK, False),
                    (native._VK_MENU_MASK, True), (win32con.VK_MENU, True)]


def _keys_of(batch):
    return [(event.ki.wVk, bool(event.ki.dwFlags & native.KEYEVENTF_KEYUP))
            for event in batch]


def test_alt_with_a_function_key_is_spaced():
    # WinUI apps ignore Alt+F4 sent as one batch.
    batches = native._press_batches([win32con.VK_MENU], win32con.VK_F4)
    assert [_keys_of(b) for b in batches] == [
        [(win32con.VK_MENU, False)],
        [(win32con.VK_F4, False)],
        [(win32con.VK_F4, True), (win32con.VK_MENU, True)]]


@pytest.mark.parametrize("mods, vk", [
    ([win32con.VK_CONTROL, win32con.VK_SHIFT], ord("A")),
    ([win32con.VK_MENU], ord("F")),
    ([], win32con.VK_F4),
])
def test_every_other_press_is_one_batch(mods, vk):
    # Ctrl+Shift+letter fires a WinUI 3 accelerator only when sent at once.
    assert len(native._press_batches(mods, vk)) == 1


def test_the_key_ups_are_sent_when_a_spaced_press_is_refused(monkeypatch):
    # Alt left down makes every key the user presses a chord.
    monkeypatch.setattr(native, "_SPACED_CHORD_GAP", 0)
    batches = native._press_batches([win32con.VK_MENU], win32con.VK_F4)
    sent = []

    def send(batch):
        sent.append(batch)
        if len(sent) == 2:
            raise native.ChannelError("refused")

    monkeypatch.setattr(native, "_send", send)
    with pytest.raises(native.ChannelError):
        native._send_press(batches)
    assert sent[-1] is batches[-1]
