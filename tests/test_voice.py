"""Voice input: the voice and lock keys and how they are detected, the
sentence splitter, the recognizer's keep-or-drop rule, the microphone opening
and closing, and hearing the user stop. No microphone, model or keyboard
needed."""

import sys
from types import SimpleNamespace

import numpy as np
import pytest

import settings
from helpers import settle, windows_only
from voice import keys, sentences
from voice.recognizer import Segment, judge, only_hints
from voice.sentences import CODE_NOTE, SentenceSplitter
from voice.taps import CONTROL_KEYS as _CONTROL_KEYS
from voice.taps import SHIFT_KEYS as _SHIFT_KEYS
from voice.taps import VK_LCONTROL, VK_LSHIFT, DoubleTap


# The double taps are Windows' alone: a Mac offers key combinations only
# (`voice.keys`).
double_taps = pytest.mark.skipif(sys.platform == "darwin",
                                 reason="a Mac offers key combinations only")


C = VK_LCONTROL
KEY_C = 0x43


def run(events):
    taps = DoubleTap()
    return [taps.feed(vk, down, at) for vk, down, at in events]


# ---- double tap ------------------------------------------------------------

def test_two_quick_taps_fire_on_the_second_release():
    fired = run([(C, True, 0.0), (C, False, 0.1),
                 (C, True, 0.3), (C, False, 0.4)])
    assert fired == [False, False, False, True]


def test_slow_second_tap_does_not_fire():
    fired = run([(C, True, 0.0), (C, False, 0.1),
                 (C, True, 0.6), (C, False, 0.7)])
    assert not any(fired)


def test_held_control_is_not_a_tap():
    fired = run([(C, True, 0.0), (C, False, 0.5),
                 (C, True, 0.6), (C, False, 0.7)])
    assert not any(fired)


def test_auto_repeat_while_held_is_ignored():
    fired = run([(C, True, 0.0), (C, True, 0.03), (C, True, 0.06),
                 (C, False, 0.1), (C, True, 0.3), (C, False, 0.4)])
    assert fired[-1] is True


def test_control_c_breaks_the_tap():
    fired = run([(C, True, 0.0), (KEY_C, True, 0.05), (KEY_C, False, 0.08),
                 (C, False, 0.1), (C, True, 0.3), (C, False, 0.4)])
    assert not any(fired)


def test_key_between_taps_breaks_the_pair():
    fired = run([(C, True, 0.0), (C, False, 0.1), (KEY_C, True, 0.2),
                 (KEY_C, False, 0.22), (C, True, 0.3), (C, False, 0.4)])
    assert not any(fired)


def test_triple_tap_fires_once():
    fired = run([(C, True, 0.0), (C, False, 0.1), (C, True, 0.2),
                 (C, False, 0.3), (C, True, 0.4), (C, False, 0.5)])
    assert fired.count(True) == 1


def test_a_shift_watcher_fires_on_shift_and_not_control():
    taps = DoubleTap(_SHIFT_KEYS)
    shift = [taps.feed(vk, down, at) for vk, down, at in
             [(VK_LSHIFT, True, 0.0), (VK_LSHIFT, False, 0.1),
              (VK_LSHIFT, True, 0.3), (VK_LSHIFT, False, 0.4)]]
    control = [taps.feed(vk, down, at) for vk, down, at in
               [(C, True, 1.0), (C, False, 1.1), (C, True, 1.3),
                (C, False, 1.4)]]
    assert shift[-1] is True and not any(control)


S = VK_LSHIFT


def both(events):
    """(plain double taps of Control, double taps of Control with Shift held)."""
    plain, held = DoubleTap(), DoubleTap(_CONTROL_KEYS, _SHIFT_KEYS)
    fired = [(plain.feed(*e), held.feed(*e)) for e in events]
    return [p for p, _h in fired], [h for _p, h in fired]


SHIFT_HELD_TAPS = [(S, True, 0.0), (S, True, 0.03), (C, True, 0.1),
                   (C, False, 0.2), (C, True, 0.3), (C, False, 0.4),
                   (S, False, 0.5)]


