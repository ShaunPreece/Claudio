"""The engine's events reach the window: every type has a case in
`MainFrame.apply_event`, and a history load holds back only the ones that add
to the transcript.

Pyright checks the first through `assert_never`, but only when it can resolve
the project's own imports, so the suite checks it too."""

import inspect

import pytest

import engine_events as ev


wx = pytest.importorskip("wx")

from ui.history_load import HistoryLoad  # noqa: E402
from ui.main_frame import MainFrame  # noqa: E402


def test_every_event_type_has_a_case_in_the_window():
    source = inspect.getsource(MainFrame.apply_event)
    missing = [t.__name__ for t in ev.ALL
               if f"case ev.{t.__name__}(" not in source]
    assert missing == []


class Frame:
    def Bind(self, *_args, **_kwargs):
        pass


def test_a_load_holds_the_transcript_and_lets_the_rest_through(monkeypatch):
    monkeypatch.setattr(wx, "Timer", lambda _owner: None)
    load = HistoryLoad(Frame())
    held = [ev.AssistantText("reply"), ev.Thinking("hmm"),
            ev.ToolUse("Read", {}, "t1"), ev.ToolResult("done"),
            ev.TurnResult(), ev.Error("broken")]
    passed = [ev.Busy(True), ev.Status("Working"), ev.Ready(),
              ev.PermissionMode("plan")]
    assert not any(load.defer(e) for e in held + passed)
    load.loading = True
    assert [e for e in held + passed if load.defer(e)] == held
    assert load._deferred == held
