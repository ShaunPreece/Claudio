"""The Project Launcher's status dialog, from the notification area icon: the
state the phone sees, the log of what it was asked to open, and the menu item
that offers it in place of the launcher's window."""

import asyncio
from types import SimpleNamespace

import pytest

import project_tools as pt
import settings
from system_names import COMPUTER


# ---- the open log ------------------------------------------------------------

@pytest.fixture
def root(tmp_path, monkeypatch, saved_settings):
    for name in ("Hydra", "Dial", "Dialable"):
        (tmp_path / name).mkdir()
    saved_settings[settings.PROJECTS_ROOT] = str(tmp_path)
    monkeypatch.setattr(pt, "launch_new_instance", lambda path, remote: None)
    return tmp_path


def _open(name, logged, remote=True):
    tools = {t.name: t for t in pt.build_tools(lambda: remote, logged.append)}
    return asyncio.run(tools["open_project"].handler({"name": name}))


def test_each_request_is_logged_with_what_became_of_it(root):
    logged = []
    _open("hydra", logged)
    _open("Slack", logged)
    _open("dia", logged)
    assert logged == [
        "Hydra: opened, with Remote Control on.",
        "Slack: not opened, there is no project by that name.",
        "dia: not opened, it could mean Dial, Dialable.",
    ]


def test_a_project_already_open_logs_the_reason_it_was_not_reached(
        root, monkeypatch):
    class Held:
        def __init__(self, _path):
            pass

        def acquire(self):
            return False

        def holder_pid(self):
            return "4321"

    monkeypatch.setattr(pt, "FolderLock", Held)
    monkeypatch.setattr(pt.peers, "turn_on_remote", lambda _pid, _folder: {
        "on": False, "reason": "Claude is not running there."})
    logged = []
    _open("Hydra", logged)
    assert logged == [f"Hydra: already open on this {COMPUTER}, and Remote Control "
                      "could not be switched on there. Claude is not running "
                      "there."]


def test_an_ordinary_window_logs_nothing(root):
    tools = {t.name: t for t in pt.build_tools(lambda: False)}
    result = asyncio.run(tools["open_project"].handler({"name": "Hydra"}))
    assert not result.get("is_error")


# ---- the status sentence -----------------------------------------------------

wx = pytest.importorskip("wx")

from ui import launcher_status_dialog as dialog  # noqa: E402


def _frame(active=False, problem=None, auto=True, paused=False, url=None,
           log=()):
    remote = SimpleNamespace(active=active, problem=problem, auto=auto,
                             url=url, listed_name="Claudio: Project Launcher "
                             "on Legion")
    return SimpleNamespace(remote=remote, updates=SimpleNamespace(paused=paused),
                           open_log=list(log))


@pytest.fixture
def has_root(monkeypatch):
    monkeypatch.setattr(dialog.project_tools, "projects_root", lambda: "C:\\P")


@pytest.mark.parametrize("frame, said", [
    (_frame(active=True), "Remote Control is on. Your phone lists the "
     "launcher under Code as Claudio: Project Launcher on Legion."),
    (_frame(problem="Not enabled."), "Remote Control is off. Claude said: "
     "Not enabled."),
    (_frame(auto=False), "Remote Control is off, so your phone cannot reach "
     "the launcher."),
    (_frame(), "Remote Control is starting."),
    (_frame(active=True, paused=True), "Claude is paused for a Claude Code "
     "update. Remote Control comes back on when the update finishes."),
])
@pytest.mark.usefixtures("has_root")
def test_the_status_says_what_the_phone_can_reach(frame, said):
    assert dialog.status(frame) == said


def test_no_projects_folder_is_said_as_well(monkeypatch):
    monkeypatch.setattr(dialog.project_tools, "projects_root", lambda: None)
    assert dialog.status(_frame(active=True)).endswith(
        dialog.background.LAUNCHER_ON_NO_ROOT)


# ---- the dialog --------------------------------------------------------------