def test_shift_held_makes_it_the_lock_key_and_not_the_voice_key():
    # The Shift press repeats while held, which must not break the pair.
    plain, held = both(SHIFT_HELD_TAPS)
    assert not any(plain)
    assert held.count(True) == 1


def test_the_lock_key_needs_shift_held_and_the_voice_key_does_not():
    plain, held = both([(C, True, 0.0), (C, False, 0.1),
                        (C, True, 0.3), (C, False, 0.4)])
    assert plain[-1] is True and not any(held)


def test_letting_go_of_shift_between_the_taps_breaks_the_lock_key():
    _plain, held = both([(S, True, 0.0), (C, True, 0.1), (C, False, 0.2),
                         (S, False, 0.25), (C, True, 0.3), (C, False, 0.4)])
    assert not any(held)


def test_a_release_never_seen_stops_counting_as_held():
    # Shift went down and its release was lost (a UAC prompt took the
    # keyboard). Ten seconds on, a plain double tap still works.
    plain, _held = both([(S, True, 0.0), (C, True, 11.0), (C, False, 11.1),
                         (C, True, 11.3), (C, False, 11.4)])
    assert plain[-1] is True


def test_control_held_with_a_double_tap_of_shift():
    taps = DoubleTap(_SHIFT_KEYS, _CONTROL_KEYS)
    fired = [taps.feed(*e) for e in
             [(C, True, 0.0), (S, True, 0.1), (S, False, 0.2),
              (S, True, 0.3), (S, False, 0.4)]]
    assert fired[-1] is True


COMBO = keys.make(keys.COMBINATION, ["shift", "ctrl"], "Space")
LOCK_COMBO = keys.make(keys.COMBINATION, ["ctrl", "alt"], "F9", keys.LOCK)


@double_taps
def test_the_lock_key_is_its_own_setting_with_its_own_kinds(saved_settings):
    assert keys.saved(keys.LOCK) == keys.LOCK_DEFAULT
    shift_double = keys.make(keys.SHIFT_DOUBLE_CONTROL, (), "", keys.LOCK)
    assert shift_double.press() == "hold Shift and double tap Control"
    # A voice key kind is not a lock key kind.
    assert keys.make(keys.DOUBLE_CONTROL, (), "", keys.LOCK).kind == \
        keys.SHIFT_DOUBLE_CONTROL
    settings.save(keys.as_settings(LOCK_COMBO, keys.LOCK))
    assert keys.saved(keys.LOCK) == LOCK_COMBO
    assert keys.saved() == keys.DEFAULT


def test_a_lock_key_the_same_as_the_voice_key_is_refused():
    same = keys.make(keys.COMBINATION, ["ctrl", "shift"], "Space", keys.LOCK)
    assert "already the voice key" in keys.clash(COMBO, same)
    assert not keys.clash(COMBO, LOCK_COMBO)
    assert not keys.clash(keys.DEFAULT, keys.LOCK_DEFAULT)


@double_taps
def test_each_key_is_spoken_as_an_action():
    assert keys.make(keys.DOUBLE_CONTROL, (), "").press() == "double tap Control"
    assert keys.make(keys.DOUBLE_SHIFT, (), "").again() == "double tap it again"
    # Modifiers are put in their written order whatever order they came in.
    assert COMBO.press() == "press Control+Shift+Space"
    assert COMBO.again() == "press it again"


def test_a_combination_needs_control_alt_or_windows():
    assert keys.make(keys.COMBINATION, ["shift"], "A").problem()
    assert keys.make(keys.COMBINATION, ["ctrl"], "").problem()
    assert not keys.make(keys.COMBINATION, ["win", "shift"], "F9").problem()


