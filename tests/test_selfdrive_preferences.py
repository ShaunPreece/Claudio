"""Self Drive's voice, speed and waiting speech live in App settings.

  - A DRIVE READS THE SAVED VALUES through `preferences.options`, both when
    the conversation's driver is built and when App settings changes them.
  - THE SETTINGS PAGE ROUND-TRIPS THEM: what it is given is what it gives
    back, "System default" meaning no voice of our own.
"""

import pytest

import settings
from selfdrive import choices, preferences


wx = pytest.importorskip("wx")


@pytest.mark.usefixtures("saved_settings")
def test_nothing_saved_gives_the_defaults():
    options = preferences.options(mode=choices.SUPERVISED)
    assert options.voice_name is None
    assert options.rate == settings.SELFDRIVE_SPEED.default
    assert options.mode == choices.SUPERVISED


def test_saved_choices_reach_the_options(saved_settings):
    saved_settings[settings.SELFDRIVE_VOICE] = "Microsoft George"
    saved_settings[settings.SELFDRIVE_SPEED] = 7
    options = preferences.options(rehearse=True)
    assert (options.voice_name, options.rate,
            options.rehearse) == ("Microsoft George", 7, True)


def test_the_system_default_label_is_no_voice_of_our_own(saved_settings):
    saved_settings[settings.SELFDRIVE_VOICE] = preferences.SYSTEM_DEFAULT_VOICE
    assert preferences.voice() is None


def test_a_spoiled_speed_falls_back(saved_settings):
    saved_settings[settings.SELFDRIVE_SPEED] = "fast"
    assert preferences.options().rate == settings.SELFDRIVE_SPEED.default


# ---- the settings page -----------------------------------------------------


VOICES = ["Microsoft George", "Microsoft Hazel"]


def save(dialog):
    event = wx.CommandEvent(wx.EVT_BUTTON.typeId, wx.ID_OK)
    dialog._on_save(event)


def test_the_page_gives_back_what_it_was_given(build_settings):
    dialog = build_settings(VOICES, drive_voice="Microsoft Hazel",
                            drive_speed=-2)
    assert dialog.drive_voice_choice.GetStringSelection() == "Microsoft Hazel"
    save(dialog)
    assert (dialog.drive_voice, dialog.drive_speed) == ("Microsoft Hazel",
                                                        -2)


def test_a_missing_assistant_voice_is_kept_not_replaced(build_settings):
    # Uninstalled, or Windows speech could not list it: item 0 is a natural
    # voice, and saving would store it without the user choosing it.
    dialog = build_settings(VOICES, assistant_voice="Microsoft Zira")
    assert (dialog.assistant_voice_choice.GetStringSelection()
            == "Microsoft Zira")
    save(dialog)
    assert dialog.assistant_voice == "Microsoft Zira"


def test_the_system_default_is_saved_as_none(build_settings):
    dialog = build_settings(VOICES, drive_voice=None)
    assert dialog.drive_voice_choice.GetSelection() == 0
    save(dialog)
    assert dialog.drive_voice is None


def test_an_uninstalled_voice_is_kept_rather_than_changed(build_settings):
    dialog = build_settings(VOICES, drive_voice="Microsoft David")
    save(dialog)
    assert dialog.drive_voice == "Microsoft David"
