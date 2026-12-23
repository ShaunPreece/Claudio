"""The onboarding dialogs can be built, and offer what they should.

Both are opened from `wx.CallAfter`, where an exception in a constructor
reaches only crash.log and onboarding silently stops. Built hidden here:
nothing is shown and focus does not move.
"""

import pytest


wx = pytest.importorskip("wx")

pytestmark = pytest.mark.usefixtures("no_focus")

from helpers import controls  # noqa: E402
from ui.onboarding_dialog import (  # noqa: E402
    OptionalFeaturesDialog,
    ProjectFolderDialog,
)


def _button_labels(dialog):
    return [child.GetLabel().replace("&", "")
            for child in controls(dialog) if isinstance(child, wx.Button)]


def test_the_folder_step_has_no_skip(app):
    dialog = ProjectFolderDialog(None)
    try:
        labels = _button_labels(dialog)
        assert len(labels) == 2
        assert not any("Skip" in label for label in labels)
    finally:
        dialog.Destroy()


def _features(voice_input_on=True, assistant_on=False, launcher_on=False,
              ask_voice=None):
    return OptionalFeaturesDialog(
        None, voice_input_on=voice_input_on, assistant_on=assistant_on,
        launcher_on=launcher_on, voice_input_mb=140, assistant_mb=490,
        key_press="double tap Control", ask_voice=ask_voice)


def test_the_features_start_as_they_are_now(app):
    dialog = _features(assistant_on=True)
    try:
        assert dialog.voice_input_check.GetValue() is True
        assert dialog.assistant_check.GetValue() is True
        assert dialog.launcher_check.GetValue() is False
        assert "140 megabytes" in dialog.voice_input_check.GetToolTipText()
        assert "double tap Control" in (
            dialog.voice_input_check.GetToolTipText())
        assert "490 megabytes" in dialog.assistant_check.GetToolTipText()
        assert _button_labels(dialog) == ["Continue"]
    finally:
        dialog.Destroy()


def _press_escape(dialog):
    ended = []
    dialog.EndModal = ended.append
    event = wx.KeyEvent(wx.wxEVT_CHAR_HOOK)
    event.SetKeyCode(wx.WXK_ESCAPE)
    dialog.ProcessEvent(event)
    return ended


def test_escape_closes_the_folder_step_with_nothing_chosen(app):
    dialog = ProjectFolderDialog(None)
    try:
        assert _press_escape(dialog) == [wx.ID_CANCEL]
        assert dialog.get_choice() == "closed"
    finally:
        dialog.Destroy()


def test_escape_on_the_features_changes_nothing(app):
    dialog = _features()
    try:
        dialog.launcher_check.SetValue(True)
        dialog.voice_input_check.SetValue(False)
        assert _press_escape(dialog) == [wx.ID_CANCEL]
        assert dialog.launcher_on is False
        assert dialog.voice_input_on is True
    finally:
        dialog.Destroy()


def test_back_from_the_voice_question_keeps_the_features_open(app,
                                                              monkeypatch):
    answers = [None, "windows"]
    focused = []
    dialog = _features(ask_voice=lambda _parent: answers.pop(0))
    monkeypatch.setattr(dialog.assistant_check, "SetFocus",
                        lambda: focused.append(True))
    ended = []
    dialog.EndModal = ended.append
    try:
        dialog.assistant_check.SetValue(True)
        dialog.launcher_check.SetValue(True)
        dialog._on_finish(None)
        assert ended == []
        assert focused == [True]
        assert dialog.assistant_check.GetValue()
        assert dialog.launcher_check.GetValue()
        assert dialog.assistant_on is False
        dialog._on_finish(None)
        assert ended == [wx.ID_OK]
        assert dialog.assistant_voice == "windows"
        assert dialog.assistant_on is True
    finally:
        dialog.Destroy()


def test_no_voice_is_asked_for_with_the_assistant_left_off(app):
    asked = []
    dialog = _features(ask_voice=asked.append)
    ended = []
    dialog.EndModal = ended.append
    try:
        dialog._on_finish(None)
        assert asked == []
        assert ended == [wx.ID_OK]
        assert dialog.assistant_voice is None
    finally:
        dialog.Destroy()
