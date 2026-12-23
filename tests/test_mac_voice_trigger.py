"""The Mac voice key watch claims key combinations as Carbon hot keys, a Mac
offering no double taps. Carbon is replaced, so all but the last run on
either system."""

import threading

import pytest

from mac import voice_trigger as mac
from voice import keys
from voice.taps import KeyTaken


@pytest.fixture
def carbon(monkeypatch):
    """Carbon replaced: `taken` holds the combinations another app has, and
    `pressed` each claimed key's handler, by Windows' (modifiers, vk)."""
    from mac import hot_keys, main_thread

    state = {"taken": set(), "pressed": {}, "released": 0}

    class Held(hot_keys.HotKey):
        def release(self):
            state["released"] += 1

    def claim(modifiers, vk, on_press):
        if (modifiers, vk) in state["taken"]:
            return hot_keys.EXISTS
        state["pressed"][(modifiers, vk)] = on_press
        return Held(None, 0)

    monkeypatch.setattr(main_thread, "on_main", lambda work: work())
    monkeypatch.setattr(hot_keys, "claim", claim)
    return state


COMBINATION = keys.VoiceKey(keys.COMBINATION, ("ctrl", "shift"), "Space")


def test_a_combination_is_claimed_and_its_press_calls_the_handler(carbon):
    heard = threading.Event()
    trigger = mac.Trigger(heard.set, COMBINATION)
    trigger.start()
    carbon["pressed"][COMBINATION.hotkey()]()
    assert heard.wait(2)
    trigger.stop()
    assert carbon["released"] == 1


def test_a_voice_combination_another_app_holds_stops_voice(carbon):
    carbon["taken"].add(COMBINATION.hotkey())
    trigger = mac.Trigger(lambda: None, COMBINATION)
    # KeyTaken, so the listener tries again before saying so: the holder is
    # often a Claudio still exiting.
    with pytest.raises(KeyTaken, match="already used by another program"):
        trigger.start()


def test_a_lock_combination_another_app_holds_stops_only_the_lock(carbon):
    lock_key = keys.VoiceKey(keys.COMBINATION, ("ctrl", "alt", "shift"),
                             "Space")
    carbon["taken"].add(lock_key.hotkey())
    trigger = mac.Trigger(lambda: None, COMBINATION, on_lock=lambda: None,
                          lock_key=lock_key)
    trigger.start()
    assert "listen lock is not available" in trigger.lock_error
    assert "lock" not in trigger._watches
    trigger.stop()


def test_probe_names_the_app_that_holds_a_key(carbon):
    assert mac.probe(COMBINATION) is None
    carbon["taken"].add(COMBINATION.hotkey())
    assert "Choose a different voice key" in mac.probe(COMBINATION)


def test_the_approval_keys_are_claimed_together_or_not_at_all(carbon):
    from mac import global_hotkeys

    yes, no = ord("Y"), ord("N")
    carbon["taken"].add((0x0002 | 0x0004 | 0x0008, no))
    hotkeys = global_hotkeys.Hotkeys(lambda action: None, {"yes": yes, "no": no},
                                     {"no": "control, command, shift, N"},
                                     "Answer by voice.")
    with pytest.raises(global_hotkeys.HotkeyError,
                       match="control, command, shift, N. Answer by voice."):
        hotkeys.start()
    assert carbon["released"] == 1


def test_windows_keys_become_the_macs():
    from mac import hot_keys

    assert hot_keys.carbon_key(0x0002 | 0x0004, 0x20) == (49, 0x1000 | 0x0200)
    assert hot_keys.carbon_key(0x0001 | 0x0008, ord("A")) == (0, 0x0800 | 0x0100)
    assert hot_keys.carbon_key(0x0002, 0x78) == (101, 0x1000)   # F9
    every_key = [vk for _name, vk in keys.KEY_TABLE]
    assert all(hot_keys.carbon_key(0x0002, vk) for vk in every_key)


def test_a_mac_offers_key_combinations_only(monkeypatch, saved_settings):
    import settings

    if not keys._MAC:
        pytest.skip("a Mac's keys")
    assert keys.KINDS == keys.LOCK_KINDS == (keys.COMBINATION,)
    # A saved double tap reads as the default combination.
    saved_settings[settings.VOICE_KEY_KIND] = keys.DOUBLE_CONTROL
    saved_settings[settings.VOICE_KEY_MODS] = []
    assert keys.saved() == keys.DEFAULT