def test_a_mac_starts_on_combinations_and_windows_on_double_taps():
    # A double tap needs a permission on a Mac; a combination needs none.
    # VoiceOver's keys are Control+Option, so the lock leaves Option out there.
    if sys.platform == "darwin":
        assert keys.DEFAULT.label() == "Control+Shift+Space"
        assert keys.LOCK_DEFAULT.label() == "Control+Shift+L"
    else:
        assert keys.DEFAULT.kind == keys.DOUBLE_CONTROL
        assert keys.LOCK_DEFAULT.kind == keys.SHIFT_DOUBLE_CONTROL


def test_a_saved_key_that_is_not_allowed_falls_back_to_the_default():
    settings.save({settings.VOICE_KEY_KIND: keys.COMBINATION,
                   settings.VOICE_KEY_MODS: ["shift"],
                   settings.VOICE_KEY_NAME: "A"})
    assert keys.saved() == keys.DEFAULT
    settings.save(keys.as_settings(COMBO))
    assert keys.saved() == COMBO


@windows_only
def test_a_broken_handler_is_logged_and_the_watcher_lives_on(monkeypatch):
    from win import voice_trigger as trig

    logged = []
    monkeypatch.setattr(trig, "log", lambda text, **_k: logged.append(text))

    def broken():
        raise RuntimeError("handler broke")

    trigger = trig.Trigger(broken)
    trigger._fire()
    trigger._fire()
    assert len(logged) == 2
    assert "handler broke" in logged[0]


# ---- sentences -------------------------------------------------------------

def split(*deltas):
    s = SentenceSplitter()
    out = []
    for d in deltas:
        out += s.feed(d)
    return out, s.flush()


def test_sentences_come_out_as_they_complete():
    s = SentenceSplitter()
    assert s.feed("Checking your calendar. You have") == [
        "Checking your calendar."]
    assert s.feed(" two meetings") == []
    assert s.flush() == ["You have two meetings"]


def test_decimals_and_abbreviations_do_not_split():
    out, rest = split("It took 1.5 seconds, e.g. on the Surface. Next.")
    assert out == ["It took 1.5 seconds, e.g. on the Surface."]
    assert rest == ["Next."]


def test_markdown_and_links_are_cleaned():
    out, _rest = split("See **this** at https://example.com/a?b=1 now.\n")
    assert out == ["See this at a link now."]


def test_code_block_is_replaced_by_a_note():
    out, rest = split("Here it is.\n```py", "thon\nprint(1)\n``", "`\nDone.")
    assert out == ["Here it is.", CODE_NOTE]
    assert rest == ["Done."]


def test_unclosed_code_block_still_says_the_note():
    out, rest = split("Look.\n```\ncode")
    assert out == ["Look."]
    assert rest == [CODE_NOTE]


def test_list_lines_are_separate_sentences():
    out, _rest = split("- first item\n- second item\n")
    assert out == ["first item", "second item"]


def test_plain_text_is_cut_into_sentences():
    assert sentences.split(
        "I'd like to delete messages. Shall I go ahead? Say yes, e.g. now."
    ) == ["I'd like to delete messages.", "Shall I go ahead?",
          "Say yes, e.g. now."]
    assert sentences.split("") == []
    assert sentences.split("No full stop") == ["No full stop"]


# ---- recognizer judge ------------------------------------------------------

def seg(text="hello there", no_speech=0.1, logprob=-0.3, ratio=1.2):
    return Segment(text, no_speech, logprob, ratio)


def test_real_speech_is_kept():
    assert judge(seg()) is None


def test_confident_you_on_silence_is_dropped():
    assert judge(seg("you", no_speech=0.87, logprob=-0.7)).startswith("silence")


def test_repetition_loop_is_dropped():
    assert judge(seg(ratio=3.0)).startswith("repetition")


def test_quiet_last_word_alone_is_kept():
    assert judge(seg(no_speech=0.2, logprob=-1.4)) is None


