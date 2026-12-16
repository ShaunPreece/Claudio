"""The status bar's first field is the state, Ready or Working.

A confirmation is spoken and never written there, or Ctrl+Shift+U reads it
back long after the moment has passed instead of the state.
"""

from types import SimpleNamespace

from ui.main_frame import MainFrame


def frame(busy=False):
    made = MainFrame.__new__(MainFrame)
    made.status, made.said = [], []
    made.set_status = made.status.append
    made.transcript = SimpleNamespace(announce=made.said.append)
    made.engine = SimpleNamespace(is_busy=lambda: busy)
    return made


def test_a_confirmation_is_spoken_not_left_in_the_state_field():
    made = frame()
    made._say("Copied 12 lines of code.")
    assert made.status == []
    assert made.said == ["Copied 12 lines of code."]


def test_the_state_comes_back_as_working_mid_turn():
    made = frame(busy=True)
    made.show_state()
    assert made.status == ["Working"]


def test_the_state_comes_back_as_ready_with_no_engine():
    made = frame()
    made.engine = None
    made.show_state()
    assert made.status == ["Ready"]


def test_a_failed_conversation_list_says_why_not_none(monkeypatch):
    from ui import main_frame

    def broken(*_args, **_kwargs):
        raise OSError("the folder is locked")

    shown = []
    monkeypatch.setattr(main_frame, "list_recent_sessions", broken)
    monkeypatch.setattr(main_frame.wx, "MessageBox",
                        lambda message, *_args: shown.append(message))
    made = frame()
    made.cwd = r"C:\projects\example"
    assert made._list_sessions("Resume") == []
    assert shown == ["Could not list previous conversations: the folder is locked"]
