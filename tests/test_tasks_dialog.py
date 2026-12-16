"""The Background tasks dialog, built hidden: nothing is shown and focus does
not move."""

import pytest


wx = pytest.importorskip("wx")

pytestmark = pytest.mark.usefixtures("no_focus")

import tasks  # noqa: E402
from helpers import tab_stops  # noqa: E402
from ui.tasks_dialog import TasksDialog  # noqa: E402


def board():
    board = tasks.TaskBoard(lambda: 100.0)
    board.apply("task_started", {"task_id": "cmd", "description": "Run the tests",
                                 "is_backgrounded": True, "task_type": "local_bash"})
    board.apply("task_started", {"task_id": "agent", "description": "Research",
                                 "is_backgrounded": True, "task_type": "local_agent"})
    return board


def test_the_buttons_follow_the_selected_task(app):
    b = board()
    asked = []
    dialog = TasksDialog(None, b, asked.append, asked.append)
    try:
        assert dialog.list.GetCount() == 2
        dialog.list.SetSelection(dialog._ids.index("agent"))
        dialog._sync_buttons()
        assert not dialog.output_button.IsEnabled()
        assert dialog.stop_button.IsEnabled()
        dialog.list.SetSelection(dialog._ids.index("cmd"))
        dialog._sync_buttons()
        assert dialog.output_button.IsEnabled()
        dialog._on_stop_button(None)
        assert asked == ["cmd"]
    finally:
        dialog.Destroy()


def test_a_task_ending_rewrites_its_row_and_keeps_the_selection(app):
    b = board()
    dialog = TasksDialog(None, b, lambda _id: None, lambda _id: None)
    try:
        dialog.list.SetSelection(dialog._ids.index("cmd"))
        b.apply("task_updated", {"task_id": "cmd", "patch": {"status": "killed"}})
        dialog.refresh()
        assert dialog.selected().id == "cmd"
        assert dialog.list.GetString(dialog.list.GetSelection()).endswith(
            "stopped within a minute")
        assert not dialog.stop_button.IsEnabled()
    finally:
        dialog.Destroy()


def test_the_list_is_the_first_tab_stop(app):
    # Windows focuses the first tab stop as the dialog activates, which is
    # what reads the selected task; see ui/text_dialog.py.
    dialog = TasksDialog(None, board(), lambda _id: None, lambda _id: None)
    try:
        assert tab_stops(dialog)[0] is dialog.list
    finally:
        dialog.Destroy()
