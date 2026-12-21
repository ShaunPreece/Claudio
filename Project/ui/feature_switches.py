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
import features
import remote_names
import settings
from system_names import ASSISTANT_READERS, COMPUTER, OS_NAME, SYSTEM_VOICE
from ui import voice_setup
from ui.choice_dialog import choose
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
    `told`: the download window has said how to use the assistant.
    `voice`: the assistant's voice the user has just chosen, to be saved, or
    None. `cancelled`: they cancelled that choice, so the assistant stays
    off."""
    outcome: str
    told: bool
    voice: str | None = None
    cancelled: bool = False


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
    if voice.cancelled:
        assistant_on = False
    if voice.voice is not None:
        # Before the switch, which starts the background that reads it.
        settings.save({settings.ASSISTANT_VOICE: voice.voice})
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
    are the ones about to be saved. A `voice` of None, never chosen, is
    asked for first when the assistant is being switched on: the natural
    default would otherwise download 350 megabytes on a machine that may be
    too slow to speak in it."""
    saved = settings.read_all()
    new_assistant = assistant_on and (
        first_run or not settings.ASSISTANT.get(saved))
    new_input = voice_input and (
        first_run or not settings.VOICE_INPUT.get(saved))
    if not (new_assistant or new_input):
        return VoiceSetup(voice_setup.NOT_NEEDED, False)
    chosen = None
    cancelled = False
    if new_assistant and voice is None:
        chosen = ask_voice(parent)
        if chosen is None:
            cancelled = True
            new_assistant = False
            if not new_input:
                return VoiceSetup(voice_setup.NOT_NEEDED, False,
                                  cancelled=True)
        voice = chosen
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
                      new_assistant and outcome == voice_setup.READY,
                      chosen, cancelled)


def offer_natural_voice(parent, assistant_on, voice, model, setup):
    """After saving App settings: the assistant was already on, and the voice
    saved is a natural one that is not on disk, so until it is the
    assistant answers in the system voice. Offer the download rather than
    leave that to be found out at the next answer. `setup` is
    `set_up_voice`'s answer for the same save, whose window has already
    fetched it when the assistant was only now switched on. Returns
    whether the download window ran."""
    if (not assistant_on or setup.outcome != voice_setup.NOT_NEEDED
            or kokoro.voice_from_setting(voice) is None
            or kokoro.is_downloaded()):
        return False
    if wx.MessageBox(
            f"Claude's natural voice is not on this {COMPUTER} yet, so the "
            f"{SYSTEM_VOICE} answers instead. Download it now, about "
            f"{kokoro.DOWNLOAD_MB} megabytes?",
            "Claude's natural voice", wx.YES_NO | wx.ICON_QUESTION,
            parent) != wx.YES:
        return False
    voice_setup.run(parent, True, model,
                    "Downloaded. Claude answers in its natural voice from "
                    "the next sentence.")
    return True


def voice_choices():
    """(setting, label) for the question `ask_voice` puts, lightest last."""
    natural = kokoro.setting_for(kokoro.DEFAULT_VOICE)
    download = ("" if kokoro.is_downloaded()
                else f", and a {kokoro.DOWNLOAD_MB} megabyte download")
    choices = [
        (natural, "Natural voice: sounds the most like a person. Needs a "
                  f"fast {COMPUTER}{download}."),
        (kokoro.WINDOWS_DEFAULT,
         f"{OS_NAME} voice: works on any {COMPUTER}, including slower ones. "
         "Nothing to download."),
    ]
    if features.ASSISTANT_THROUGH_READER:
        # Narrator is named because "your screen reader" includes it to a
        # Narrator user, and it has no way for an app to speak through it.
        choices.append((kokoro.SCREEN_READER,
                        f"Your screen reader, {ASSISTANT_READERS}: works on "
                        f"any {COMPUTER}. Moving around in another app stops "
                        "Claude's answer. Narrator cannot speak Claude's "
                        f"answers, so with Narrator the {SYSTEM_VOICE} "
                        "answers instead."))
    return choices


def ask_voice(parent):
    """The voice the user chooses for the assistant, or None for Cancel."""
    choices = voice_choices()
    index = choose(parent,
                   "Which voice should Claude answer in? You can change it "
                   "later in App settings, on the Voice Assistant tab.",
                   "Claude's voice", [label for _value, label in choices])
    return None if index is None else choices[index][0]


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
