"""A mode the CLI refuses at the start is named in the held welcome, not
announced against a welcome that still names the mode asked for. A refused
mode that was only the default is not named, and the mode started in is saved."""

from types import SimpleNamespace

import engine_events as ev
import settings
from ui.main_frame import MainFrame
from ui.model_menus import ModelMenus


def _window():
    announced = []
    frame = SimpleNamespace(
        cwd=r"C:\Projects\Scratch", launcher=False, voice=None,
        _voice_notice="", _welcome_lead="", _mode_refused_at_start=None,
        remote=SimpleNamespace(ended_notice=""),
        history=SimpleNamespace(defer=lambda event: False),
        transcript=SimpleNamespace(announce=announced.append,
                                   focus_input=lambda: None),
        refresh_status_fields=lambda: None)
    frame.models = SimpleNamespace(
        mode="auto", display_model_name=lambda: "Opus", effort_phrase=lambda: "",
        sync=lambda: None, frame=frame, _mode_setting=settings.PERMISSION_MODE)
    frame.models.note_cli_mode = (
        lambda mode, announce=True:
        ModelMenus.note_cli_mode(frame.models, mode, announce))
    frame.models.started_in = (
        lambda mode: ModelMenus.started_in(frame.models, mode))
    frame._welcome_text = lambda: MainFrame._welcome_text(frame)
    frame._voice_input_notice = lambda: ""
    return frame, announced


def test_the_held_welcome_names_a_refused_choice(saved_settings):
    saved_settings["permission_mode"] = "auto"
    frame, announced = _window()
    frame._welcome_msg = frame._welcome_text()
    MainFrame.apply_event(frame, ev.PermissionMode("default"))
    assert announced == []
    assert ("Permission mode: Manual. Claude Code would not start in Auto "
            "here.") in frame._welcome_msg
    MainFrame.speak_held_welcome(frame, focus=False)
    assert "would not start in Auto" in announced[0]
    assert frame._mode_refused_at_start is None
    # Still the choice, for when the account can take it.
    assert saved_settings["permission_mode"] == "auto"


def test_a_refused_default_is_not_named_and_manual_is_saved(saved_settings):
    frame, announced = _window()
    frame._welcome_msg = frame._welcome_text()
    MainFrame.apply_event(frame, ev.PermissionMode("default"))
    assert "Permission mode: Manual." in frame._welcome_msg
    assert "would not start" not in frame._welcome_msg
    assert saved_settings["permission_mode"] == "default"


def test_a_change_after_the_welcome_is_announced(saved_settings):
    frame, announced = _window()
    frame._welcome_msg = None
    MainFrame.apply_event(frame, ev.PermissionMode("plan"))
    assert announced == ["Permission mode is now Plan."]
    assert "permission_mode" not in saved_settings
