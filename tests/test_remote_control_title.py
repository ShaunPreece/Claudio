"""The window title follows Remote Control, so the state is heard on every
Alt+Tab; another window asking for it to be switched on; and the explanation
shown the first time the user switches it on."""

import concurrent.futures
import os

import pytest


pytest.importorskip("wx")

import remote_names
import settings
from ui import remote_control
from ui.remote_control import RemoteControl


@pytest.fixture(autouse=True)
def _pc_named(monkeypatch):
    monkeypatch.setattr(remote_names, "pc_name", lambda: "Surface")


class Engine:
    """Records each request and hands back its future, in `answers`, for a
    test to settle."""

    def __init__(self):
        self.requests = []
        self.reattached = []
        self.answers = []

    def set_remote_control(self, enabled, name, reattach=None):
        self.requests.append((enabled, name))
        self.reattached.append(reattach)
        self.answers.append(concurrent.futures.Future())
        return self.answers[-1]


class Updates:
    paused = False


class Frame:
    cwd = os.path.join(os.path.abspath(os.sep), "Projects", "Hydra")

    def __init__(self):
        self.titles = 0
        self.engine = Engine()
        self.updates = Updates()

    def refresh_title(self):
        self.titles += 1

    def set_status(self, _text):
        pass

    def notify(self, *_args):
        pass

    def alert(self, *_args):
        pass


def test_the_title_changes_only_when_hosting_does():
    frame = Frame()
    remote = RemoteControl(frame)
    remote.on_answer({"enabled": True})
    remote.on_answer({"enabled": True})
    assert frame.titles == 1
    remote.on_engine_replaced()
    assert frame.titles == 2 and not remote.active


def _waiter():
    import threading
    return (threading.Event(), {})


def test_another_window_asking_switches_it_on_and_hears_the_answer():
    frame = Frame()
    remote = RemoteControl(frame)
    waiter = _waiter()
    remote._turn_on_for_peer(waiter)
    assert frame.engine.requests == [(True, "Claudio: Hydra on Surface")]
    assert not waiter[0].is_set()
    remote.on_answer({"enabled": True})
    assert waiter[1] == {"on": True, "name": "Claudio: Hydra on Surface"}


def test_already_on_answers_at_once():
    frame = Frame()
    remote = RemoteControl(frame)
    remote.on_answer({"enabled": True})
    waiter = _waiter()
    remote._turn_on_for_peer(waiter)
    assert frame.engine.requests == []
    assert waiter[1] == {"on": True, "name": "Claudio: Hydra on Surface"}


def test_a_refusal_reaches_the_asking_window():
    frame = Frame()
    remote = RemoteControl(frame)
    waiter = _waiter()
    remote._turn_on_for_peer(waiter)
    remote.on_answer({}, "Not enabled for this account.")
    assert waiter[1]["on"] is False
    assert "Not enabled for this account." in waiter[1]["reason"]


def test_another_folder_is_not_this_window():
    assert RemoteControl(Frame()).peer_turn_on(os.path.join(os.path.abspath(os.sep), "Projects", "Dial")) is None


@pytest.fixture
def explaining(monkeypatch, saved_settings):
    """The first-time explanation, with the dialog faked: shown is what
    opened, saved each write of the settings."""
    shown, saved = [], saved_settings.writes
    monkeypatch.setattr(remote_control, "explain_hosting",
                        lambda parent, copied: shown.append(copied))
    monkeypatch.setattr(remote_control, "copy_to_clipboard", lambda _text: True)
    return shown, saved


def test_the_explanation_is_shown_once_and_remembered(explaining):
    shown, saved = explaining
    frame = Frame()
    remote = RemoteControl(frame)
    remote.on_menu()
    remote.on_answer({"enabled": True, "url": "https://claude.ai/code/1"})
    assert shown == [True]
    assert saved == [{settings.REMOTE_CONTROL_EXPLAINED.key: True}]
    # Off and on again in the same window: explained already, so the spoken
    # notice does the work from here.
    remote.on_menu()
    remote.on_answer({"enabled": False})
    remote.on_menu()
    remote.on_answer({"enabled": True, "url": "https://claude.ai/code/1"})
    assert shown == [True]


def test_a_window_that_hosts_by_itself_never_explains(explaining):
    """The launcher switches hosting on at every session, hidden at sign-in,
    and another window can ask a window to host. Neither has anybody reading
    a modal."""
    shown, _saved = explaining
    remote = RemoteControl(Frame(), auto=True)
    remote.on_ready()
    remote.on_answer({"enabled": True, "url": "https://claude.ai/code/1"})
    peer = RemoteControl(Frame())
    peer._turn_on_for_peer(_waiter())
    peer.on_answer({"enabled": True, "url": "https://claude.ai/code/2"})
    assert shown == []


def test_a_refused_switch_does_not_spend_the_explanation(explaining):
    shown, saved = explaining
    remote = RemoteControl(Frame())
    remote.on_menu()
    remote.on_answer({}, "Not enabled for this account.")
    assert shown == [] and saved == []
    remote.on_menu()
    remote.on_answer({"enabled": True, "url": "https://claude.ai/code/1"})
    assert shown == [True]


def test_the_launcher_asks_for_its_list_once_hosting_is_on():
    frame = Frame()
    sent = []
    frame.send_launcher_opening = lambda: sent.append(True)
    remote = RemoteControl(frame, auto=True, launcher=True)
    remote.on_ready()
    assert frame.engine.requests == [
        (True, "Claudio: Project Launcher on Surface")]
    assert sent == []
    remote.on_answer({"enabled": True})
    remote.on_answer({"enabled": True})
    assert sent == [True]