@windows_only
def test_a_restarted_trigger_hears_the_keyboard_itself():
    # Restarting voice (any change to a voice setting) builds a new trigger in
    # the same process. Its window must reach the new trigger, not the old.
    import ctypes

    from win import voice_trigger as trig

    first = trig.Trigger(lambda: None)
    first.start()
    first.stop()
    second = trig.Trigger(lambda: None)
    heard = []
    second._on_input = lambda user32, lparam: heard.append(lparam)
    second.start()
    try:
        hwnd = next(h for h, t in trig._windows.items() if t is second)
        assert first not in trig._windows.values()
        ctypes.windll.user32.SendMessageW(hwnd, trig._WM_INPUT, 0, 1234)
        assert heard == [1234]
    finally:
        second.stop()
    assert second not in trig._windows.values()


@windows_only
def test_a_chord_fires_and_a_taken_chord_is_refused_in_words():
    import ctypes

    from win import voice_trigger as trig

    fired = []
    first = trig.Trigger(lambda: fired.append(1), COMBO)
    first.start()
    try:
        # Windows refuses a hot key that is already registered, which is what
        # a clash with another program looks like.
        second = trig.Trigger(lambda: None, COMBO)
        with pytest.raises(trig.TriggerError, match="already used"):
            second.start()
        assert "already used" in trig.probe(COMBO)
        ctypes.windll.user32.PostThreadMessageW(
            first._thread_id, trig._WM_HOTKEY, trig._VOICE_ID, 0)
        assert settle(lambda: fired)
        assert fired == [1]
    finally:
        first.stop()


@windows_only
def test_each_key_reaches_its_own_handler_and_a_taken_lock_key_spares_voice():
    import ctypes

    from win import voice_trigger as trig

    fired = []
    holder = trig.Trigger(lambda: None, LOCK_COMBO)
    holder.start()
    try:
        # The lock key is taken: voice starts anyway, and says why the lock
        # cannot.
        trigger = trig.Trigger(lambda: fired.append("voice"), COMBO,
                               on_lock=lambda: fired.append("lock"),
                               lock_key=LOCK_COMBO)
        trigger.start()
        try:
            assert "the listen lock is not available" in trigger.lock_error
            assert "listen lock key on the Listen lock tab" in trigger.lock_error
        finally:
            trigger.stop()
    finally:
        holder.stop()
    trigger = trig.Trigger(lambda: fired.append("voice"), COMBO,
                           on_lock=lambda: fired.append("lock"),
                           lock_key=LOCK_COMBO)
    trigger.start()
    try:
        assert trigger.lock_error is None
        for watch_id in (trig._LOCK_ID, trig._VOICE_ID):
            ctypes.windll.user32.PostThreadMessageW(
                trigger._thread_id, trig._WM_HOTKEY, watch_id, 0)
        assert settle(lambda: len(fired) == 2)
        assert fired == ["lock", "voice"]
    finally:
        trigger.stop()


# ---- the microphone closing -----------------------------------------------

class FakeRecorder:
    def __init__(self, fail=False):
        self.recording = False
        self.fail = fail

    def start(self, endpoint=None, on_end=None):
        if self.fail:
            from voice.recorder import RecorderError
            raise RecorderError("No microphone.")
        self.recording = True
        self.on_end = on_end

    def stop(self):
        self.recording = False
        return []


class _InlineThread:
    def __init__(self, target, args=(), **_kwargs):
        self._run = lambda: target(*args)

    def start(self):
        self._run()


def _service(monkeypatch, recorder, cue="voice_start"):
    """`cue` is what on_listening returns: a cue name to record, None to
    refuse because there is nowhere to send the words."""
    from voice import service as service_module
    monkeypatch.setattr(service_module, "Recorder", lambda: recorder)
    monkeypatch.setattr(service_module.sounds, "play_full", lambda _cue: 0.0)
    monkeypatch.setattr(service_module, "log", lambda *_a, **_k: None)
    # Transcribed at once, while the fakes are still in place.
    monkeypatch.setattr(service_module.threading, "Thread", _InlineThread)
    events = []

    def on_listening():
        events.append("open")
        return cue

    service = service_module.VoiceService(
        "base.en",
        on_listening=on_listening,
        on_heard=lambda _text: None,
        on_nothing=lambda _reason: events.append("nothing"),
        on_error=lambda _message: events.append("error"),
        on_closed=lambda: events.append("closed"))
    return service, events


