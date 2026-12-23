"""Whatever takes the front from the target, a notification or any other
window, the user did not move it: the run brings the target back and carries
on, unless the user has paused it."""

from helpers import bare_run


class FakeChannel:
    def __init__(self, notification):
        self.notification = notification
        self.front = False
        self.focused = 0

    def notification_in_front(self):
        return self.notification

    def front_name(self):
        return "New notification"

    def focus(self, _target):
        self.focused += 1
        self.front = True

    def is_front(self, _target):
        return self.front

    def title_of(self, _target):
        return "Hydra"


class PausedGate:
    def __init__(self, paused):
        self._paused = paused

    def paused(self):
        return self._paused


def _run(channel, paused=False):
    return bare_run(channel, gate=PausedGate(paused), target=object())


def test_a_notification_in_front_is_put_behind_the_target():
    channel = FakeChannel(notification=True)
    run = _run(channel)
    assert run._bring_target_back()
    assert channel.focused == 1
    assert run._narrator.said == [
        "A notification took the front. Back to Hydra."]


def test_any_other_window_in_front_is_put_behind_the_target():
    """Such as an app the drive started, opening behind Claudio."""
    channel = FakeChannel(notification=False)
    run = _run(channel)
    assert run._bring_target_back()
    assert channel.focused == 1
    assert run._narrator.said == ["Back to Hydra."]


def test_a_paused_run_is_never_pulled_back():
    # The user's own key paused it: they may be reading the notification.
    channel = FakeChannel(notification=True)
    assert not _run(channel, paused=True)._bring_target_back()
    assert channel.focused == 0


class UnansweringChannel(FakeChannel):
    """A channel whose front checks raise, as when UI Automation hangs up."""

    acts = True

    def __init__(self, fails):
        super().__init__(notification=False)
        self.fails = fails

    def is_front(self, _target):
        if "is_front" in self.fails:
            raise OSError("no answer")
        return False

    def front_name(self):
        raise OSError("no answer")


def _logged(monkeypatch):
    from selfdrive import run as runs

    lines = []
    monkeypatch.setattr(runs.applog, "log", lines.append)
    return lines


def test_a_front_check_that_fails_lets_the_step_through_and_is_logged(
        monkeypatch):
    lines = _logged(monkeypatch)
    assert _run(UnansweringChannel({"is_front"}))._target_moved_away() is None
    assert lines == ["run: front check failed, not refusing: OSError('no answer')"]


def test_a_target_that_will_not_come_back_refuses_and_is_logged(monkeypatch):
    """The refusal asks nothing of the user, whose keys would only pause
    the run."""
    lines = _logged(monkeypatch)
    run = _run(UnansweringChannel(set()))
    refused = run._target_moved_away()
    assert refused is not None
    assert refused["outcome"] == "refused"
    assert run._narrator.said == [
        "Hydra is not in front, and I could not bring it back, so I have "
        "not done that."]
    assert "run: front window unnamed: OSError('no answer')" in lines