def test_the_launcher_resumed_after_an_update_neither_lists_nor_copies(
        monkeypatch):
    """The conversation is the same one, so the phone already has the list,
    and the hidden launcher must not overwrite the clipboard."""
    copied = []
    monkeypatch.setattr(remote_control, "copy_to_clipboard",
                        lambda text: copied.append(text) or True)
    frame = Frame()
    sent, notices = [], []
    frame.send_launcher_opening = lambda: sent.append(True)
    frame.notify = lambda text, _speaker=None: notices.append(text)
    remote = RemoteControl(frame, auto=True, launcher=True)
    remote.on_ready()
    remote.on_answer({"enabled": True, "url": "https://claude.ai/code/1"})
    assert sent == [True] and copied == ["https://claude.ai/code/1"]
    remote.on_engine_paused()
    remote.on_ready()
    remote.on_answer({"enabled": True, "url": "https://claude.ai/code/1"})
    assert sent == [True] and len(copied) == 1
    assert notices[-1] == remote_control.CARRIED_NOTICE
    # A new conversation is a new list.
    remote.on_engine_replaced(same_folder=True)
    remote.on_ready()
    remote.on_answer({"enabled": True, "url": "https://claude.ai/code/1"})
    assert sent == [True, True]


def test_a_project_window_sends_no_opening():
    frame = Frame()
    frame.send_launcher_opening = lambda: pytest.fail("not a launcher")
    remote = RemoteControl(frame, auto=True)
    remote.on_ready()
    remote.on_answer({"enabled": True})


# ---- carried to the next conversation ---------------------------------------

def _hosting(frame, bridge="session_1"):
    remote = RemoteControl(frame)
    remote._request(True)
    remote.on_answer({"enabled": True, "bridge_id": bridge})
    return remote


def test_a_new_conversation_reattaches_to_the_same_remote_session():
    frame = Frame()
    notices = []
    frame.notify = lambda text, _speaker=None: notices.append(text)
    remote = _hosting(frame)
    remote.on_engine_replaced(same_folder=True)
    assert remote.ended_notice == "" and not remote.active
    remote.on_ready()
    assert frame.engine.reattached == [None, "session_1"]
    remote.on_answer({"enabled": True, "bridge_id": "session_1"})
    assert remote.active
    assert notices[-1] == remote_control.CARRIED_NOTICE


def test_a_folder_change_ends_it_and_forgets_the_session():
    frame = Frame()
    remote = _hosting(frame)
    remote.on_engine_replaced(same_folder=False)
    assert remote.ended_notice == remote_control.ENDED_NOTICE
    remote.on_ready()
    assert frame.engine.requests == [(True, "Claudio: Hydra on Surface")]
    remote.on_menu()
    assert frame.engine.reattached[-1] is None


def test_switching_off_from_the_menu_forgets_the_session():
    frame = Frame()
    remote = _hosting(frame)
    remote.on_menu()
    remote.on_answer({"enabled": False})
    remote.on_menu()
    assert frame.engine.reattached[-1] is None


def test_a_gone_remote_session_falls_back_to_a_new_one():
    frame = Frame()
    remote = _hosting(frame)
    remote.on_engine_replaced(same_folder=True)
    remote.on_ready()
    remote.on_answer({}, "Session not found.")
    assert frame.engine.reattached[-1] is None
    remote.on_answer({"enabled": True, "bridge_id": "session_2"})
    assert remote.active and remote._bridge_id == "session_2"


def test_an_update_pause_reattaches():
    frame = Frame()
    remote = _hosting(frame)
    remote.on_engine_paused()
    remote.on_ready()
    assert frame.engine.reattached[-1] == "session_1"


# ---- the answer, through the engine's future --------------------------------

def test_the_engines_answer_reaches_the_window(app):
    frame = Frame()
    remote = RemoteControl(frame)
    remote._request(True)
    frame.engine.answers[0].set_result(
        {"enabled": True, "url": None, "bridge_id": "session_1"})
    app.ProcessPendingEvents()
    assert remote.active and remote._bridge_id == "session_1"


def test_a_refusal_through_the_future_is_said(app):
    from engine import ControlRequestFailed
    frame = Frame()
    alerts = []
    frame.alert = lambda text, _speaker=None: alerts.append(text)
    remote = RemoteControl(frame)
    remote._request(True)
    frame.engine.answers[0].set_exception(
        ControlRequestFailed("Not enabled for this account."))
    app.ProcessPendingEvents()
    assert not remote.active
    assert alerts == ["Could not turn Remote Control on. Claude said: "
                      "Not enabled for this account."]


def test_a_replaced_engines_answer_is_not_this_windows(app):
    """Shutdown fails the old engine's request with "Claude has stopped",
    which must not be heard as the next engine refusing hosting."""
    from engine import ControlRequestFailed
    frame = Frame()
    frame.alert = lambda *_args: pytest.fail("a stale answer was reported")
    remote = _hosting(frame)
    remote.on_engine_replaced(same_folder=True)
    remote.on_ready()
    old = frame.engine.answers[-1]
    remote.on_engine_replaced(same_folder=True)
    old.set_exception(ControlRequestFailed("Claude has stopped."))
    app.ProcessPendingEvents()
    assert not remote.active


def test_an_update_pause_answers_the_asking_window():
    frame = Frame()
    remote = RemoteControl(frame)
    waiter = _waiter()
    remote._turn_on_for_peer(waiter)
    remote.on_engine_paused()
    assert waiter[1] == {"on": False,
                         "reason": "Claude is being updated there."}
