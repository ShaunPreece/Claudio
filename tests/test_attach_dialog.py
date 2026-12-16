"""The Insert a file dialog, built hidden: nothing is shown and focus does
not move."""

import concurrent.futures
import os

import pytest


wx = pytest.importorskip("wx")

pytestmark = pytest.mark.usefixtures("no_focus")

from helpers import heard_name, tab_stops  # noqa: E402
from ui.attach_dialog import AttachDialog  # noqa: E402


UI_FOLDER = os.path.join("Project", "ui", "")
PROJECT = r"C:\Users\me\Projects\App"


@pytest.fixture
def dialog(app):
    asked = []
    answers = []

    def ask(query):
        asked.append(query)
        answers.append(concurrent.futures.Future())
        return answers[-1]

    dlg = AttachDialog(None, PROJECT, ask)
    dlg.asked = asked
    dlg.answers = answers
    dlg._run_search(quiet=True)
    yield dlg
    dlg.Destroy()


def test_an_answer_reaches_the_list_through_its_future(app, dialog):
    dialog.answers[-1].set_result(["README.md"])
    app.ProcessPendingEvents()
    assert dialog.list.GetStrings() == ["README.md"]


def test_a_failed_search_is_said(app, dialog, monkeypatch):
    from engine import ControlRequestFailed

    said = []
    monkeypatch.setattr(dialog, "_say", said.append)
    dialog.answers[-1].set_exception(ControlRequestFailed("Claude has stopped."))
    app.ProcessPendingEvents()
    assert said == ["Claude has stopped."]


def test_the_search_box_is_the_first_tab_stop_named_by_its_label(dialog):
    # Windows focuses the first tab stop as the dialog opens, and names an
    # edit box after the static text just before it.
    assert tab_stops(dialog)[0] is dialog.search
    assert heard_name(dialog.search) == "Search the project:"


def test_matches_are_listed_and_the_first_selected(dialog):
    assert dialog.asked == [""]
    dialog.show("", ["README.md", "Project/ui/main_frame.py"])
    assert dialog.list.GetStrings() == [
        "README.md", f"main_frame.py, in {os.path.join('Project', 'ui')}"]
    assert dialog.list.GetSelection() == 0


def test_an_answer_to_an_older_query_is_dropped(dialog):
    dialog.search.ChangeValue("main")
    dialog._run_search()
    dialog.show("", ["README.md"])
    assert dialog.list.GetCount() == 0
    dialog.show("main", ["Project/main.py"])
    assert dialog.list.GetStrings() == ["main.py, in Project"]


def test_choosing_a_folder_searches_inside_it(dialog, monkeypatch):
    ended = []
    monkeypatch.setattr(dialog, "EndModal", ended.append)
    dialog.show("", ["Project/ui" + os.sep])
    dialog._choose()
    assert ended == []
    assert dialog.search.GetValue() == UI_FOLDER
    assert dialog.asked[-1] == UI_FOLDER


def test_choosing_a_file_gives_its_whole_path(dialog, monkeypatch):
    ended = []
    monkeypatch.setattr(dialog, "EndModal", ended.append)
    dialog.show("", ["Project/ui/tray.py"])
    dialog._choose()
    assert ended == [wx.ID_OK]
    assert dialog.chosen == [os.path.join(PROJECT, "Project", "ui", "tray.py")]


def test_no_matches_is_asked_again_once_before_it_is_said(dialog, monkeypatch):
    # The CLI matches nothing while its file index is still being built.
    said = []
    monkeypatch.setattr(dialog, "_say", said.append)
    dialog.search.ChangeValue("main")
    dialog._run_search()
    dialog.show("main", [])
    assert said == [] and dialog._timer is not None
    dialog._timer.Stop()
    dialog._run_search()
    assert dialog.asked[-1] == "main"
    dialog.show("main", [])
    assert said == ["No matches."]


def test_an_error_is_said_at_once_even_on_the_opening_search(dialog, monkeypatch):
    said = []
    monkeypatch.setattr(dialog, "_say", said.append)
    dialog.show("", [], "Claude is not running.")
    assert said == ["Claude is not running."] and dialog._timer is None
    dialog.search.ChangeValue("main")
    dialog._run_search()
    dialog.show("main", [], "Claude is not running.")
    assert said[-1] == "Claude is not running." and dialog._timer is None
