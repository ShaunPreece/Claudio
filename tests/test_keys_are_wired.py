"""Every app-wide key the README and the user guide name is wired to
something, and every command the guide says to type is handled.

A menu accelerator fires wherever focus is in the window. A key is wired when
it is a menu item's accelerator, one of the frame's FRAME_KEYS, or one of the
transcript's own.
"""

import pathlib
import re
import sys

import pytest


wx = pytest.importorskip("wx")

from selfupdate import phrases  # noqa: E402
from ui import main_frame  # noqa: E402


ROOT = pathlib.Path(__file__).resolve().parents[1]

# Handled by each transcript's `_on_char_hook` (`NativeTranscript`, and
# `WebTranscript` on a Mac), which sees every key pressed in the window, not
# only those in the transcript.
TRANSCRIPT_KEYS = {"Ctrl+E", "Ctrl+R"}


def promised():
    """The README's key bullets that use Ctrl or a function key. Plain
    letters, Enter and Escape belong to one control rather than the window."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    keys = re.findall(r"(?m)^- ((?:Ctrl|F\d)[^:\s]*):", readme)
    return {key.replace("Comma", ",") for key in keys}


def menu_keys():
    """Every accelerator written after a tab in a menu label."""
    sources = (ROOT / "Project").rglob("*.py")
    text = "".join(path.read_text(encoding="utf-8") for path in sources)
    text = text.replace("{update_phrases.KEY}", phrases.KEY)
    return set(re.findall(r"\\t((?:Ctrl|Alt|Shift|F\d)[^\"'\\]*)[\"']", text))


@pytest.mark.skipif(sys.platform != "win32",
                    reason="the README promises Windows' keys")
def test_every_promised_key_is_wired():
    wired = (menu_keys() | {key for key, _command in main_frame.FRAME_KEYS}
             | TRANSCRIPT_KEYS)
    assert len(promised()) > 15, "the README's key list has moved"
    assert promised() - wired == set()


# Keys the guide names that belong to one control or to the system rather
# than to the window: copying at the caret in the conversation, and closing;
# on a Mac, select all in a text box, and Quit on the application menu, which
# wx makes itself.
CONTROL_KEYS = {"Ctrl+C", "Alt+F4", "Ctrl+A", "Ctrl+Q"}

# A key with modifiers, or a function key on its own. A letter is a key only
# when no lower case follows it, so "Shift+Enter" is not read as "Shift+E".
_GUIDE_KEY = re.compile(
    r"(?:(?:RawCtrl|Ctrl|Alt|Shift)\+)+(?:F\d{1,2}\b|Comma\b|[A-Z0-9](?![a-z])|[.,])"
    r"|\bF\d{1,2}\b")


def guide_keys():
    """Every key with Ctrl or a function key that the user guide names.
    Plain letters with Shift are the guide's own quick navigation, and Alt
    with a letter is a menu's underlined letter. A Mac's guide is read in
    the spelling the keys are written in: Command is wx's Ctrl there, and
    Control its RawCtrl."""
    from ui.user_guide_dialog import GUIDE

    guide = GUIDE
    if sys.platform == "darwin":
        guide = guide.replace("Command+", "Ctrl+").replace("Control+", "RawCtrl+")
    keys = {key.replace("Comma", ",") for key in _GUIDE_KEY.findall(guide)}
    return {key for key in keys if "Ctrl" in key or re.search(r"F\d", key)}


def voice_keys():
    """The default voice and listen lock keys that are combinations, which
    the guide names and the system, not a menu, delivers (`voice.trigger`).
    Spelled as `guide_keys` reads them."""
    from voice import keys

    found = set()
    for key in (keys.DEFAULT, keys.LOCK_DEFAULT):
        if not key.is_double_tap:
            label = key.label()
            if sys.platform == "darwin":
                label = label.replace("Command+", "Ctrl+").replace(
                    "Control+", "RawCtrl+")
            found.add(label)
    return found


def test_every_key_the_guide_names_is_wired():
    wired = (menu_keys() | {key for key, _command in main_frame.FRAME_KEYS}
             | TRANSCRIPT_KEYS | CONTROL_KEYS | voice_keys())
    assert len(guide_keys()) > 25, "the guide's keys are no longer found"
    assert guide_keys() - wired == set()


def test_the_guide_never_says_a_command_the_window_handles_does_not_work():
    from ui.user_guide_dialog import GUIDE

    sentence = re.search(r"Commands that rely on the\s+terminal's own.*?\.",
                         GUIDE, re.DOTALL)
    assert sentence, "the guide's sentence on commands is no longer found"
    named = set(re.findall(r"/[a-z-]+", sentence.group()))
    assert named, "the sentence no longer names any command"
    assert named & set(main_frame.OWN_COMMANDS) == set()


def test_every_command_the_guide_says_to_type_is_handled():
    # A terminal command the guide says can be typed goes to Claude as an
    # ordinary message unless the window handles it itself.
    from ui.user_guide_dialog import GUIDE

    said = set()
    for run in re.findall(r"\b[Tt]yp(?:e|ing) ((?:/[a-z-]+(?: or )?)+)", GUIDE):
        said |= set(re.findall(r"/[a-z-]+", run))
    assert len(said) > 4, "the guide's typed commands are no longer found"
    assert said - set(main_frame.OWN_COMMANDS) == set()


def test_each_frame_key_parses_to_what_it_says():
    # FromString fails quietly, leaving an entry that fires on nothing.
    for key, _command in main_frame.FRAME_KEYS:
        entry = wx.AcceleratorEntry()
        assert entry.FromString(key)
        if key.startswith("RawCtrl+"):
            # wx prints a raw Control oddly ("Shift+CtrlQ"), so its flag is
            # what is checked.
            assert entry.GetFlags() & wx.ACCEL_RAW_CTRL
        else:
            assert entry.ToString() == key
