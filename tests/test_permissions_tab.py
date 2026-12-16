"""App settings' Permissions tab: a button per permission saying whether it
is given, which explains and asks for one that is not."""

import pytest


wx = pytest.importorskip("wx")

import permissions  # noqa: E402
from permission_step import Step  # noqa: E402
from ui import settings_dialog  # noqa: E402


def step(key, granted, agreed=False):
    return Step(key=key, title=key.title(), why="", how="", done="",
                later="", granted=lambda: granted, ask=lambda: None,
                agreed=lambda: agreed)


@pytest.fixture
def tab(build_settings, monkeypatch):
    """App settings on a Mac, its permissions the ones in `given`, with every
    run of the permission flow recorded rather than shown."""
    given = {"microphone": True, "accessibility": False, "documents": None,
             "input_monitoring": False}
    monkeypatch.setattr(permissions, "NEEDED", True)
    monkeypatch.setattr(permissions, "every_step", lambda *args: [
        step(key, value) for key, value in given.items()])
    asked = []

    class Flow:
        def __init__(self, parent, steps, finished, alone=False):
            self.steps, self.finished, self.alone = steps, finished, alone

        def start(self):
            asked.append((self.alone, [s.key for s in self.steps]))
            self.finished()

    monkeypatch.setattr(settings_dialog, "PermissionSetup", Flow)
    said = []
    monkeypatch.setattr(settings_dialog.wx, "MessageBox",
                        lambda message, *args, **kwargs: said.append(message))
    dialog = build_settings(assistant_on=True)
    dialog.given, dialog.asked, dialog.said = given, asked, said
    return dialog


def test_each_button_says_whether_it_is_given(tab):
    labels = {key: button.GetLabel()
              for key, button in tab._permission_buttons.items()}
    assert labels == {
        "microphone": "Microphone: permission granted",
        "accessibility": "Accessibility: permission not granted",
        "documents": "Documents: macOS does not say",
        "input_monitoring": "Input_Monitoring: permission not granted"}


def test_one_not_given_is_explained_and_asked_for_alone(tab):
    tab._on_permission("accessibility")
    assert tab.asked == [(True, ["accessibility"])]


def test_one_given_is_not_asked_for_again(tab):
    tab._on_permission("microphone")
    assert tab.asked == [] and "already has Microphone" in tab.said[0]


def test_the_labels_follow_what_happened(tab, monkeypatch):
    real_start = settings_dialog.PermissionSetup.start

    def allow_then_finish(flow):
        tab.given["accessibility"] = True
        real_start(flow)

    monkeypatch.setattr(settings_dialog.PermissionSetup, "start",
                        allow_then_finish)
    tab._on_permission("accessibility")
    label = tab._permission_buttons["accessibility"].GetLabel()
    assert label == "Accessibility: permission granted"


def test_saving_asks_for_nothing(tab):
    tab._on_save(wx.CommandEvent(wx.EVT_BUTTON.typeId, wx.ID_OK))
    assert tab.asked == []
