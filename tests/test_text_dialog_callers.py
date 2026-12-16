"""The windows opened through `MainFrame._show_modal` are given arguments their
constructor accepts.

`_show_modal(dialog_class, *args)` passes its arguments on unchecked, so a
constructor that loses or reorders a parameter breaks these callers only when
the window is opened, and the error lands in crash.log with nothing heard.
Each caller here is run with `_show_modal` replaced by one that builds the
window hidden and destroys it. Binding the arguments to the signature is not
enough: a stray positional argument shifts the rest along and still binds.
"""

from types import SimpleNamespace

import pytest


wx = pytest.importorskip("wx")

pytestmark = pytest.mark.usefixtures("no_focus")

import todo_list  # noqa: E402
from helpers import Inline  # noqa: E402
from ui import main_frame  # noqa: E402
from ui.usage import DETAILS, Usage  # noqa: E402


@pytest.fixture
def opened(app):
    shown = []

    def show_modal(dialog_class, *args):
        dialog_class(None, *args).Destroy()
        shown.append(dialog_class)

    return shown, show_modal


def test_the_to_do_list(opened):
    shown, show_modal = opened
    frame = SimpleNamespace(_show_modal=show_modal, _say=lambda text: None)
    items = todo_list.from_todo_write(
        [{"content": "Write it", "status": "pending", "activeForm": "Writing"}])
    main_frame.MainFrame._todo_list_read(frame, items)
    assert shown


def test_the_permission_rules(opened):
    shown, show_modal = opened
    frame = SimpleNamespace(_show_modal=show_modal)
    main_frame.MainFrame._show_permission_rules(frame, {"rules": []})
    assert shown


@pytest.mark.parametrize("command", sorted(DETAILS))
def test_the_usage_and_context_details(opened, command):
    shown, show_modal = opened
    usage = Usage.__new__(Usage)
    usage.frame = SimpleNamespace(_show_modal=show_modal)
    usage._show(command, "")
    assert shown


def test_a_to_do_list_that_cannot_be_read_says_so(monkeypatch):
    said, played = [], []
    monkeypatch.setattr(main_frame.sounds, "play", played.append)

    def unreadable(_session_id):
        raise OSError("profile folder unreachable")

    monkeypatch.setattr(main_frame, "run_off_ui", Inline())
    monkeypatch.setattr(main_frame.todo_list, "read_tasks", unreadable)
    frame = SimpleNamespace(session_id="s", cwd=".", engine=None,
                            _say=said.append)
    frame._todo_list_read = lambda items: said.append(("read", items))
    frame._todo_list_failed = lambda exc: main_frame.MainFrame._todo_list_failed(
        frame, exc)
    main_frame.MainFrame._show_todo_list(frame)
    assert played == ["error"]
    assert said == ["Claude's to-do list could not be read."]
