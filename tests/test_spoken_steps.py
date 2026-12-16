"""The queue of lines an open dialog says: a reading of how far work has got
is never heard once it is out of date."""

from types import SimpleNamespace

from ui.spoken_steps import SpokenSteps


def _steps():
    """A queue whose lines are heard only when `heard()` is called."""
    said = []
    dialog = SimpleNamespace(say=said.append)
    steps = SpokenSteps(lambda: dialog)
    pending = []
    steps._waiting = SimpleNamespace(
        until=lambda _check, then, longest: pending.append(then),
        close=lambda: None)

    def heard():
        pending.pop(0)()

    return steps, said, heard


def test_a_newer_reading_replaces_one_still_waiting():
    steps, said, heard = _steps()
    steps.say("Downloading.")
    steps.say("25 percent.", kind="reading")
    steps.say("50 percent.", kind="reading")
    heard()
    heard()
    assert said == ["Downloading.", "50 percent."]


def test_the_reading_being_read_is_heard_out():
    steps, said, heard = _steps()
    steps.say("25 percent.", kind="reading")
    steps.say("50 percent.", kind="reading")
    heard()
    assert said == ["25 percent.", "50 percent."]


def test_dropping_readings_keeps_every_other_line():
    steps, said, heard = _steps()
    steps.say("Downloading.")
    steps.say("75 percent.", kind="reading")
    steps.drop("reading")
    steps.say("Download complete.")
    heard()
    assert said == ["Downloading.", "Download complete."]
