"""The handback: when a drive ends, the user gets back the window the turn
began in, including after a rehearsal."""

import pytest

import foreground
from helpers import FakeEngine, FakeNarrator, patch_driver
from selfdrive import driver as drivers
from selfdrive import system
from selfdrive.channel import Target
from win.selfdrive import native


pytestmark = pytest.mark.usefixtures("live_windows")


def test_the_handback_is_the_window_the_turn_began_in(monkeypatch):
    # By start_drive Claude has often brought the target forward with
    # open_app, so the window in front then is the app, not the user's.
    made = patch_driver(monkeypatch, FakeNarrator())
    front = [111]
    monkeypatch.setattr(foreground, "front_window",
                        lambda: (front[0], 0, ""))
    driver = drivers.Driver(options=drivers.Options(rehearse=True))
    driver.borrow_engine(FakeEngine())
    driver.turn_began()
    front[0] = 222
    driver.attach("check the settings page")
    assert made[0].user_window == 111
    driver.finish()


class Giver:
    """A handback channel that records the window it was asked to bring
    forward."""

    acts = True

    def __init__(self):
        self.focused = []

    def focus(self, target):
        self.focused.append(target.key)
        return native.ActionResult(True, native.MOVED, "It is now at the front.")

    def target_for(self, handle, title):
        return Target(handle, title)


def test_a_users_rehearsal_gives_their_window_back(monkeypatch):
    # The target was opened before the rehearsal by open_app, which acts, so
    # it is in front when the rehearsal ends.
    made = patch_driver(monkeypatch, FakeNarrator())
    monkeypatch.setattr(system, "ActingChannel", Giver)
    driver = drivers.Driver()
    driver.borrow_engine(FakeEngine())
    driver.attach("type a paragraph in Notepad", rehearse=True)
    assert isinstance(made[0].kwargs["handback_channel"], Giver)
    driver.finish()


def test_a_checks_rehearsal_gives_nothing_back(monkeypatch):
    made = patch_driver(monkeypatch, FakeNarrator())
    driver = drivers.Driver(options=drivers.Options(rehearse=True))
    driver.borrow_engine(FakeEngine())
    driver.attach("check the settings page", rehearse=True)
    assert made[0].kwargs["handback_channel"] is None
    driver.finish()


def test_the_handback_channel_restores_the_window_in_a_rehearsal(monkeypatch):
    from selfdrive import run as runs
    monkeypatch.setattr(foreground, "window_title", lambda _hwnd: "Claudio")
    giver = Giver()
    run = runs.Run(FakeNarrator(), system.RehearsalChannel(), "a rehearsal",
                   handback_channel=giver)
    run._user_window = 111
    run._restore_user()
    assert giver.focused == ["111"]
    # With no handback channel a rehearsal's own channel does not act, so
    # nothing is restored and no failure is spoken.
    narrator = FakeNarrator()
    bare = runs.Run(narrator, system.RehearsalChannel(), "a check")
    bare._user_window = 111
    bare._restore_user()
    assert narrator.said == []


@pytest.mark.parametrize("ending", ["finish", "end_drive"])
def test_a_drive_says_when_it_starts_and_ends(monkeypatch, ending):
    # The background Claudio sends the voice key's words to the window
    # running a drive (`VoiceListener.drive_changed`), so an end never told
    # would leave every word going to a drive that is over.
    patch_driver(monkeypatch, FakeNarrator())
    told = []
    driver = drivers.Driver(options=drivers.Options(rehearse=True),
                            on_active=told.append)
    driver.borrow_engine(FakeEngine())
    driver.attach("check the settings page")
    assert told == [True]
    getattr(driver, ending)()
    driver.finish()
    assert told == [True, False]
