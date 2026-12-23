"""The Voice Assistant's voice as two choices in App settings."""

import pytest
import wx

import features
from ui.assistant_voices import AssistantVoices
from voice import kokoro


INSTALLED = ["Microsoft George", "Microsoft Hazel"]
HEART = kokoro.setting_for(kokoro.DEFAULT_VOICE)
EMMA = kokoro.setting_for("bf_emma")


@pytest.mark.parametrize("saved, kind, setting", [
    (None, 0, HEART),
    (EMMA, 0, EMMA),
    # A natural voice this version does not have speaks as the default.
    ("kokoro:gone", 0, HEART),
    (kokoro.WINDOWS_DEFAULT, 1, kokoro.WINDOWS_DEFAULT),
    ("Microsoft Hazel", 1, "Microsoft Hazel"),
    ("Microsoft Zira", 1, "Microsoft Zira"),
    (kokoro.SCREEN_READER, 2, kokoro.SCREEN_READER),
])
def test_a_saved_voice_is_found_and_given_back(saved, kind, setting):
    voices = AssistantVoices(saved, INSTALLED, through_reader=True)
    assert (voices.kind_index, voices.setting) == (kind, setting)


def test_each_kind_lists_only_its_own_voices():
    voices = AssistantVoices(None, INSTALLED, through_reader=True)
    assert len(voices.voice_labels) == len(kokoro.VOICES)
    voices.choose_kind(1)
    assert voices.voice_labels[1:] == INSTALLED
    voices.choose_kind(2)
    assert len(voices.voice_labels) == 1


def test_a_voice_is_remembered_while_another_kind_is_looked_at():
    voices = AssistantVoices(EMMA, INSTALLED, through_reader=True)
    voices.choose_kind(1)
    voices.choose_voice(2)
    voices.choose_kind(0)
    assert voices.setting == EMMA
    voices.choose_kind(1)
    assert voices.setting == "Microsoft Hazel"


def test_no_reader_is_offered_where_none_can_speak_the_answers():
    voices = AssistantVoices(None, INSTALLED, through_reader=False)
    assert len(voices.kind_labels) == 2


def _pick(choice, index):
    choice.SetSelection(index)
    event = wx.CommandEvent(wx.EVT_CHOICE.typeId, choice.GetId())
    event.SetEventObject(choice)
    choice.ProcessWindowEvent(event)


@pytest.mark.skipif(not features.ASSISTANT_THROUGH_READER,
                    reason="no screen reader speaks the answers here")
def test_the_page_follows_what_claude_speaks_with(build_settings):
    dialog = build_settings(INSTALLED, assistant_on=True, assistant_voice=EMMA)
    speaks, voice = (dialog.assistant_speaks_choice,
                     dialog.assistant_voice_choice)
    assert (speaks.GetSelection(), voice.GetCount()) == (0, len(kokoro.VOICES))
    _pick(speaks, 1)
    assert voice.GetStrings()[1:] == INSTALLED
    _pick(voice, 1)
    # A screen reader's voice and speed are its own.
    _pick(speaks, 2)
    assert not voice.IsEnabled() and not dialog.assistant_rate_spin.IsEnabled()
    assert dialog._chosen_voice() == kokoro.SCREEN_READER
    _pick(speaks, 1)
    assert voice.IsEnabled() and dialog.assistant_rate_spin.IsEnabled()
    assert voice.GetStringSelection() == "Microsoft George"
    dialog._on_save(wx.CommandEvent(wx.EVT_BUTTON.typeId, wx.ID_OK))
    assert dialog.assistant_voice == "Microsoft George"