@pytest.mark.parametrize("how", ["key", "stop"])
def test_every_open_microphone_reports_closing(monkeypatch, how):
    # The assistant's voice is held from opening to closing, so a closing
    # never reported leaves it mute.
    service, events = _service(monkeypatch, FakeRecorder())
    service._on_trigger()
    if how == "key":
        service._on_trigger()
    else:
        service.stop()
    assert events[:2] == ["open", "closed"]
    if how == "key":
        assert events[2:] == ["nothing"]


def test_nowhere_to_send_opens_no_microphone(monkeypatch):
    # The key was pressed with no Claudio window in front and no assistant.
    # Nothing is recorded, so nothing has to be thrown away afterwards.
    recorder = FakeRecorder()
    service, events = _service(monkeypatch, recorder, cue=None)
    service._on_trigger()
    assert not recorder.recording
    assert events == ["open"]


def test_a_microphone_that_fails_to_open_reports_closing(monkeypatch):
    service, events = _service(monkeypatch, FakeRecorder(fail=True))
    service._on_trigger()
    assert events == ["open", "closed", "error"]


def test_a_recording_that_ends_itself_closes_the_microphone(monkeypatch):
    recorder = FakeRecorder()
    service, events = _service(monkeypatch, recorder)
    service._on_trigger()
    recorder.on_end("quiet after speech")
    assert events == ["open", "closed", "nothing"]
    assert not recorder.recording


def test_nothing_said_is_never_sent_to_whisper(monkeypatch):
    # Five seconds of near silence comes back from Whisper as words, sent on
    # as a request nobody made.
    from voice import service as service_module

    recorder = FakeRecorder()
    recorder.stop = lambda: np.zeros(5 * 16000, dtype=np.float32)
    service, events = _service(monkeypatch, recorder)
    monkeypatch.setattr(service, "_transcribe",
                        lambda _audio: events.append("transcribed"))
    service._on_trigger()
    recorder.on_end(service_module.NOTHING_SAID)
    assert events == ["open", "closed", "nothing"]
    # Free for the next press: no transcription is left running.
    assert not service._busy


def test_an_ending_reported_after_the_key_closed_it_is_ignored(monkeypatch):
    # The key closed the first recording and opened a second before the
    # first one's ending arrived: the second must keep listening.
    recorder = FakeRecorder()
    service, events = _service(monkeypatch, recorder)
    service._on_trigger()
    stale = recorder.on_end
    service._on_trigger()
    service._on_trigger()
    stale("quiet after speech")
    assert recorder.recording
    assert events == ["open", "closed", "nothing", "open"]


# ---- hearing the user stop ------------------------------------------------

RATE = 16000


