"""Urgent announcements skip the queue, and the reader is silenced late.

  - AN URGENT LINE SKIPS THE QUEUE and cuts the sentence being spoken. The pause
    is the case that matters: the run stops instantly, so the words saying so
    cannot wait behind three step announcements.
  - THE READER IS SILENCED WHEN WE START SPEAKING, not when a line is queued. By
    then the reader has started on the page the run just opened.
  - AND AGAIN IF IT STARTS MID-LINE, where it is a separate voice: VoiceOver
    describing the window a step brought forward talks over the line.

The speech channel is a fake that records.
"""

import threading
import time

import pytest

from helpers import settle
from selfdrive import choices, system
from selfdrive import narrator as narration
from selfdrive import run as runs
from selfdrive.gate import Gate


class FakeChannel:
    """Speaks slowly enough that a queue can build up behind it."""

    name = "fake"
    blocks_until_spoken = True
    stops_by_poll = True

    def __init__(self, delay=0.25):
        self.delay = delay
        self.spoken = []
        self.events = []

    def speak(self, text, interrupt=False, poll=None):
        # Polled in slices, like SAPI's WaitUntilDone loop and NVDA's
        # synchronous speak. A fake that just slept could never be cut short.
        self.events.append(("speak", text))
        deadline = time.monotonic() + self.delay
        while time.monotonic() < deadline:
            if poll is not None and poll():
                return False
            time.sleep(0.01)
        self.spoken.append(text)
        return True

    def silence(self):
        self.events.append(("silence", None))

    def close(self):
        pass


class FakeSilencer:
    """Stands in for the user's screen reader."""

    name = "reader"

    def __init__(self, events):
        self.events = events

    def silence(self):
        self.events.append(("silence reader", None))


@pytest.fixture
def channel():
    return FakeChannel()


@pytest.fixture
def speaker(channel):
    narrator = narration.Narrator(channel=channel)
    narrator._silencer = FakeSilencer(channel.events)
    yield narrator
    narrator.shutdown()


def settle_spoken(channel, words):
    return settle(lambda: any(words in line for line in channel.spoken))


def paused_run(speaker, on_take_over=None):
    """A step-by-step run, paused from the keyboard."""
    run = runs.Run(speaker, system.RehearsalChannel(), "fill a form",
                   mode=choices.STEP_BY_STEP, on_take_over=on_take_over)
    run._gate = Gate(speaker, mode=choices.STEP_BY_STEP)
    run._gate.on_paused_take_over = run._paused_take_over
    run._gate.pause("keyboard")
    return run


def test_urgent_line_drops_the_queue(speaker, channel):
    for line in ("step one", "step two", "step three"):
        speaker.say(line, wait=False)
    assert settle(lambda: ("speak", "step one") in channel.events)
    speaker.say("Self drive paused", interrupt=True, urgent=True)
    assert settle_spoken(channel, "Self drive paused")
    # Including the one already being spoken.
    assert [t for t in channel.spoken if t.startswith("step")] == []


def test_a_reader_starting_mid_line_is_silenced_again(speaker, channel,
                                                      monkeypatch):
    class StartsOnce:
        def __init__(self):
            self.polls = 0

        def started(self):
            self.polls += 1
            return self.polls == 3

    monkeypatch.setattr(narration.speech_channels, "reader_watch",
                        lambda text: StartsOnce())
    speaker.say("a line VoiceOver talks over")
    silences = [e for e in channel.events if e[0] == "silence reader"]
    assert len(silences) == 2
    assert channel.spoken == ["a line VoiceOver talks over"]


def test_dropped_line_releases_its_caller(speaker):
    # Or the driving step that asked for it waits for ever.
    released = threading.Event()

    def waiter():
        speaker.say("a line that gets superseded")
        released.set()

    speaker.say("slow line", wait=False)
    threading.Thread(target=waiter, daemon=True).start()
    time.sleep(0.05)
    speaker.say("urgent again", interrupt=True, urgent=True)
    assert released.wait(1.0)


def test_urgent_line_cuts_a_long_sentence_short(speaker, channel):
    channel.delay = 1.5
    speaker.say("a very long step announcement", wait=False)
    assert settle(lambda: ("speak", "a very long step announcement")
                  in channel.events)
    started = time.monotonic()
    speaker.say("Self drive paused", interrupt=True, wait=False, urgent=True)
    # Time to START speaking: the urgent line is itself 1.5 seconds long.
    while time.monotonic() - started < 2.0:
        if ("speak", "Self drive paused") in channel.events:
            break
        time.sleep(0.01)
    assert time.monotonic() - started < 0.5
    assert "a very long step announcement" not in channel.spoken


def test_reader_is_silenced_immediately_before_speaking(speaker, channel):
    speaker.say("first, slow", wait=False)
    assert settle(lambda: ("speak", "first, slow") in channel.events)
    speaker.say("urgent", interrupt=True, urgent=True)
    assert settle(lambda: ("speak", "urgent") in channel.events)
    order = [kind for kind, _ in channel.events]
    assert "silence reader" in order
    last_silence = len(order) - 1 - order[::-1].index("silence reader")
    assert order[last_silence + 1:last_silence + 2] == ["speak"]


def test_protected_opening_lines_still_silence_the_reader(speaker, channel):
    # `protect` stops the opening lines dropping each other. It must not also
    # stop them silencing the reader, or the opening lines are the only ones
    # always spoken over.
    speaker.protect(True)
    speaker.say("The task is open the website", interrupt=True)
    speaker.say("Pressing any key will pause the self drive")
    speaker.protect(False)
    assert settle(lambda: len(channel.spoken) == 2)
    assert [k for k, _ in channel.events].count("silence reader") == 2


