"""Every saved setting, declared once: its key in settings.json, its default and
the values it accepts. Code reads a setting through its declaration
(`SPEAK_RESPONSES.get()`), never by key, so two readers cannot disagree about
a default, and a value of the wrong type, as a hand edit can leave, reads as
the default instead of reaching the code.

`save({SETTING: value, ...})` writes any number of settings in one locked
replace of the file, so a dialog saving at OK is saved whole or not at all.
The file is shared by every window and the background process; reading and
writing it is `paths.read_settings` and `paths.save_settings`.

A check that needs another module's knowledge stays with that module: the
permission mode against the modes `model_choice` knows, a sound against the
styles `sounds` has. Those settings are declared here as text, and their one
reader checks them.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Mapping
from typing import Any, overload

import paths
from chat import detail as chat_detail
from voice import models as voice_models


class Setting[T]:
    """One saved value. `accept` returns the value to use for what was read,
    raising TypeError or ValueError for one it cannot take."""

    __slots__ = ("key", "default", "choices", "_accept")

    def __init__(self, key: str, default: T,
                 accept: Callable[[Any], T] | None = None,
                 choices: tuple = ()):
        self.key = key
        self.default = default
        self.choices = choices
        self._accept = accept

    def __repr__(self):
        return f"Setting({self.key!r})"

    def get(self, saved: Mapping[str, Any] | None = None) -> T:
        """The saved value, or the default when nothing usable is saved.
        `saved` is the whole file already read (`read_all`), for a caller
        reading several settings at once."""
        if saved is None:
            saved = read_all()
        if self.key not in saved:
            return self._fresh_default()
        return self.checked(saved[self.key])

    def is_saved(self, saved: Mapping[str, Any] | None = None) -> bool:
        """Whether a value is saved, rather than the default standing in."""
        if saved is None:
            saved = read_all()
        return self.key in saved

    def checked(self, value: Any) -> T:
        """`value` as this setting would read it back: itself if usable,
        otherwise the default."""
        if self._accept is None:
            return value
        try:
            return self._accept(value)
        except (TypeError, ValueError):
            return self._fresh_default()

    def save(self, value: T) -> None:
        save({self: value})

    def _fresh_default(self) -> T:
        # A list or dict default is copied, so a caller that changes what it
        # was given cannot change the default for everyone after it.
        return copy.copy(self.default)


def read_all() -> dict[str, Any]:
    """Every saved setting, for `Setting.get(saved)`. An unreadable file
    reads as empty, so every setting reads as its default."""
    return paths.read_settings() or {}


def save(changes: Mapping[Setting, Any]) -> None:
    """Write every setting in `changes` in one locked replace of the file."""
    paths.save_settings({setting.key: value
                         for setting, value in changes.items()})


# ---- what each kind of setting accepts ------------------------------------

def _is(kind: type) -> Callable[[Any], Any]:
    def accept(value):
        # bool is an int to isinstance, and True is never a number of seconds.
        if not isinstance(value, kind) or (kind is not bool
                                           and isinstance(value, bool)):
            raise TypeError(value)
        return value
    return accept


def _number(value: Any) -> int:
    if isinstance(value, bool):
        raise TypeError(value)
    return int(value)


def _timestamp(value: Any) -> float:
    # A time cleared by an older version is saved as "", which float refuses,
    # so it reads as never.
    if isinstance(value, bool):
        raise TypeError(value)
    return float(value)


def _one_of(choices: tuple) -> Callable[[Any], Any]:
    def accept(value):
        if isinstance(value, bool) or value not in choices:
            raise ValueError(value)
        return value
    return accept


def flag(key: str, default: bool) -> Setting[bool]:
    return Setting(key, default, _is(bool))


def number(key: str, default: int) -> Setting[int]:
    return Setting(key, default, _number)


def timestamp(key: str) -> Setting[float]:
    """Epoch seconds, 0.0 for never."""
    return Setting(key, 0.0, _timestamp)


@overload
def text(key: str) -> Setting[str | None]: ...
@overload
def text(key: str, default: str) -> Setting[str]: ...


def text(key, default=None):
    return Setting(key, default, _is(str))


def choice(key: str, choices: tuple, default: Any) -> Setting[Any]:
    return Setting(key, default, _one_of(choices), choices)


def listing(key: str, default: list | None = None) -> Setting[list | None]:
    return Setting(key, default, _is(list))


def mapping(key: str) -> Setting[dict]:
    return Setting(key, {}, _is(dict))


# ---- the conversation window ----------------------------------------------

SPEAK_RESPONSES = flag("speak_responses", True)
# How much of Claude's working the conversation shows. Read through
# `tool_detail`, which falls back to RESPONSES_ONLY.
TOOL_DETAIL = choice("tool_detail", chat_detail.DETAIL_LEVELS,
                     chat_detail.RESPONSES)
# The on/off of earlier versions, read only while no TOOL_DETAIL is saved.
RESPONSES_ONLY = flag("responses_only", True)
SHOW_THINKING = flag("show_thinking", True)
SHOW_PATH_IN_TITLE = flag("show_path_in_title", False)
SHOW_STATUS_BAR = flag("show_status_bar", True)
# Whether the screen reader reads a sent message back (`features.SPEAK_SENT`,
# `chat_control.empty_sent`), read at each send.
SPEAK_SENT = flag("speak_sent", False)
# "system", "light" or "dark" (`window_chrome.THEME_CHOICES`). "system" is
# kept as chosen, not resolved, so it goes on following the system.
THEME = text("theme", "system")
# Width and height in pixels, restored when the window is not maximised.
WINDOW_SIZE = listing("window_size")
WINDOW_MAXIMISED = flag("window_maximised", True)
STREAM_LOG = flag("stream_log", False)
FOCUS_LOG = flag("focus_log", False)
# The words heard and spoken by voice kept in voice.log (`voice.voice_log`).
VOICE_TEXT_LOG = flag("voice_text_log", False)
# Set once the voice logs written before VOICE_TEXT_LOG existed are deleted.
VOICE_LOG_CLEARED = flag("voice_log_cleared", False)

# How the conversation works around each screen reader, read at each caret
# move. What each one is for: `native_transcript.READER_SWITCHES`.
NARRATOR_QUIET_CARET = flag("narrator_quiet_caret", True)
ENTRY_LINE = flag("entry_line", True)

# ---- sound cues, followed across processes by `sounds` --------------------

SOUND_CUES = flag("sound_cues", True)
# "normal", "half" or "silent" (`sounds`), when no Claudio window is in front.
BACKGROUND_AUDIO = text("background_audio", "half")
# Cue key to on or off. A cue missing from it is on.
CUE_ENABLED = mapping("cue_enabled")
THINKING_STYLE = text("thinking_style")

# ---- Claude: permission mode, model and effort ----------------------------
#
# The voice assistant keeps its own permission mode: away from the screen,
# its spoken approvals are the only safeguard, so it must not inherit a mode
# such as Bypass permissions chosen for project windows. The Project Launcher
# keeps its own model and effort, since it only lists and opens projects and
# so runs on the smallest model whatever the projects use. A model is an
# alias, a pinned id, or None for the CLI's own default; an effort of None
# leaves it to Claude Code.
#
# Both modes default to Auto, which an account or policy can refuse;
# `ModelMenus.started_in` then saves the mode Claude Code started in.

PERMISSION_MODE = text("permission_mode", "auto")
ASSISTANT_PERMISSION_MODE = text("assistant_permission_mode", "auto")
MODEL = text("model")
LAUNCHER_MODEL = text("project_launcher_model", "haiku")
EFFORT = text("effort")
LAUNCHER_EFFORT = text("project_launcher_effort")
# Model choice to the concrete id it last resolved to (`model_choice`).
RESOLVED_MODEL_CACHE = mapping("resolved_model_cache")

# ---- projects -------------------------------------------------------------

PROJECTS_ROOT = text("projects_root")
# The .lnk Claudio made for the projects folder, and the folder it pinned
# (`folder_links`), so both can follow the folder when it changes.
PROJECTS_SHORTCUT = text("projects_shortcut")
PROJECTS_PINNED = text("projects_pinned")
# Set once the sign-in step has been offered. Named for onboarding as a
# whole; renaming it would ask every existing install to sign in again.
SIGN_IN_OFFERED = flag("onboarding_complete", False)

# ---- Remote Control and the phone -----------------------------------------

# This computer's name on the phone, or "" for the system's own name.
PC_NAME = text("pc_name")
REMOTE_CONTROL_EXPLAINED = flag("remote_control_explained", False)

# ---- the background Claudio -----------------------------------------------

# The launcher's only switch. Never inferred from the sign-in Run value, which
# the assistant also sets.
PROJECT_LAUNCHER = flag("project_launcher", False)
# The stored name is the one from when the assistant and voice were a single
# feature, so an existing user's switch survives the upgrade as the assistant.
ASSISTANT = flag("background_voice", False)
# Speaking into whichever Claudio window is in front. On unless turned off:
# it is a way of talking to a window, like typing, not a feature to find.
VOICE_INPUT = flag("voice_input", True)
# Cleared until a window has named the voice key in its welcome. Being on by
# default, voice input is never switched on, so nothing else would ever
# mention that the key exists. See `MainFrame._voice_input_notice`.
VOICE_INPUT_TOLD = flag("voice_input_told", False)
# Set when the assistant is switched on, cleared by the background Claudio
# once its voice is ready, so "the assistant is ready" is said after switching
# it on and not at every sign-in.
VOICE_WELCOME = flag("voice_welcome_pending", False)
# None for `background.assistant_folder`'s own, in Documents.
ASSISTANT_FOLDER = text("assistant_folder")

# ---- voice ----------------------------------------------------------------

VOICE_MODEL = choice("voice_model", voice_models.MODELS,
                     voice_models.DEFAULT_MODEL)
# A Kokoro voice or a system voice name; None for Kokoro's default.
ASSISTANT_VOICE = text("voice_assistant_voice")
ASSISTANT_RATE = number("voice_assistant_rate", 4)
# Minutes without a turn after which the next spoken request starts a new
# conversation, 0 for never. See `VoiceTurns._quiet_too_long`.
ASSISTANT_FRESH_AFTER = choice("voice_assistant_fresh_after",
                               (15, 30, 60, 120, 0), 30)
# Seconds after which the microphone closes by itself, 0 for only at the
# voice key. See `voice.endpoint.EndOfSpeech`. Under 3 seconds, a pause to
# think mid-request closes it.
MIC_QUIET_AFTER = choice("voice_mic_quiet_after", (2, 3, 4, 5, 8, 0), 3)
MIC_WAIT_FOR_SPEECH = choice("voice_mic_wait_for_speech",
                             (5, 8, 10, 15, 0), 5)
# Seconds of quiet that end an utterance in the listen lock. Somebody
# narrating as they work pauses mid-thought, and each pause would be a prompt
# of its own, hence the longer choices.
LOCK_QUIET_AFTER = choice("voice_lock_quiet_after", (2, 3, 4, 5, 8, 10), 3)
# Minutes without speech after which the listen lock ends, 0 for never.
LOCK_IDLE = choice("voice_lock_idle", (15, 30, 60, 120, 0), 30)
# Whether each listen lock starts by explaining itself, headphones first.
LOCK_EXPLAIN = flag("voice_lock_explain", True)
# Claudio has offered, once, to have macOS let it stop the screen reader
# (`stop_reader_permission`).
STOP_READER_OFFERED = flag("stop_reader_offered", False)
# Claudio has offered, once, to hear when the screen reader goes quiet
# (`reader_audio_permission`), and whether the user agreed. Agreed is
# Claudio's own record: the system offers no way to read its answer.
READER_AUDIO_OFFERED = flag("reader_audio_offered", False)
READER_AUDIO_ALLOWED = flag("reader_audio_allowed", False)
# Setup's permissions step has been through, so a setup left during it
# carries on there (`ui.permission_setup`).
PERMISSIONS_OFFERED = flag("permissions_offered", False)
# What setup has done so far (`ui.welcome_window.SetupRecord`), kept while it
# is under way: macOS quits Claudio to apply Screen Recording, and the
# reopened setup carries on with its summary whole. Empty once the summary
# has opened.
SETUP_PROGRESS = mapping("setup_progress")

# The voice key and the listen lock key, each as its kind, modifiers and key
# name. No defaults here: `voice.keys.saved` checks the three together and
# falls back to the role's default key when they do not make a usable one.
VOICE_KEY_KIND = text("voice_key")
VOICE_KEY_MODS = listing("voice_key_mods")
VOICE_KEY_NAME = text("voice_key_name")
LOCK_KEY_KIND = text("listen_lock_key")
LOCK_KEY_MODS = listing("listen_lock_key_mods")
LOCK_KEY_NAME = text("listen_lock_key_name")

# ---- Self Drive -----------------------------------------------------------

SELFDRIVE_FROM_CHAT = flag("selfdrive_from_chat", True)
# A mode in `selfdrive.choices.MODES`; None leaves the drive's own default.
SELFDRIVE_CHAT_MODE = text("selfdrive_chat_mode")
# A system voice name, or `selfdrive.choices.SYSTEM_DEFAULT_VOICE`.
SELFDRIVE_VOICE = text("selfdrive_voice")
SELFDRIVE_SPEED = number("selfdrive_speed", 3)

# ---- updates --------------------------------------------------------------
#
# Claudio's own update settings are `app_update_*`; `last_update_check` is
# Claude Code's, and the two must never be read for each other.

CLAUDE_LAST_UPDATE_CHECK = timestamp("last_update_check")
APP_UPDATE_AT_START = flag("app_update_at_start", True)
# The schedule in days that an older version saved in place of
# APP_UPDATE_AT_START, where 0 was "only when I ask". Read, never written.
APP_UPDATE_OLD_SCHEDULE = number("app_update_days", 1)
APP_UPDATE_LAST_CHECKED = timestamp("app_update_last_checked")
# The version the user chose to skip, "" or None for none.
APP_UPDATE_SKIPPED = text("app_update_skipped")
# "<version>|<installer path>" while Setup runs, "" otherwise, so the launch
# after it can say whether the update took (`AppUpdates`).
APP_UPDATE_INSTALLING = text("app_update_installing", "")


def tool_detail(saved: Mapping[str, Any] | None = None) -> str:
    """The detail level saved, or the one the earlier on/off implies."""
    if saved is None:
        saved = read_all()
    if TOOL_DETAIL.key in saved:
        return TOOL_DETAIL.get(saved)
    return (chat_detail.RESPONSES if RESPONSES_ONLY.get(saved)
            else chat_detail.FULL)
