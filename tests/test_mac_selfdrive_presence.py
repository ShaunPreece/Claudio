"""Which app the user's own input is credited to on a Mac
(`mac/selfdrive/presence`): nothing here watches the keyboard."""

import pytest


pytest.importorskip("Quartz")

from mac import foreground, main_thread  # noqa: E402
from mac.selfdrive import presence  # noqa: E402


@pytest.fixture
def watcher():
    made = presence.Watcher(lambda: None)
    made.target_pid = 7
    return made


def test_the_app_in_front_is_asked_for_on_the_main_thread(watcher,
                                                          monkeypatch):
    # Read on another thread, NSWorkspace can still name the app before.
    asked = []

    def on_main(work):
        asked.append(work)
        return (7, 7)

    monkeypatch.setattr(main_thread, "on_main", on_main)
    watcher._note("Space")
    assert asked == [foreground.front_window]
    assert watcher._touched


def test_a_busy_main_thread_credits_the_input_to_no_app(watcher, monkeypatch):
    def on_main(_work):
        raise TimeoutError("busy")

    monkeypatch.setattr(main_thread, "on_main", on_main)
    watcher._note("Space")
    assert not watcher._touched