def test_a_pause_cuts_our_voice_and_says_nothing(speaker, channel):
    # The pause dialog is read by the screen reader, so our own voice stops
    # rather than talking over it.
    channel.delay = 1.0
    gate = Gate(speaker, mode=choices.STEP_BY_STEP)
    threading.Thread(target=lambda: speaker.announce(
        "I will work in the browser", interrupt=True), daemon=True).start()
    assert settle(lambda: ("speak", "I will work in the browser")
                  in channel.events)
    gate.pause("keyboard")
    time.sleep(1.2)
    assert channel.spoken == []
    assert gate.paused()
    gate.resume()
    assert not gate.paused()


def test_take_over_from_a_pause_resumes_with_the_instruction(speaker, channel):
    # The form case: paused, the user fills the form in and hands back with an
    # instruction. OK on the take-over box IS the resume.
    channel.delay = 0.1
    asked = []

    def took_over(question):
        asked.append(question)
        return "I have filled the form in, press Submit"

    run = paused_run(speaker, took_over)
    assert settle(run._gate.paused)
    run._gate.answer(choices.TAKE_OVER)
    assert settle(lambda: asked and not run._gate.paused())
    assert len(asked) == 1
    # The box's label is heard on landing in it: its first word says it is
    # somewhere to fill in, before any description of the step.
    assert asked[0].startswith("Enter ")
    assert run.take_pending_message() == "I have filled the form in, press Submit"
    assert run.take_pending_message() is None


def test_say_waits_out_a_pause(speaker, channel):
    channel.delay = 0.05
    run = paused_run(speaker)
    said = threading.Thread(target=run.say, args=("The page is a form",),
                            daemon=True)
    said.start()
    time.sleep(0.4)
    assert "The page is a form" not in channel.spoken
    run._gate.resume()
    said.join(1)
    assert "The page is a form" in channel.spoken


# A SILENT DRIVE says only errors, and never silences the user's screen reader
# for a line it drops: that reader is what a recorded demo is recording.


def test_a_silent_narrator_says_only_what_is_aloud(speaker, channel, monkeypatch):
    cues = []
    monkeypatch.setattr(narration.sounds, "play_full",
                        lambda name: cues.append(name) or 0)
    speaker.silent = True
    assert speaker.say("I will press Save", cue=narration.CUE_STEP) is False
    speaker.announce("I will press Save")
    speaker.cue(narration.CUE_SHUTTER)
    assert channel.events == []
    assert cues == []

    speaker.say("Stopped, something went wrong.", aloud=True,
                cue=narration.CUE_STEP)
    assert channel.spoken == ["Stopped, something went wrong."]
    assert ("silence reader", None) in channel.events
    assert cues == [narration.CUE_STEP]


def test_a_silent_line_still_raises_after_an_abort(speaker):
    # A step's announcement raising is what stops the step behind it.
    speaker.silent = True
    speaker.abort()
    with pytest.raises(narration.Aborted):
        speaker.say("I will press Delete")


def test_an_unattended_step_is_not_asked(speaker, channel):
    channel.delay = 0.05
    speaker.silent = True
    asked = []
    gate = Gate(speaker, mode=choices.UNATTENDED)
    gate.on_ask = asked.append
    assert gate.ask("press Save") == choices.CONTINUE
    assert asked == []
    assert channel.spoken == []


def test_a_question_goes_to_the_dialog_and_is_not_spoken(speaker, channel):
    channel.delay = 0.05
    gate = Gate(speaker, mode=choices.STEP_BY_STEP)
    asked = []
    gate.on_ask = asked.append
    answered = {}

    def ask():
        answered["answer"] = gate.ask("press Delete in the confirmation")

    asking = threading.Thread(target=ask, daemon=True)
    asking.start()
    assert settle(lambda: asked)
    assert asked == ["I will press Delete in the confirmation"]
    gate.answer(choices.CONTINUE)
    asking.join(1.0)
    assert answered["answer"] == choices.CONTINUE
    assert channel.spoken == []


def test_a_supervised_question_says_why_it_asks(speaker):
    gate = Gate(speaker, mode=choices.SUPERVISED)
    asked = []
    gate.on_ask = lambda text: (asked.append(text),
                                gate.answer(choices.SKIP))
    assert gate.ask("press Buy now", always=True) == choices.SKIP
    assert asked == ["This one cannot be undone, so I am asking. "
                     "I will press Buy now"]


def test_a_question_with_no_dialog_is_refused(speaker):
    # Nothing could answer it, and the step would wait for ever.
    gate = Gate(speaker, mode=choices.STEP_BY_STEP)
    with pytest.raises(RuntimeError, match="no dialog"):
        gate.ask("press Save")


def test_an_answer_with_nothing_asked_leaves_speech_alone(speaker, channel):
    channel.delay = 0.3
    gate = Gate(speaker, mode=choices.STEP_BY_STEP)
    speaker.say("I will press Tab", wait=False)
    assert settle(lambda: ("speak", "I will press Tab") in channel.events)
    gate.answer(choices.CONTINUE)
    assert settle_spoken(channel, "I will press Tab")


def test_a_line_the_channel_failed_to_speak_is_an_error_not_a_stop(channel):
    # A stop reads "Stopped." as if the user had pressed the key; a channel
    # failure such as NVDA restarting must end the drive as an error.
    channel.speak = lambda *_a, **_kw: False
    narrator = narration.Narrator(channel=channel)
    narrator._silencer = FakeSilencer(channel.events)
    try:
        with pytest.raises(narration.NarrationError):
            narrator.say("step one")
    finally:
        narrator.shutdown()
