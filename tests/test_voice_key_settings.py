"""The voice and listen lock keys in App settings: a combination is built from
modifier checkboxes and a key list, and is checked before anything is saved.
Built hidden: nothing is shown and focus does not move."""

import pytest


wx = pytest.importorskip("wx")

from helpers import double_taps  # noqa: E402
from voice import keys  # noqa: E402


# Each modifier's name on this system: Alt is Option on a Mac.
LABEL = {name: label for name, label, _flag in keys.MODIFIERS}


@pytest.fixture
def dialog(build_settings, monkeypatch):
    from ui import settings_dialog

    said = []
    monkeypatch.setattr(settings_dialog.wx, "MessageBox",
                        lambda message, *args, **kwargs: said.append(message))
    built = build_settings(assistant_on=True)
    built.said = said
    return built


def choose(dialog, kind, mods=(), key="Space"):
    dialog.voice_key_choice.SetSelection(keys.KINDS.index(kind))
    for name, check in dialog.voice_mod_checks.items():
        check.SetValue(name in mods)
    dialog.voice_press_choice.SetSelection(keys.KEY_NAMES.index(key))
    dialog._sync_enabled()


def save(dialog):
    dialog._on_save(wx.CommandEvent(wx.EVT_BUTTON.typeId, wx.ID_OK))


@double_taps
def test_the_combination_controls_follow_the_choice(dialog):
    choose(dialog, keys.DOUBLE_CONTROL)
    assert not dialog.voice_press_choice.IsEnabled()
    choose(dialog, keys.COMBINATION, ("ctrl",))
    assert dialog.voice_press_choice.IsEnabled()
    assert all(check.IsEnabled() for check in dialog.voice_mod_checks.values())


def test_shift_alone_is_refused_and_nothing_is_saved(dialog):
    choose(dialog, keys.COMBINATION, ("shift",), "A")
    save(dialog)
    assert dialog.said and "needs Control" in dialog.said[0]
    assert dialog.voice_key == keys.DEFAULT


def test_a_taken_combination_is_refused(dialog, monkeypatch):
    from voice import trigger

    monkeypatch.setattr(trigger, "probe",
                        lambda voice_key, role: "already used by another program")
    choose(dialog, keys.COMBINATION, ("ctrl", "alt"), "F9")
    save(dialog)
    assert dialog.said == ["already used by another program"]
    assert dialog.voice_key == keys.DEFAULT


def test_a_free_combination_is_saved(dialog, monkeypatch):
    from voice import trigger

    monkeypatch.setattr(trigger, "probe", lambda voice_key, role: None)
    choose(dialog, keys.COMBINATION, ("win", "shift"), "F9")
    save(dialog)
    assert not dialog.said
    assert dialog.voice_key.label() == f"{LABEL['win']}+Shift+F9"


def test_with_voice_switched_off_the_key_is_saved_unasked(dialog,
                                                          monkeypatch):
    from voice import trigger

    def refuse(voice_key, role):
        raise AssertionError("probed with nothing to use the key")

    monkeypatch.setattr(trigger, "probe", refuse)
    dialog.voice_input_check.SetValue(False)
    dialog.assistant_check.SetValue(False)
    choose(dialog, keys.COMBINATION, ("ctrl", "alt"), "F9")
    save(dialog)
    assert not dialog.said
    assert dialog.voice_key.label() == f"Control+{LABEL['alt']}+F9"


@double_taps
def test_a_double_tap_is_never_probed(monkeypatch):
    # The Tools menu's voice switch asks the same question as Save, with no
    # dialog: a double tap cannot be taken by another program.
    from voice import trigger

    def refuse(voice_key, role):
        raise AssertionError("a double tap was probed")

    monkeypatch.setattr(trigger, "probe", refuse)
    assert trigger.why_unavailable(keys.make(keys.DOUBLE_CONTROL, (), "")) == ""


def test_the_microphone_timings_open_at_their_defaults_and_save(dialog):
    import settings

    assert dialog.mic_quiet_after == settings.MIC_QUIET_AFTER.default
    assert dialog.mic_wait_for_speech == settings.MIC_WAIT_FOR_SPEECH.default
    dialog.quiet_after_choice.SetSelection(
        settings.MIC_QUIET_AFTER.choices.index(0))
    dialog.wait_for_speech_choice.SetSelection(
        settings.MIC_WAIT_FOR_SPEECH.choices.index(10))
    save(dialog)
    assert (dialog.mic_quiet_after, dialog.mic_wait_for_speech) == (0, 10)


