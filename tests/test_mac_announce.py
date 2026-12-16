"""The Mac's announcement queue: a line is posted only once VoiceOver has
finished the last, because VoiceOver cuts every announcement off with the
next. Nothing here posts to VoiceOver: what would is recorded."""

import pytest


pytest.importorskip("AppKit")

from mac import announce


class _Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


class _Rig:
    def __init__(self, playing=False):
        self.clock = _Clock()
        self.playing = playing
        self.posted = []
        self.queue = announce.SpeechQueue(
            lambda text, processing: self.posted.append(text),
            lambda: self.playing, self.clock)

    def run(self, seconds, step=0.05):
        end = self.clock.now + seconds
        while self.clock.now < end:
            self.queue.tick()
            self.clock.now += step


OWNER = object()


def test_the_first_line_goes_at_once():
    rig = _Rig()
    rig.queue.say(OWNER, "one", "queued")
    rig.queue.tick()
    assert rig.posted == ["one"]


def test_the_next_line_waits_while_voiceover_speaks():
    rig = _Rig()
    rig.queue.say(OWNER, "one", "queued")
    rig.queue.say(OWNER, "two", "queued")
    rig.queue.tick()
    rig.playing = True
    rig.run(5)
    assert rig.posted == ["one"]
    rig.playing = False
    rig.run(announce.QUIET_FOR + 0.1)
    assert rig.posted == ["one", "two"]


def test_a_line_that_never_sounds_is_taken_as_finished():
    rig = _Rig()
    rig.queue.say(OWNER, "one", "queued")
    rig.queue.say(OWNER, "two", "queued")
    rig.run(announce.STARTS_WITHIN - 0.1)
    assert rig.posted == ["one"]
    rig.run(0.2)
    assert rig.posted == ["one", "two"]


def test_with_nothing_of_ours_being_spoken_a_line_goes_at_once():
    rig = _Rig(playing=True)
    rig.queue.say(OWNER, "one", "queued")
    rig.queue.tick()
    assert rig.posted == ["one"]


def test_output_that_never_stops_does_not_silence_the_app():
    rig = _Rig()
    rig.queue.say(OWNER, "one", "queued")
    rig.queue.say(OWNER, "two", "queued")
    rig.queue.tick()
    rig.playing = True
    rig.run(len("one") / announce.CHARS_PER_SECOND + announce.LONGEST_WAIT
            + 0.1)
    assert rig.posted == ["one", "two"]


def test_latest_goes_at_once_and_the_queue_waits_for_it():
    rig = _Rig()
    rig.queue.say(OWNER, "one", "queued")
    rig.queue.tick()
    rig.playing = True
    rig.queue.say(OWNER, "now", "latest")
    rig.queue.say(OWNER, "two", "queued")
    rig.run(2)
    assert rig.posted == ["one", "now"]
    rig.playing = False
    rig.run(announce.QUIET_FOR + 0.1)
    assert rig.posted == ["one", "now", "two"]


def test_without_voiceovers_output_a_line_is_given_its_length():
    rig = _Rig(playing=None)
    text = "x" * (announce.CHARS_PER_SECOND * 2)
    rig.queue.say(OWNER, text, "queued")
    rig.queue.say(OWNER, "two", "queued")
    rig.run(1.9)
    assert rig.posted == [text]
    rig.run(0.2)
    assert rig.posted == [text, "two"]


def test_clearing_drops_every_waiting_line():
    rig = _Rig()
    rig.queue.say(OWNER, "one", "queued")
    rig.queue.say(OWNER, "two", "queued")
    rig.queue.tick()
    rig.playing = True
    rig.queue.clear()
    rig.playing = False
    rig.run(1)
    assert rig.posted == ["one"]


def test_clearing_one_owner_keeps_the_others_lines():
    rig = _Rig()
    other = object()
    rig.queue.say(OWNER, "one", "queued")
    rig.queue.say(OWNER, "two", "queued")
    rig.queue.say(other, "three", "queued")
    rig.queue.tick()
    rig.queue.clear(OWNER)
    rig.run(announce.STARTS_WITHIN + 0.1)
    assert rig.posted == ["one", "three"]


def test_a_menu_opening_ends_the_line_and_holds_the_next_until_it_closes():
    # VoiceOver's output state stays on long after a line, so without this
    # the next line waits out LONGEST_WAIT behind one the menu cut off.
    rig = _Rig(playing=True)
    rig.queue.say(OWNER, "one", "queued")
    rig.queue.tick()
    rig.queue.menu_opened()
    rig.queue.say(OWNER, "two", "queued")
    rig.run(1)
    assert rig.posted == ["one"]
    rig.queue.menu_closed()
    rig.queue.tick()
    assert rig.posted == ["one", "two"]