def _tone(seconds, level):
    t = np.arange(int(seconds * RATE)) / RATE
    return (level * np.sqrt(2) * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def _room(seconds, level=0.002):
    rng = np.random.default_rng(1)
    return (rng.standard_normal(int(seconds * RATE)) * level).astype(np.float32)


def _feed(endpoint, audio, block=1024):
    """Feed in blocks; the second at which it ended, or None."""
    for start in range(0, len(audio), block):
        if endpoint.feed(audio[start:start + block]):
            return (start + block) / RATE
    return None


def _endpoint(wait=5, quiet=3):
    from voice.endpoint import EndOfSpeech
    return EndOfSpeech(RATE, wait, quiet)


def test_quiet_after_speech_ends_it():
    from voice.endpoint import QUIET
    endpoint = _endpoint()
    audio = np.concatenate((_room(0.5), _tone(2, 0.05), _room(5)))
    ended = _feed(endpoint, audio)
    assert endpoint.ended == QUIET
    assert 5.4 <= ended <= 5.7


def test_a_pause_shorter_than_the_quiet_spell_keeps_listening():
    endpoint = _endpoint()
    audio = np.concatenate((_room(0.5), _tone(1, 0.05), _room(2.5),
                            _tone(1, 0.05), _room(1)))
    assert _feed(endpoint, audio) is None


def test_saying_nothing_ends_it_at_the_wait():
    from voice.endpoint import NOTHING_SAID
    endpoint = _endpoint()
    ended = _feed(endpoint, _room(8))
    assert endpoint.ended == NOTHING_SAID
    assert 5.0 <= ended <= 5.1


def test_speech_that_starts_late_is_still_waited_for():
    endpoint = _endpoint()
    audio = np.concatenate((_room(4), _tone(3, 0.05), _room(1)))
    assert _feed(endpoint, audio) is None


def test_the_start_cue_is_not_taken_for_speech():
    from voice.endpoint import NOTHING_SAID
    endpoint = _endpoint()
    audio = np.concatenate((_tone(0.2, 0.1), _room(6)))
    _feed(endpoint, audio)
    assert endpoint.ended == NOTHING_SAID


def test_a_short_answer_is_speech():
    from voice.endpoint import QUIET
    endpoint = _endpoint()
    audio = np.concatenate((_room(0.5), _tone(0.15, 0.05), _room(5)))
    _feed(endpoint, audio)
    assert endpoint.ended == QUIET


def test_a_key_click_is_not_speech():
    from voice.endpoint import NOTHING_SAID
    endpoint = _endpoint()
    audio = np.concatenate((_room(0.5), _tone(0.03, 0.1), _room(6)))
    _feed(endpoint, audio)
    assert endpoint.ended == NOTHING_SAID


def test_a_steady_noise_becomes_the_room():
    # A fan louder than speech's threshold at the start is speech at first,
    # then the room level rises to it and its quiet spell is counted.
    endpoint = _endpoint()
    audio = np.concatenate((_room(0.5), _tone(1, 0.05), _room(15, 0.02)))
    assert _feed(endpoint, audio) is not None


def test_never_leaves_it_to_the_key():
    endpoint = _endpoint(wait=0, quiet=0)
    assert _feed(endpoint, np.concatenate((_tone(1, 0.05), _room(20)))) is None


def _knocks(seconds, every=1.0):
    """A quiet room with a 30 ms knock in it, over and over."""
    audio = _room(seconds)
    for at in np.arange(every, seconds, every):
        start = int(at * RATE)
        audio[start:start + 480] += _tone(0.03, 0.02)
    return audio


def _voice_ending_at(second):
    """A `voice_end` for audio whose one voice ends at `second`, and the
    endpoint's `feed` wrapped to know how much it has been given."""
    from voice.endpoint import EndOfSpeech
    fed = [0]

    def voice_end(audio):
        end = int(second * RATE) - (fed[0] - len(audio))
        return min(end, len(audio)) if end > 0 else None

    endpoint = EndOfSpeech(RATE, 5, 3, voice_end)
    feed = endpoint.feed

    def counting(block):
        fed[0] += len(block)
        return feed(block)

    endpoint.feed = counting
    return endpoint


def test_noise_after_speech_does_not_keep_the_recording_open():
    from voice.endpoint import QUIET, TAIL_S
    audio = np.concatenate((_room(0.5), _tone(4, 0.05), _knocks(20)))
    # The level alone hears each knock as more speech.
    assert _feed(_endpoint(), audio) is None
    endpoint = _voice_ending_at(4.5)
    ended = _feed(endpoint, audio)
    assert endpoint.ended == QUIET
    assert ended is not None and 7.4 <= ended <= 8.0
    assert abs(len(endpoint.trimmed(audio)) / RATE - 4.5 - TAIL_S) < 0.1


def test_talking_on_through_noise_is_never_cut_off():
    # Words with gaps between them: a steady tone would become the room.
    words = [part for _ in range(60) for part in (_tone(0.35, 0.05), _room(0.15))]
    assert _feed(_voice_ending_at(100), np.concatenate(words)) is None


def test_a_recording_with_no_voice_found_is_left_to_the_level():
    # Silero may be missing a whisper.
    from voice.endpoint import EndOfSpeech
    audio = np.concatenate((_room(0.5), _tone(1, 0.05), _knocks(20)))
    assert _feed(EndOfSpeech(RATE, 5, 3, lambda _audio: None), audio) is None


def test_a_silero_that_fails_leaves_the_recording_to_the_level(monkeypatch):
    from voice import service as service_module

    def broken(_audio):
        raise RuntimeError("no model")

    monkeypatch.setattr(service_module.vad, "voice_end", broken)
    assert service_module._voice_end(np.zeros(100)) == 100


def test_the_quiet_spell_is_trimmed_off():
    from voice.endpoint import TAIL_S
    endpoint = _endpoint()
    audio = np.concatenate((_room(0.5), _tone(2, 0.05), _room(5)))
    _feed(endpoint, audio)
    kept = len(endpoint.trimmed(audio)) / RATE
    assert 2.5 + TAIL_S - 0.1 <= kept <= 2.5 + TAIL_S + 0.1


def test_the_recorder_reports_an_ending_once_and_stops_from_it(monkeypatch):
    from voice import recorder as recorder_module
    monkeypatch.setattr(recorder_module, "_open_input",
                        lambda _callback: SimpleNamespace(close=lambda: None))
    ends = []
    recorder = recorder_module.Recorder()
    # The ending is what closes the microphone, so `stop` must not wait on
    # the thread it is called from.
    recorder.start(_endpoint(),
                   lambda reason: ends.append((reason, len(recorder.stop()))))
    audio = np.concatenate((_room(0.5), _tone(1, 0.05), _room(5)))
    for start in range(0, len(audio), 1024):
        block = audio[start:start + 1024].reshape(-1, 1)
        recorder._on_audio(block, len(block), None, None)
    assert settle(lambda: ends)
    assert ends == [("quiet after speech", len(audio))]
    assert not recorder.recording


def test_stopping_the_recorder_feeds_its_endpoint_no_more(monkeypatch):
    from voice import recorder as recorder_module
    monkeypatch.setattr(recorder_module, "_open_input",
                        lambda _callback: SimpleNamespace(close=lambda: None))
    recorder = recorder_module.Recorder()
    recorder.start(_endpoint(), lambda _reason: None)
    listener = recorder._listener
    recorder.stop()
    assert not listener.is_alive()


def test_the_recorder_ends_at_its_time_limit(monkeypatch):
    from voice import recorder as recorder_module
    monkeypatch.setattr(recorder_module.threading, "Thread", _InlineThread)
    monkeypatch.setattr(recorder_module, "MAX_SECONDS", 1)
    ends = []
    recorder = recorder_module.Recorder()
    recorder._on_end = ends.append
    block = _tone(0.25, 0.05).reshape(-1, 1)
    for _ in range(8):
        recorder._on_audio(block, len(block), None, None)
    assert ends == [recorder_module.TIME_LIMIT]


def test_the_hint_list_read_back_is_not_speech():
    hints = "Claudio, NVDA, ClaudeSandbox, Access Caster"
    assert only_hints("Claudio, NVDA, ClaudeSandbox,", hints)
    assert only_hints("Access Caster.", hints)
    assert not only_hints("Talk to ClaudeSandbox.", hints)
    assert not only_hints("Claudio, what time is it?", hints)
    assert not only_hints("", hints)


def test_the_hint_list_read_back_is_logged_as_such():
    from types import SimpleNamespace

    from voice.recognizer import Recognizer

    recognizer = Recognizer.__new__(Recognizer)
    recognizer.hotwords = "Claudio, NVDA"
    recognizer._run = lambda audio, more_hotwords="": [SimpleNamespace(
        text=" Claudio.", no_speech_prob=0.1, avg_logprob=-0.2,
        compression_ratio=1.0)]
    heard = recognizer.transcribe(np.zeros(16000, dtype=np.float32))
    assert heard.text == ""
    assert heard.rejected == "only the hint words"
