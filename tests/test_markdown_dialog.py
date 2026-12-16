"""The user guide's window: markdown shown formatted, with H moving between
headings, and the same first-focus rule as every TextDialog.

Built hidden: nothing is shown and focus does not move.
"""

import inspect

import pytest


wx = pytest.importorskip("wx")

pytestmark = pytest.mark.usefixtures("no_focus")

import features  # noqa: E402
from helpers import tab_stops  # noqa: E402
from ui import markdown_dialog  # noqa: E402
from ui.markdown_dialog import MarkdownDialog  # noqa: E402
from ui.user_guide_dialog import UserGuideDialog  # noqa: E402


DOCUMENT = """\
# The guide

Some words.

## First section

- one
- two

## Second section

The end."""


@pytest.fixture
def dialog(app, monkeypatch):
    """The dialog, with what it says kept in `said` and no screen reader
    reading caret moves by itself."""
    monkeypatch.setattr(markdown_dialog, "reader_rules", lambda: (False, False))
    dlg = MarkdownDialog(None, "A title", "A heading", "&Document:", DOCUMENT,
                         (500, 400))
    dlg.said = []
    dlg.say = lambda sentence, processing=None: dlg.said.append(sentence)
    yield dlg
    dlg.Destroy()


def line_at_caret(dlg):
    _ok, _column, line = dlg.text.PositionToXY(dlg.text.GetInsertionPoint())
    return dlg.text.GetLineText(line)


def test_the_document_is_shown_without_its_markdown(dialog):
    text = dialog.text.GetValue()
    assert text.startswith("The guide")
    assert "#" not in text


def test_h_moves_from_heading_to_heading_and_says_each(dialog):
    dialog.jump("H", 1)
    assert line_at_caret(dialog) == "First section"
    dialog.jump("H", 1)
    assert line_at_caret(dialog) == "Second section"
    dialog.jump("H", 1)
    assert dialog.said == ["First section", "Second section",
                           "No more headings"]
    dialog.jump("H", -1)
    assert line_at_caret(dialog) == "First section"


def test_i_moves_by_list_item(dialog):
    dialog.jump("I", 1)
    dialog.jump("I", 1)
    assert dialog.said[-1].endswith("two")


def test_narrator_reading_the_move_is_not_told_it_again(dialog, monkeypatch):
    monkeypatch.setattr(markdown_dialog, "reader_rules", lambda: (True, True))
    dialog.jump("H", 1)
    assert line_at_caret(dialog) == "First section"
    assert dialog.said == []


def test_the_document_is_the_first_thing_focus_can_land_on(dialog):
    assert tab_stops(dialog)[0] is dialog.text
    assert dialog.text.GetInsertionPoint() == 0


def test_nothing_focuses_the_document_before_the_dialog_is_shown():
    # As TextDialog: focused twice, the opening is read twice.
    assert "SetFocus" not in inspect.getsource(MarkdownDialog)


def test_the_guide_has_a_heading_for_every_section(app):
    dlg = UserGuideDialog(None)
    try:
        names = [h.text for h in dlg.document.headings]
    finally:
        dlg.Destroy()
    assert names[0] == "Claudio user guide"
    assert {"Getting started", "Claude menu", "Help menu"} <= set(names)
    drive = "Self Drive: letting Claude operate an app"
    assert (drive in names) == features.SELF_DRIVE
