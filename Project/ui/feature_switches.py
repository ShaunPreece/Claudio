"""Switching the background features on and off: the Project Launcher, the Voice
Assistant and voice input. Used by first-run setup, the Tools menu and App
settings, so none of it needs a main window: `parent` is whichever window the
download window belongs to, and `report` is how that window tells the user.

A voice feature's download runs here, in a window, BEFORE the background is
told of the switch. A download the background starts itself is spoken over the
screen reader, and its failure is easily missed.
"""

from typing import NamedTuple

import wx

import background
import remote_names
import settings
from ui import voice_setup
from voice import keys as voice_keys
from voice import kokoro


class SwitchChange(NamedTuple):
    """The switches before saving: their new values (launcher, assistant,
    voice input), the settings to save and what to tell the user."""
    after: tuple
    changes: dict
    note: str


class VoiceSetup(NamedTuple):
    """`outcome` is `voice_setup`'s (NOT_NEEDED when no window opened).
    `told`: the download window has said how to use the assistant."""
    outcome: str
    told: bool


def apply(parent, launcher_on, assistant_on, voice_input=None,
          first_run=False, report=None, start=True):
    """Turn the switches to these, download what a voice feature now needs,
    save, and bring the background into line. `voice_input` None keeps it as
    it is, for the callers that offer only the other two. `first_run`: setup
    is asking, so a voice feature left on counts as switched on. `report(problem,
    note)` is called on the GUI thread once the background has been told:
    `problem` is None unless something failed, and `note` says what changed. `start` False
    sets the sign-in entry without starting the background, for setup with
    Claude Code not installed. Returns the `VoiceSetup`."""
    saved = settings.read_all()
    if voice_input is None:
        voice_input = settings.VOICE_INPUT.get(saved)
    voice = set_up_voice(parent, assistant_on, voice_input,
                         settings.ASSISTANT_VOICE.get(saved),
                         settings.VOICE_MODEL.get(saved),
                         voice_keys.saved(all_saved=saved), first_run)
    switches = change(launcher_on, assistant_on, voice_input, voice.told)
    if switches is not None:
        settings.save(switches.changes)
        bring_into_line(switches, report, start)
    return voice


def bring_into_line(switches, report=None, start=True):
    """Once `switches` are saved: the sign-in entry and a running background
    follow them. `report` and `start` as for `apply`."""
    def done(problem):
        if report is not None:
            wx.CallAfter(report, problem, switches.note)

    background.bring_into_line(*switches.after, on_done=done, start=start)


def set_up_voice(parent, assistant_on, voice_input, voice, model, key,
                 first_run=False):
    """Before a voice feature is switched on: download what it needs, in a
    window of its own. Only a switch being turned on asks, or every voice
    feature left on at `first_run`, so saving settings with a file still
    missing does not open the window each time. `voice`, `model` and `key`
    are the ones about to be saved."""
    saved = settings.read_all()
    new_assistant = assistant_on and (
        first_run or not settings.ASSISTANT.get(saved))
    new_input = voice_input and (
        first_run or not settings.VOICE_INPUT.get(saved))
    if not (new_assistant or new_input):
        return VoiceSetup(voice_setup.NOT_NEEDED, False)
    lines = ["Downloaded."]
    if voice_input:
        lines.append(f"With a Claudio window in front, {key.press()} and "
                     "say your message, and it goes in as if you had "
                     "typed it.")
    if new_assistant:
        lines.append(f"The Voice Assistant starts when you press "
                     f"Continue. Then, when a Claudio window is not in "
                     f"front, {key.press()} "
                     f"to talk to Claude, and {key.again()} when you "
                     "have finished.")
    natural = (new_assistant
               and kokoro.voice_from_setting(voice) is not None)
    outcome = voice_setup.run(parent, natural, model, " ".join(lines))
    return VoiceSetup(outcome,
                      new_assistant and outcome == voice_setup.READY)


def change(launcher_on, assistant_on, voice_input=None, told=False):
    """What turning the switches to these changes, or None if nothing
    does. `voice_input` None keeps it as it is. `told`: the voice download
    window has already said how to use the assistant."""
    saved = settings.read_all()
    before = (settings.PROJECT_LAUNCHER.get(saved),
              settings.ASSISTANT.get(saved),
              settings.VOICE_INPUT.get(saved))
    if voice_input is None:
        voice_input = before[2]
    after = (bool(launcher_on), bool(assistant_on), bool(voice_input))
    if after == before:
        return None
    notes = []
    if after[0] != before[0]:
        notes.append(
            "The Project Launcher is on and starts whenever you sign in. "
            "On your phone, it appears under Code as "
            f"{remote_names.launcher_name()}." if after[0]
            else "The Project Launcher is off.")
    if after[1] != before[1]:
        if not after[1]:
            notes.append("The Voice Assistant is off.")
        elif told:
            notes.append("The Voice Assistant is on. It starts whenever "
                         "you sign in.")
        else:
            notes.append("The Voice Assistant is starting, and you will "
                         "hear when it is ready. It starts whenever you "
                         "sign in.")
    if after[2] != before[2]:
        notes.append(
            "Speaking into the Claudio window in front is on."
            if after[2] else
            "Speaking into the Claudio window in front is off.")
    return SwitchChange(
        after,
        background.switch_changes(*after, announce=not told),
        " ".join(notes))