@pytest.mark.usefixtures("has_root")
def test_the_log_is_the_text_and_an_empty_one_says_so(app):
    dlg = dialog.LauncherStatusDialog(None, _frame(log=["18:42  Hydra: opened."]))
    try:
        assert dlg.text.GetValue() == "18:42  Hydra: opened."
    finally:
        dlg.Destroy()
    dlg = dialog.LauncherStatusDialog(None, _frame())
    try:
        assert dlg.text.GetValue() == dialog.NOTHING_YET
    finally:
        dlg.Destroy()


@pytest.mark.usefixtures("has_root")
def test_copy_says_what_happened_and_stays_open(app, monkeypatch):
    copied = []
    monkeypatch.setattr(dialog, "copy_to_clipboard",
                        lambda text: copied.append(text) or True)
    for url, heard in ((None, "There is no session link to copy: Remote "
                       "Control is not on."),
                       ("https://claude.ai/code/1", "The session link is "
                        "copied.")):
        dlg = dialog.LauncherStatusDialog(None, _frame(active=bool(url),
                                                       url=url))
        said = []
        dlg.say = said.append
        try:
            dlg._on_copy(None)
            assert said == [heard]
        finally:
            dlg.Destroy()
    assert copied == ["https://claude.ai/code/1"]


# ---- the notification area menu ---------------------------------------------

import ui.background_host as host_module  # noqa: E402


@pytest.fixture
def host_switches():
    return {settings.PROJECT_LAUNCHER: True}


def test_the_menu_offers_the_launchers_status_not_its_window(host):
    host.launcher = SimpleNamespace()
    labels = [label for label, _action in host.tray_windows()]
    # The launcher is what the icon runs for, so Enter opens its status.
    assert labels == ["Project &Launcher status...", "&Open the Assistant"]
    assert host.tray_windows()[0][1] == host.show_launcher_status


def test_the_assistant_leads_the_menu_once_its_window_exists(host):
    host.launcher = SimpleNamespace()
    host.assistant = SimpleNamespace(show_from_tray=lambda: None)
    labels = [label for label, _action in host.tray_windows()]
    assert labels == ["&Open the Assistant", "Project &Launcher status..."]


class FakeDialog:
    answer = None

    def __init__(self, _parent, _frame):
        pass

    def ShowModal(self):
        return FakeDialog.answer

    def Destroy(self):
        pass


@pytest.mark.parametrize("answer, expected", [
    (dialog.ID_SHOW, "shown"), (dialog.ID_TURN_OFF, "off"),
    (wx.ID_CANCEL, None)])
def test_the_dialogs_answer_is_acted_on_after_it_closes(
        host, monkeypatch, answer, expected):
    did = []
    host.launcher = SimpleNamespace(show_from_tray=lambda: did.append("shown"))
    monkeypatch.setattr(host, "_turn_off_launcher", lambda: did.append("off"))
    monkeypatch.setattr(host_module.status_dialog, "LauncherStatusDialog",
                        FakeDialog)
    FakeDialog.answer = answer
    host.show_launcher_status()
    wx.GetApp().Yield(True)
    assert did == ([expected] if expected else [])
    assert host._status is None


def test_turning_off_with_nothing_left_says_so_before_the_process_ends(
        host, monkeypatch):
    boxes, switched = [], []
    monkeypatch.setattr(host_module.wx, "MessageBox",
                        lambda text, *_args: boxes.append(text))
    monkeypatch.setattr(host_module.feature_switches, "apply",
                        lambda *args, **kwargs: switched.append(
                            (args, kwargs["report"])))
    host._turn_off_launcher()
    assert len(boxes) == 1 and "closes too" in boxes[0]
    assert switched == [((None, False, False), None)]


def test_turning_off_with_the_assistant_on_reports_through_the_icon(
        host, monkeypatch, saved_settings):
    saved_settings[settings.ASSISTANT] = True
    monkeypatch.setattr(host_module.wx, "MessageBox",
                        lambda *_args: pytest.fail("the icon stays"))
    notes, switched = [], []
    monkeypatch.setattr(host, "notify", lambda title, text: notes.append(text))
    monkeypatch.setattr(host_module.feature_switches, "apply",
                        lambda *args, **kwargs: switched.append(
                            (args, kwargs["report"])))
    host._turn_off_launcher()
    args, report = switched[0]
    assert args == (None, False, True)
    report(None, "The Project Launcher is off.")
    assert notes == ["The Project Launcher is off."]
