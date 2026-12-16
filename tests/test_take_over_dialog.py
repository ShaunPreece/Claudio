"""The take-over dialog can be built at all.

It is built inside `wx.CallAfter`, where an exception in the constructor
reaches only crash.log, so a layout assertion there makes take over silently
do nothing. Built hidden here: nothing is shown and focus does not move.
"""

import pytest


wx = pytest.importorskip("wx")

pytestmark = pytest.mark.usefixtures("no_focus")

from helpers import heard_name  # noqa: E402
from ui.take_over_dialog import TakeOverDialog  # noqa: E402


def test_the_dialog_builds(app):
    dialog = TakeOverDialog(None, "Enter what you'd like me to do next.")
    try:
        assert dialog.FindWindow(wx.ID_OK) is not None
        assert dialog.FindWindow(wx.ID_CANCEL) is not None
    finally:
        dialog.Destroy()


def test_the_prompt_is_the_label_of_the_box(app):
    # Windows names an edit box after the static text just before it, and Tab
    # never lands on that text, so the prompt is heard only as the box's name.
    prompt = "Enter what you'd like me to do instead of: click Save."
    dialog = TakeOverDialog(None, prompt)
    try:
        assert " ".join(heard_name(dialog.entry).split()).startswith(prompt)
    finally:
        dialog.Destroy()
