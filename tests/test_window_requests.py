"""Background task and permission rule requests: each answer reaches the
step that asked, through the engine's future."""

import concurrent.futures
from types import SimpleNamespace

import pytest


wx = pytest.importorskip("wx")

from engine import ControlRequestFailed  # noqa: E402
from ui import main_frame  # noqa: E402
from ui.main_frame import MainFrame  # noqa: E402


def answered(value):
    future = concurrent.futures.Future()
    if isinstance(value, Exception):
        future.set_exception(value)
    else:
        future.set_result(value)
    return future


class Tasks:
    def get(self, task_id):
        return SimpleNamespace(description="ping") if task_id == "t1" else None

    def foreground_running(self):
        return True


class Window:
    """The request halves of MainFrame on a stand-in: a bare MainFrame tests
    false, as a destroyed window does, so no answer would reach it."""

    _read_task_output = MainFrame._read_task_output
    _stop_task = MainFrame._stop_task
    _on_send_to_background = MainFrame._on_send_to_background
    _task_name = MainFrame._task_name
    _ask_about_task = MainFrame._ask_about_task
    _task_failed = MainFrame._task_failed
    _on_permission_rules = MainFrame._on_permission_rules
    _show_permission_rules = MainFrame._show_permission_rules
    _permission_rules_failed = MainFrame._permission_rules_failed

    def __init__(self, engine):
        self.engine = engine
        self.tasks = Tasks()
        self._tasks_dialog = None
        self._permission_rules_asked = False
        self.notified, self.shown = [], []

    def notify(self, text):
        self.notified.append(text)

    def _say(self, text):
        pass

    def _show_task_output(self, name, answer):
        self.shown.append((name, answer))

    def _show_modal(self, _dialog, title, *_args):
        self.shown.append(title)


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.setattr(main_frame.sounds, "play", lambda name: None)


def test_a_tasks_output_opens_under_its_name(app):
    engine = SimpleNamespace(task_output=lambda _id: answered({"output": "x"}))
    window = Window(engine)
    window._read_task_output("t1")
    app.ProcessPendingEvents()
    assert window.shown == [("ping", {"output": "x"})]


def test_each_task_failure_says_what_could_not_be_done(app):
    refused = ControlRequestFailed("Claude Code did not answer.")
    engine = SimpleNamespace(
        task_output=lambda _id: answered(refused),
        stop_task=lambda _id: answered(refused),
        background_foreground_tasks=lambda: answered(refused))
    window = Window(engine)
    window._read_task_output("t1")
    window._stop_task("gone")
    window._on_send_to_background()
    app.ProcessPendingEvents()
    assert window.notified == [
        "Could not read the output of ping. Claude Code did not answer.",
        "Could not stop the task. Claude Code did not answer.",
        "Could not send it to the background. Claude Code did not answer.",
    ]


def test_a_stop_that_works_says_nothing(app):
    window = Window(SimpleNamespace(stop_task=lambda _id: answered(None)))
    window._stop_task("t1")
    app.ProcessPendingEvents()
    assert window.notified == [] and window.shown == []


def test_permission_rules_open_once_however_often_asked(app):
    asked = []
    pending = concurrent.futures.Future()

    def request():
        asked.append(True)
        return pending

    window = Window(SimpleNamespace(request_permission_rules=request))
    window._on_permission_rules()
    window._on_permission_rules()
    pending.set_result({"rules": []})
    app.ProcessPendingEvents()
    assert asked == [True]
    assert window.shown == ["Permission rules"]
    # Answered, so the next press asks again.
    window.engine.request_permission_rules = lambda: answered({"rules": []})
    window._on_permission_rules()
    app.ProcessPendingEvents()
    assert window.shown == ["Permission rules", "Permission rules"]


def test_permission_rules_that_cannot_be_read_say_why(app):
    window = Window(SimpleNamespace(request_permission_rules=lambda: answered(
        ControlRequestFailed("Claude has stopped."))))
    window._on_permission_rules()
    app.ProcessPendingEvents()
    assert window.notified == [
        "Could not get the permission rules. Claude has stopped."]
    assert not window._permission_rules_asked
