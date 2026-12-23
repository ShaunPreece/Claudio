"""The Tools menu's Project Launcher and voice assistant dialogs: what they
say, and which switch they offer. Plus Remote Control's one-time explanation,
which is a dialog for the same reason. Built hidden, never shown."""

import pytest


wx = pytest.importorskip("wx")

pytestmark = pytest.mark.usefixtures("no_focus")

import background  # noqa: E402
from helpers import controls  # noqa: E402
from system_names import SIGN_IN  # noqa: E402
from ui.background_dialog import BackgroundFeatureDialog  # noqa: E402


def built(state, about, action, can_act=True):
    return BackgroundFeatureDialog(None, "Project Launcher", state, about,
                                   action, can_act=can_act)


def labels(dialog):
    return [(child.GetLabel().replace("&", ""), child.IsEnabled())
            for child in controls(dialog) if isinstance(child, wx.Button)]


def test_the_switch_comes_first_and_close_cancels(app):
    dialog = built(background.LAUNCHER_OFF, background.LAUNCHER_ABOUT,
                   "Turn &on Project Launcher")
    try:
        assert labels(dialog) == [("Turn on Project Launcher", True),
                                  ("Close", True)]
        # Escape must close rather than switch: wx maps it to ID_CANCEL.
        assert dialog.GetEscapeId() in (wx.ID_ANY, wx.ID_CANCEL)
    finally:
        dialog.Destroy()


def test_with_no_projects_folder_the_switch_is_unreachable(app):
    """Disabled rather than absent, with the text saying what to do first:
    a missing button is a question with no answer."""
    dialog = built(background.LAUNCHER_OFF, background.LAUNCHER_NO_ROOT,
                   "Turn &on Project Launcher", can_act=False)
    try:
        assert labels(dialog) == [("Turn on Project Launcher", False),
                                  ("Close", True)]
        assert "projects folder" in dialog.text.GetValue()
    finally:
        dialog.Destroy()


def test_with_no_projects_folder_the_state_says_why():
    assert background.launcher_state(False, False) == (
        background.LAUNCHER_UNAVAILABLE)
    assert "no projects to open" in background.launcher_state(True, False)
    assert background.launcher_state(True, True) == background.LAUNCHER_ON
    assert background.launcher_state(False, True) == background.LAUNCHER_OFF


def test_the_state_is_said_in_words_not_shown_as_a_tick(app):
    """The menu item carries no check mark, so the dialog is the only place
    the user learns whether the feature is on."""
    assert background.LAUNCHER_OFF.endswith("is off.")
    assert SIGN_IN in background.LAUNCHER_ON
    assert background.ASSISTANT_OFF.endswith("is off.")
    assert SIGN_IN in background.ASSISTANT_ON


def test_the_launcher_text_says_it_cannot_do_project_work():
    """The confusion the dialog exists for: working a project inside the
    launcher, and reading its permanent Code list entry as a leftover."""
    about = background.LAUNCHER_ABOUT
    assert "only opens projects" in about
    assert "cannot read, change or run anything" in about
    assert "not a conversation left over" in about


def test_remote_controls_explanation_builds_and_says_it_is_once_only(app):
    from ui import remote_control

    dialog = remote_control.explain_dialog(None, copied=True)
    try:
        text = dialog.text.GetValue()
        assert "on the clipboard" in text
        assert "will not appear again" in text
        assert labels(dialog) == [("Close", True)]
    finally:
        dialog.Destroy()
    plain = remote_control.explain_dialog(None, copied=False)
    try:
        assert "clipboard" not in plain.text.GetValue()
    finally:
        plain.Destroy()


def test_the_voice_text_follows_the_saved_key():
    """Written for the key in use, not the default: the sentence is wrong the
    moment somebody changes it."""
    from voice import keys

    double_tap = keys.VoiceKey(kind=keys.DOUBLE_CONTROL)
    combination = keys.VoiceKey(kind=keys.COMBINATION,
                                mods=("ctrl", "shift"), key="Space")
    assert ("Double tap Control, start with Hey Claudio"
            in background.assistant_about(double_tap, 90))
    about = background.assistant_about(combination, 90)
    assert "Press Control+Shift+Space, start with Hey Claudio" in about
    assert "press it again when you have finished" in about
    assert "about 90 megabytes" in about


def _press_switch_then(monkeypatch, on, answers):
    """`ask_voice_assistant` with its switch pressed once for each answer to
    the voice question, then closed. What it returns, and how often it asked."""
    from ui import background_dialog

    asked = []

    def ask_voice(_parent):
        asked.append(True)
        return answers.pop(0)

    def show(dialog):
        ended = []
        dialog.EndModal = ended.append
        while not ended:
            if asked and not answers:
                return wx.ID_CANCEL
            dialog.FindWindow(wx.ID_OK).Command(
                wx.CommandEvent(wx.wxEVT_BUTTON, wx.ID_OK))
        return ended[0]

    monkeypatch.setattr(BackgroundFeatureDialog, "ShowModal", show)
    return (background_dialog.ask_voice_assistant(None, on, ask_voice),
            len(asked))


@pytest.mark.parametrize("on, answers, result", [
    (False, ["windows"], ((True, "windows"), 1)),
    # Back stays in the dialog, where the switch can be pressed again.
    (False, [None, "windows"], ((True, "windows"), 2)),
    (False, [None], ((False, None), 1)),
    # Switching off needs no voice.
    (True, [], ((True, None), 0)),
])
def test_the_voice_is_asked_for_over_the_dialog(app, monkeypatch, on, answers,
                                                result):
    assert _press_switch_then(monkeypatch, on, answers) == result
