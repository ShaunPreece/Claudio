"""The switches for the background Claudio: the Project Launcher, the assistant
and voice input.

THE SWITCHES DIFFER IN WHAT KEEPS THE PROCESS ALIVE. The launcher and the
assistant are sign-in features: either one on keeps the sign-in entry
(`autostart`), and the background waits in the tray whether or not a window
is open. Voice input is not. It is a way of talking to a Claudio window, so
it runs only while there is one: the first window starts the background and
the last to close ends it, and it never writes the sign-in entry.

The settings file is the record of each switch, and the sign-in entry follows
from the two that are sign-in features.
"""

import os
import sys
import threading

import autostart
import paths
import peers
import settings
from applog import log
from system_names import COMPUTER, SIGN_IN, TRAY


ASSISTANT_FOLDER_NAME = "Claudio Assistant"


# What each background feature is and is not, shared by its Tools menu dialog
# and the matching tab of App settings so the two cannot drift. Read aloud, so
# plain sentences and no symbols that carry meaning only on screen.
LAUNCHER_OFF = "The Project Launcher is off."
LAUNCHER_ON = f"The Project Launcher is on. It starts whenever you {SIGN_IN}."
# The third paragraph is there because the launcher's permanent entry in the
# Code list reads as a conversation left behind by a closed window.
LAUNCHER_ABOUT = (
    f"The Project Launcher lets you start a project on this {COMPUTER} from the Claude "
    f"app on your phone, or from claude.ai/code. It waits in {TRAY}, "
    "and appears in the app under Code as Claudio: Project Launcher "
    f"on, then the name of this {COMPUTER} from the Phone tab of App settings, so the "
    f"launchers on two {COMPUTER}s are told apart. It starts with a list of your "
    "projects.\n\n"
    "Ask it to open a project and that project opens in its own window on "
    f"this {COMPUTER}, appearing in the Code list as Claudio, the project name and "
    f"the name of this {COMPUTER}. "
    "Switch to that one. It is where the work happens.\n\n"
    "The launcher itself only opens projects, and anything else said to it "
    "gets the list again. It cannot read, change or run "
    "anything in them, and nothing said to it is saved with a project. It "
    "stays in the Code list the whole time it is switched on, so it is not a "
    "conversation left over from a window you closed.\n\n"
    f"This {COMPUTER} must stay awake, though a locked screen is fine, and your Claude "
    "account needs Remote Control."
)
# The launcher opens the projects in the projects folder, so without one it
# has nothing to offer and cannot be switched on. One already on can still be
# switched off: it starts at sign-in, and that must never be locked in.
LAUNCHER_NO_ROOT = ("Set a projects folder first, under Project folder "
                    "actions on the Projects menu. The launcher opens the "
                    "projects in it.")
LAUNCHER_UNAVAILABLE = ("The Project Launcher is unavailable until you set "
                        "a projects folder.")
LAUNCHER_ON_NO_ROOT = ("The Project Launcher is on, but has no projects to "
                       "open until you set a projects folder.")


def launcher_state(on, has_root):
    """The launcher's state in one sentence, saying why when it cannot work."""
    if has_root:
        return LAUNCHER_ON if on else LAUNCHER_OFF
    return LAUNCHER_ON_NO_ROOT if on else LAUNCHER_UNAVAILABLE

ASSISTANT_OFF = "The Voice Assistant is off."
ASSISTANT_ON = f"The Voice Assistant is on. It starts whenever you {SIGN_IN}."


def assistant_about(key, download_mb):
    """What the Voice Assistant is, for a `voice.keys.VoiceKey` and what it
    downloads the first time. The key is the saved one, not the default: the
    text is wrong the moment somebody changes it."""
    start = key.press()
    return (
        "The Voice Assistant lets you ask the Assistant something out loud "
        "from anywhere, and it answers out loud. "
        f"{start[0].upper()}{start[1:]}, start with Hey Claudio, as in "
        f"\"Hey Claudio, what time is it?\", and {key.again()} when you have "
        "finished, or the microphone closes itself after a few seconds of "
        "quiet.\n\n"
        "Without Hey Claudio, what you say goes to the project you are "
        "talking to: the Claudio window in front, or from another app, the "
        "last project you spoke to. It answers by itself only when no project "
        "is open, or once you say \"talk to the assistant\".\n\n"
        "It is the same Assistant as the one on the Projects menu, so what "
        "you say and what you type there are one conversation, in one "
        "folder in Documents, where a CLAUDE.md file holds standing "
        "instructions you can edit.\n\n"
        "Switching it on downloads speech recognition, about "
        f"{download_mb} megabytes, the first time. {voice_choice_words()} "
        "The voice and the speed are in App settings, on the Voice Assistant "
        "tab. The voice key and the microphone timings are on the Voice tab."
    )


def assistant_download_mb(model=None):
    """Megabytes the assistant always downloads when it is switched on: the
    speech recognition model `model`, the saved one when None. Its voice is
    asked for as it is switched on (`ui.feature_switches.voice_question`),
    and only a natural voice adds to this: see `voice_choice_words`.

    Imported here rather than at the top: the voice packages are slow to load
    and most windows never reach them."""
    from voice import models

    return models.DOWNLOAD_MB[model or settings.VOICE_MODEL.get()]


def voice_choice_words():
    """The sentence that follows a figure from `assistant_download_mb`, one
    for every window that offers the switch."""
    import features
    from system_names import SYSTEM_VOICES
    from voice import kokoro

    light = (f"{SYSTEM_VOICES} and your screen reader need"
             if features.ASSISTANT_THROUGH_READER else f"{SYSTEM_VOICES} need")
    return (f"The natural voice is another {kokoro.DOWNLOAD_MB} "
            f"megabytes, and needs a fast {COMPUTER} to keep up. {light} "
            "nothing more, and you choose as it is switched on.")


