"""A mode set for one conversation is not saved, and the next conversation
opens in the mode chosen in the menu."""

import settings
from ui import model_menus


class FakeEngine:
    def __init__(self):
        self.modes = []

    def set_permission_mode(self, mode):
        self.modes.append(mode)


class FakeTranscript:
    def announce(self, _text):
        pass


class FakeFrame:
    def __init__(self):
        self.engine = FakeEngine()
        self.transcript = FakeTranscript()

    def refresh_status_fields(self):
        pass


def _menus(saved, setting=settings.PERMISSION_MODE, mode="default"):
    """Menus over `saved`, the `saved_settings` fixture."""
    saved[setting] = mode
    return model_menus.ModelMenus(FakeFrame(), setting)


def test_a_mode_for_one_conversation_is_not_carried_on(saved_settings):
    menus = _menus(saved_settings, settings.ASSISTANT_PERMISSION_MODE)

    menus.set_for_conversation("auto")
    assert menus.frame.engine.modes == ["auto"]
    assert menus.mode == "auto"
    assert saved_settings["assistant_permission_mode"] == "default"
    assert menus.opening_mode() == "default"
    assert menus.mode == "default"


def test_toggle_bypass_needs_the_confirmation(monkeypatch, saved_settings):
    menus = _menus(saved_settings)
    monkeypatch.setattr(menus, "_confirm_mode", lambda mode: False)
    menus.toggle_bypass()
    assert menus.mode == "default"
    assert menus.frame.engine.modes == []

    monkeypatch.setattr(menus, "_confirm_mode", lambda mode: True)
    menus.toggle_bypass()
    assert menus.mode == "bypassPermissions"


def test_toggle_bypass_returns_to_manual_without_asking(monkeypatch,
                                                        saved_settings):
    menus = _menus(saved_settings)
    menus.mode = "bypassPermissions"
    monkeypatch.setattr(menus, "_confirm_mode",
                        lambda mode: (_ for _ in ()).throw(AssertionError("asked")))
    menus.toggle_bypass()
    assert menus.mode == "default"
    assert menus.frame.engine.modes == ["default"]


def test_a_refused_mode_goes_back_to_the_one_in_force(monkeypatch,
                                                       saved_settings):
    menus = _menus(saved_settings, mode="auto")
    monkeypatch.setattr(menus, "_confirm_mode", lambda mode: True)
    menus.toggle_bypass()
    assert saved_settings["permission_mode"] == "bypassPermissions"

    menus.mode_refused("bypassPermissions", "auto", "Cannot set permission mode.")
    assert menus.mode == "auto"
    # Unsaved too, or every new window would open in a mode it cannot take.
    assert saved_settings["permission_mode"] == "auto"


def test_a_refusal_for_one_conversation_saves_nothing(saved_settings):
    menus = _menus(saved_settings, settings.ASSISTANT_PERMISSION_MODE)
    menus.set_for_conversation("bypassPermissions")
    menus.mode_refused("bypassPermissions", "default", "Refused.")
    assert menus.mode == "default"
    assert saved_settings["assistant_permission_mode"] == "default"


def test_a_refusal_overtaken_by_a_later_choice_keeps_it(saved_settings):
    menus = _menus(saved_settings)
    spoken = []
    menus.frame.transcript.announce = spoken.append
    menus.mode = "default"
    menus.mode_refused("auto", None, "Auto mode is disabled by policy.")
    assert menus.mode == "default"
    assert saved_settings["permission_mode"] == "default"
    assert spoken == ["Claude Code refused Auto: Auto mode is disabled by policy."]


def test_the_launcher_keeps_its_own_model(saved_settings):
    saved_settings.update({"model": "opus", "effort": "high"})
    menus = model_menus.ModelMenus(
        FakeFrame(), model_setting=settings.LAUNCHER_MODEL,
        effort_setting=settings.LAUNCHER_EFFORT)
    assert menus.model == "haiku"
    assert menus.effort is None