# ---- the listen lock key ----------------------------------------------------

def choose_lock(dialog, kind, mods=(), key="Space"):
    dialog.lock_key_choice.SetSelection(keys.LOCK_KINDS.index(kind))
    for name, check in dialog.lock_mod_checks.items():
        check.SetValue(name in mods)
    dialog.lock_press_choice.SetSelection(keys.KEY_NAMES.index(key))
    dialog._sync_enabled()


@double_taps
def test_the_lock_key_opens_at_its_default_with_its_own_kinds(dialog):
    assert dialog.lock_key == keys.LOCK_DEFAULT
    assert dialog.lock_key_choice.GetStringSelection() == \
        keys.KIND_LABELS[keys.LOCK_DEFAULT.kind]
    choose(dialog, keys.DOUBLE_CONTROL)
    choose_lock(dialog, keys.SHIFT_DOUBLE_CONTROL)
    assert not dialog.lock_press_choice.IsEnabled()
    choose_lock(dialog, keys.COMBINATION, ("ctrl",))
    assert dialog.lock_press_choice.IsEnabled()
    # The voice key's own combination controls are not touched.
    assert not dialog.voice_press_choice.IsEnabled()


def test_a_lock_key_the_same_as_the_voice_key_is_refused(dialog, monkeypatch):
    from voice import trigger

    monkeypatch.setattr(trigger, "probe", lambda voice_key, role: None)
    choose(dialog, keys.COMBINATION, ("ctrl", "alt"), "F9")
    choose_lock(dialog, keys.COMBINATION, ("ctrl", "alt"), "F9")
    save(dialog)
    assert dialog.said and "already the voice key" in dialog.said[0]
    assert dialog.lock_key == keys.LOCK_DEFAULT
    assert dialog.voice_key == keys.DEFAULT


def test_swapping_the_two_keys_is_not_a_clash_with_another_program(
        dialog, monkeypatch):
    """The background Claudio holds both, so the system reports each as
    taken."""
    from voice import trigger

    monkeypatch.setattr(trigger, "probe", lambda voice_key, role: "taken")
    first = keys.VoiceKey(keys.COMBINATION, ("ctrl", "alt"), "F8")
    second = keys.VoiceKey(keys.COMBINATION, ("ctrl", "alt"), "F9")
    dialog.voice_key, dialog.lock_key = first, second
    choose(dialog, keys.COMBINATION, second.mods, second.key)
    choose_lock(dialog, keys.COMBINATION, first.mods, first.key)
    save(dialog)
    assert dialog.said == []
    assert (dialog.voice_key, dialog.lock_key) == (second, first)


def test_a_mac_names_its_keys_as_its_keyboard_does(monkeypatch):
    delete = keys.VoiceKey(keys.COMBINATION, ("ctrl",), "Delete")
    monkeypatch.setattr(keys, "_MAC", False)
    assert delete.label() == "Control+Delete"
    monkeypatch.setattr(keys, "_MAC", True)
    # What a Mac calls Delete is Backspace, and is saved as that.
    assert delete.label() == "Control+Forward Delete"
    assert keys.key_label("Backspace") == "Delete"
    assert keys.key_label("Enter") == "Return"
    assert len({keys.key_label(n) for n in keys.KEY_NAMES}) == \
        len(keys.KEY_NAMES)


def test_a_taken_lock_combination_is_refused_in_its_own_words(dialog,
                                                              monkeypatch):
    from voice import trigger

    probed = []

    def probe(voice_key, role):
        probed.append(role)
        return "taken" if role is keys.LOCK else None

    monkeypatch.setattr(trigger, "probe", probe)
    choose_lock(dialog, keys.COMBINATION, ("ctrl", "win"), "F8")
    save(dialog)
    assert dialog.said == ["taken"] and probed == [keys.LOCK]


@double_taps
def test_the_lock_settings_save(dialog, monkeypatch):
    import settings
    from voice import trigger

    monkeypatch.setattr(trigger, "probe", lambda voice_key, role: None)
    choose_lock(dialog, keys.CONTROL_DOUBLE_SHIFT)
    dialog.lock_quiet_after_choice.SetSelection(
        settings.LOCK_QUIET_AFTER.choices.index(10))
    dialog.lock_idle_choice.SetSelection(settings.LOCK_IDLE.choices.index(0))
    save(dialog)
    assert not dialog.said
    assert dialog.lock_key.kind == keys.CONTROL_DOUBLE_SHIFT
    assert (dialog.lock_quiet_after, dialog.lock_idle) == (10, 0)