def voice_input_download_mb(model):
    """The size in megabytes of the speech recognition model `model`, which
    voice input needs and downloads if it is not on disk."""
    from voice import models

    return models.DOWNLOAD_MB[model]


def switch_changes(launcher, assistant, voice_input, announce=True):
    """The settings to save for the three switches, as {Setting: value}, so a
    caller can save them in one write with others. Switching the assistant on
    also asks for its "ready" line (`settings.VOICE_WELCOME`), unless
    `announce` is False because the user has already been told how to use
    it."""
    changes = {settings.PROJECT_LAUNCHER: bool(launcher),
               settings.ASSISTANT: bool(assistant),
               settings.VOICE_INPUT: bool(voice_input)}
    if assistant and announce and not settings.ASSISTANT.get():
        changes[settings.VOICE_WELCOME] = True
    return changes


def keep_sign_in_entry():
    """At startup: make sure the sign-in entry the saved switches call for is
    there, and starts this copy. Uninstalling removes the entry and keeps the
    settings, so after a reinstall the switches read as on with nothing to
    start the background at sign-in. An entry can also name another copy (a
    source run, or an install since moved). Installed builds only, or a dev
    window would take the entry from the installed app."""
    if not getattr(sys, "frozen", False):
        return
    saved = settings.read_all()
    if not (settings.PROJECT_LAUNCHER.get(saved) or settings.ASSISTANT.get(saved)
            or autostart.is_enabled()):
        return
    try:
        autostart.set_enabled(True)
    except OSError as exc:
        log(f"could not write the sign-in entry: {exc}", name="background")


def bring_into_line(launcher, assistant, voice_input, on_done, start=True):
    """Once the switches are saved: make the sign-in entry match, and bring a
    running background Claudio into line, starting one if none is running and
    something now wants one, unless `start` is False (Claude Code is not
    installed yet). Asking the running one takes up to a few seconds per
    window that predates the question, so this runs on a thread of its own:
    `on_done(message)` is called there with what to tell the user, or None."""
    # The sign-in entry is for the sign-in features only. Voice input lasts as
    # long as the windows it serves, which are already running.
    wanted = bool(launcher or assistant)

    def work():
        problem = None
        try:
            if wanted != autostart.is_enabled():
                autostart.set_enabled(wanted)
        except OSError as exc:
            problem = (f"Could not change the setting that starts Claudio when "
                       f"you {SIGN_IN}: {exc}")
        if (not peers.reconfigure_background() and start
                and (wanted or voice_input)):
            try:
                autostart.start_now()
            except OSError as exc:
                problem = f"The background Claudio could not be started: {exc}"
        on_done(problem)

    threading.Thread(target=work, name="background-apply", daemon=True).start()


def start_for_window():
    """A Claudio window has opened: wake the background so voice input can
    reach it, starting one if none is running, or if sign-in is set to start
    one and it is missing (`autostart.restores_missing`). The background
    decides for itself what it is still wanted for, so this only has to tell
    it that the set of windows has changed.

    THE ONE PLACE A WINDOW STARTS IT, after the window has registered: a
    second start a moment after the first finds it not yet answering and
    starts another, and a background started before the window registers
    counts no windows and may stand down.

    Off the calling thread: a process that does not answer holds the pipe for
    seconds, and starting one waits for the system to start the process."""
    if not (settings.VOICE_INPUT.get() or autostart.restores_missing()):
        return

    def work():
        if peers.reconfigure_background():
            return
        try:
            autostart.start_now()
        except OSError as exc:
            # The window is already up, and what the background adds is a
            # convenience, so a failure here is not worth a message box at
            # startup.
            log(f"could not start the background: {exc}", name="background")

    threading.Thread(target=work, name="background-start",
                     daemon=True).start()


def reload_running():
    """A background Claudio's voice settings have changed: have it re-read
    them. Off the UI thread, for the same reason as `bring_into_line`."""
    threading.Thread(target=peers.reconfigure_background,
                     name="background-reload", daemon=True).start()


# ---- the assistant's folder -----------------------------------------------

def assistant_folder():
    """The assistant's working folder, created with a starter CLAUDE.md the
    first time. In Documents rather than app data because the CLAUDE.md is
    meant to be found and edited, and not in the projects folder, where it
    would appear in the project list."""
    folder = settings.ASSISTANT_FOLDER.get() or os.path.join(
        paths.documents_dir(), ASSISTANT_FOLDER_NAME)
    os.makedirs(folder, exist_ok=True)
    instructions = os.path.join(folder, "CLAUDE.md")
    if not os.path.exists(instructions):
        with open(instructions, "w", encoding="utf-8") as handle:
            handle.write(STARTER_CLAUDE_MD)
    return folder


STARTER_CLAUDE_MD = f"""\
# Claudio Assistant

Claude reads this file at the start of every assistant conversation, so
anything written here is a standing instruction. Edit it to suit you.

## How you are used

You are a general assistant, for anything outside a specific project. You are
reached either by voice, from whatever the user is doing on this {COMPUTER}, or by
typing in the assistant's own window. A spoken request is answered aloud while
another app is in front of them. Most requests are not about code.

## How to answer

- Keep replies short: plain sentences, and no formatting that means
  something only on screen, since a reply may be read aloud.
- When a task takes several steps, say what you are doing in a few words
  before each step, so the user is never left in silence.
- Before anything that cannot be undone, such as sending, deleting or buying,
  say exactly what you are about to do and wait for a yes.
"""
