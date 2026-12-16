"""App settings' Advanced screen reader page: each switch saved as it was
left.

Built hidden: nothing is shown and focus does not move.
"""

import pytest


wx = pytest.importorskip("wx")

from settings import ENTRY_LINE, NARRATOR_QUIET_CARET  # noqa: E402


PAGE = "Advanced screen reader"


def pages(dialog):
    return [dialog.notebook.GetPageText(n)
            for n in range(dialog.notebook.GetPageCount())]


def test_each_switch_is_saved_as_it_was_left(build_settings):
    dialog = build_settings()
    assert PAGE in pages(dialog)
    dialog._reader_checks[NARRATOR_QUIET_CARET].SetValue(False)
    dialog._on_save(wx.CommandEvent(wx.EVT_BUTTON.typeId, wx.ID_OK))
    assert dialog.reader_switches == {NARRATOR_QUIET_CARET: False,
                                      ENTRY_LINE: True}
