"""Short, distinct audio cues so the user knows what is happening without reading
the status line.

Each cue is a synthesised .wav played asynchronously, rendered at full and at
half amplitude: Windows' winsound has no volume control, so the half-volume
background option picks the quieter file.

Playback is gated three ways:
  - the global on/off toggle (set_enabled), matching the Sound cues setting;
  - whether a window of this process is in front, asked at each cue;
  - the background behaviour: when none is, play at normal volume, at half
    volume, or stay silent.

Every Claudio window, and the background Claudio, is its own process with its
own copy of these preferences. follow_saved_settings ties them all to
settings.json, so a change made in one window reaches the cues the others
play. App settings saves them with the rest of its settings, and they are
taken from the file here like any other process's change.

The platform supplies:
  - `play_wav(path)`: start playing the file, stopping any cue playing, and
    return at once. A cue that cannot sound is not an error.
  - `in_foreground()`: whether a window of this process is in front.
"""

import contextlib
import hashlib
import math
import os
import random
import re
import struct
import sys
import wave

import paths
import settings
from applog import log


if sys.platform == "win32":
    from win.sounds import in_foreground, play_wav
elif sys.platform == "darwin":
    from mac.sounds import in_foreground, play_wav
else:
    raise ImportError(f"No cue player for {sys.platform}: the Windows one is "
                      "win/sounds.py")


_enabled = True
# Background behaviour when Claudio is not the foreground app: "normal" (full
# volume), "half" (duck to half volume) or "silent" (no cues).
_bg_mode = "half"

_FRAMERATE = 44100

# The individually toggleable cues, in the order the settings dialog shows them.
# "thinking" is the recurring "still working" tick (play_heartbeat); the rest are
# one-shot cues in _CUES or _SHAPED_CUES below. Labels are user-facing; keys are
# stable.
CUES_IN_ORDER = [
    ("reply",    "Reply arrived"),
    ("working",  "Claude started working"),
    ("approval", "Approval needed"),
    ("error",    "Error"),
    ("not_here", "Typing in the conversation, not the message box"),
    ("task_done", "Background task finished"),
    ("tool",     "Claude used a tool"),
    ("thinking", "Thinking"),
    ("drive_step", "Self Drive: step announced"),
    ("drive_ask",  "Self Drive: waiting for you"),
    ("drive_turn_done", "Self Drive: your turn in a field is over"),
    ("drive_ack",  "Self Drive: your keypress was received"),
    ("drive_shutter", "Self Drive: screenshot taken"),
    ("voice_start", "Voice: listening, to the window in front"),
    ("voice_start_assistant", "Voice: listening, to the Voice Assistant"),
    ("voice_stop", "Voice: stopped listening"),
    ("voice_none", "Voice: nothing to send"),
    ("voice_cancel", "Voice: Claude stopped"),
    ("voice_lock_on", "Voice: listen lock on"),
    ("voice_lock_listening", "Voice: listen lock still listening"),
    ("voice_lock_hearing", "Voice: listen lock hears you, for the window in "
                           "front"),
    ("voice_lock_hearing_assistant", "Voice: listen lock hears you, for the "
                                     "Voice Assistant"),
    ("voice_lock_heard", "Voice: listen lock sending what you said"),
    ("voice_lock_muted", "Voice: listen lock muted, so what you said was not "
                         "sent"),
    ("voice_lock_off", "Voice: listen lock off"),
]

# Per-cue on/off, gated under the master _enabled toggle. Default all on.
_cue_enabled = {key: True for key, _label in CUES_IN_ORDER}


# How the saved settings are read and written, once follow_saved_settings is
# called.
_store = None
_applied_stamp = None


def follow_saved_settings(stamp, read, save):
    """Take the preferences from the saved settings, and take them again
    whenever another process writes them.

    stamp() returns a value that changes each time the file is written, read()
    returns every setting as a dict (None while it cannot be parsed), and
    save({Setting: value}) writes; the setters save what they are given. Until
    this is called the module neither reads nor writes the file, which keeps
    the test suite off the user's real settings.
    """
    global _store
    _store = (stamp, read, save)
    _follow()


def _follow():
    """Reload the preferences if the saved copy has changed since the last
    look. One stat per cue: cues are seconds apart at the fastest."""
    global _applied_stamp, _enabled, _bg_mode, _thinking_style
    if _store is None:
        return
    stamp, read, _save = _store
    # Stamp BEFORE reading: a write that lands after the read changes the
    # stamp again, so it is picked up next time instead of missed.
    current = stamp()
    if current == _applied_stamp:
        return
    data = read()
    if data is None:
        # Missing or unparseable, as after a bad hand edit. Leave the stamp
        # alone so the next cue tries again.
        return
    _applied_stamp = current
    _enabled = settings.SOUND_CUES.get(data)
    if settings.BACKGROUND_AUDIO.get(data) in BG_MODES:
        _bg_mode = settings.BACKGROUND_AUDIO.get(data)
    saved = settings.CUE_ENABLED.get(data)
    for key in _cue_enabled:
        _cue_enabled[key] = bool(saved.get(key, True))
    style = settings.THINKING_STYLE.get(data)
    if any(style == key for key, _label in THINKING_STYLES):
        _thinking_style = style


def _persist(setting, value):
    """Save one preference. The stamp is left alone, so the next look reads
    the file back, along with anything another process wrote meanwhile."""
    if _store is not None:
        _store[2]({setting: value})


def is_cue_enabled(name):
    _follow()
    return _cue_enabled.get(name, True)


def set_enabled(value):
    """For the Ctrl+Shift+Q toggle. Reloads first and saves after, so the
    change never writes back a value another process has since changed."""
    global _enabled
    _follow()
    _enabled = bool(value)
    _persist(settings.SOUND_CUES, _enabled)


def is_enabled():
    _follow()
    return _enabled


BG_MODES = ("normal", "half", "silent")


def background_mode():
    _follow()
    return _bg_mode


def _current_level():
    """Return the volume level to play at right now: 'full', 'half', or None to
    stay silent. In front always plays full; the background mode decides the
    rest.

    In front is asked at each cue rather than tracked from activation events:
    the background Claudio's windows are usually hidden, so they may never get
    one, and a turn they run would otherwise count as in front for as long as
    the process lives."""
    if in_foreground():
        return "full"
    if _bg_mode == "silent":
        return None
    if _bg_mode == "half":
        return "half"
    return "full"  # "normal": same volume in the background


def _scale_for(level):
    return 1.0 if level == "full" else 0.5


# Voices for the recurring "still working" tick. Labels are user-facing (the
# settings dropdown); keys are stable.
THINKING_STYLES = [
    ("heartbeat", "Heartbeat (lub-dub)"),
    ("tick",      "Soft double tick"),
    ("pulse",     "Gentle pulse"),
    ("drop",      "Water drop"),
    ("rising",    "Rising two-note"),
    ("clock",     "Clock (tick-tock)"),
]
_thinking_style = "heartbeat"


def thinking_style():
    _follow()
    return _thinking_style


# Each cue is a sequence of (frequency_hz, duration_ms) tones played in order.
_CUES = {
    # Claude has started working: one soft low note.
    "working": [(440, 90)],
    # A reply has arrived: two quick rising notes, friendly and noticeable.
    "reply": [(660, 90), (880, 110)],
    # Approval needed: an urgent, distinctive alternating pattern.
    "approval": [(988, 120), (740, 120), (988, 140)],
    # Something went wrong: a low buzz.
    "error": [(300, 220), (250, 220)],
    # A background task has finished or been stopped. Two even notes and a
    # higher one: unlike the reply's quick rise, and a failure plays the
    # error buzz instead.
    "task_done": [(698, 70), (698, 70), (880, 120)],
    # Self Drive is about to describe a step it is taking. Deliberately the
    # shortest cue here: it plays before every single announcement of a run.
    "drive_step": [(1050, 55)],
    # Self Drive has asked something and is waiting. Falling, and lower than
    # anything else, so "over to you" is recognisable without hearing the words,
    # and cannot be confused with the rising "reply arrived".
    "drive_ask": [(700, 110), (440, 150)],
    # The user has left the field of their turn and the drive carries on:
    # drive_ask turned round, so "over to you" and "back to the drive" are
    # heard as a pair. It fills the seconds in which the field is read back
    # and Claude decides, which otherwise sound like nothing happening.
    "drive_turn_done": [(440, 90), (700, 120)],
    # A hotkey press has been received. High, single and very short: it answers
    # "did that land" before the spoken confirmation arrives, and a swallowed
    # hotkey is otherwise indistinguishable from Claude still thinking.
    "drive_ack": [(1500, 45)],
    # Voice: the microphone has opened and the words go to the Claudio window
    # in front. Rising, the shape of "go ahead".
    "voice_start": [(523, 60), (784, 90)],
    # Voice: the microphone has opened and the assistant will answer. The same
    # rise with a step added, so the pair are heard as the same thing going
    # somewhere else, not as two unrelated cues. Which of the two plays is the
    # only warning that the window you think is in front is not.
    "voice_start_assistant": [(523, 55), (659, 55), (880, 90)],
    # Voice: the microphone has closed and the words are on their way. The
    # start cue reversed, so the pair is heard as open and shut.
    "voice_stop": [(784, 60), (523, 90)],
    # Voice: nothing was sent, either nothing was recognised or the last
    # recording is still being worked out. Low and flat, like a shrug.
    "voice_none": [(330, 90), (330, 90)],
    # Voice: the microphone is held open. The listening rise, carried a step
    # further and held, so it is heard as listening that stays.
    "voice_lock_on": [(523, 60), (659, 60), (784, 60), (1047, 140)],
    # Voice: the listen lock hears speech starting. One high, very short
    # tick: it plays as somebody starts every sentence, so it must be
    # barely there.
    "voice_lock_hearing": [(1319, 30)],
    # The same tick twice: the words go to the Voice Assistant, not a
    # window. The voice key's two start cues differ the same way.
    "voice_lock_hearing_assistant": [(1319, 25), (1568, 30)],
    # Voice: the listen lock caught something said and is sending it. One
    # short soft fall: it plays every turn, so it must not tire.
    "voice_lock_heard": [(698, 40), (587, 50)],
    # Voice: the listen lock is muted and heard something, which it did not
    # send. A soft fall, lower than the cue for sending, and quiet enough
    # to play under whatever else is going on.
    "voice_lock_muted": [(392, 60), (294, 90)],
    # Voice: the listen lock has ended. Its start reversed.
    "voice_lock_off": [(1047, 60), (784, 60), (659, 60), (523, 140)],
}

# Base amplitude for the beep cues (0..1). Kept moderate so they are noticeable
# without being harsh; the half-volume variant is this times 0.5.
_CUE_AMPLITUDE = 0.30

# The clock style: each click's length, and its peak, quieter than the other
# cues because it repeats under the screen reader for as long as the work.
_CLICK_SECONDS = 0.03
_CLOCK_PEAK = 0.12

# Cache of rendered .wav paths, keyed by (cue, level) for a cue and by
# ("thinking", style, level) for a thinking tick.
_wav_cache = {}
# The keys whose .wav could not be made, so a cue played on every keystroke
# logs its failure once.
_wav_failed = set()


def _tone(freq, dur, amplitude, fade=0.006):
    """Return raw 16-bit mono frames for one sine tone at `freq` for `dur`
    seconds, with a short linear fade in and out so there is no click."""
    n = int(_FRAMERATE * dur)
    fn = max(1, int(_FRAMERATE * fade))
    frames = bytearray()
    for i in range(n):
        if i < fn:
            env = i / fn
        elif i > n - fn:
            env = max(0.0, (n - i) / fn)
        else:
            env = 1.0
        sample = amplitude * env * math.sin(2 * math.pi * freq * i / _FRAMERATE)
        frames += struct.pack("<h", int(sample * 32767))
    return bytes(frames)


def _thump(freq, dur, amplitude):
    """Return raw 16-bit frames for one soft low thump: a sine at `freq` under a
    raised-cosine (Hann) envelope so it swells in and out with no click."""
    n = int(_FRAMERATE * dur)
    frames = bytearray()
    for i in range(n):
        env = 0.5 - 0.5 * math.cos(2 * math.pi * i / (n - 1))
        sample = amplitude * env * math.sin(2 * math.pi * freq * i / _FRAMERATE)
        frames += struct.pack("<h", int(sample * 32767))
    return bytes(frames)


def _silence(dur):
    """Raw frames of `dur` seconds of silence."""
    return b"\x00\x00" * int(_FRAMERATE * dur)


def _decay(freq, dur, amplitude, attack=0.004, harmonics=(1.0,)):
    """Plucked / mallet tone: fast attack then exponential decay, with optional
    added harmonics (relative amplitudes for freq, 2*freq, 3*freq...)."""
    n = int(_FRAMERATE * dur)
    an = max(1, int(_FRAMERATE * attack))
    frames = bytearray()
    for i in range(n):
        env = (i / an) if i < an else math.exp(-4.0 * (i - an) / max(1, n - an))
        s = 0.0
        for h, ha in enumerate(harmonics, start=1):
            s += ha * math.sin(2 * math.pi * freq * h * i / _FRAMERATE)
        val = max(-1.0, min(1.0, amplitude * env * s))
        frames += struct.pack("<h", int(val * 32767))
    return bytes(frames)


def _clock_click(freq, amplitude):
    """One clock click: a 1 ms attack, then a decay with an 8 ms time constant
    and a 10 ms fade to silence at the end."""
    n = int(_FRAMERATE * _CLICK_SECONDS)
    attack = _FRAMERATE * 0.001
    fade = _FRAMERATE * 0.01
    frames = bytearray()
    for i in range(n):
        t = i / _FRAMERATE
        env = min(1.0, i / attack, (n - i) / fade) * math.exp(-t / 0.008)
        sample = amplitude * env * math.sin(2 * math.pi * freq * t)
        frames += struct.pack("<h", int(sample * 32767))
    return bytes(frames)


def _glide(f0, f1, dur, amplitude):
    """Pitch-glide blip with a quick exponential decay (the water drop)."""
    n = int(_FRAMERATE * dur)
    frames = bytearray()
    phase = 0.0
    for i in range(n):
        frac = i / n
        freq = f0 + (f1 - f0) * frac
        phase += 2 * math.pi * freq / _FRAMERATE
        env = math.exp(-5.0 * frac)
        frames += struct.pack("<h", int(amplitude * env * math.sin(phase) * 32767))
    return bytes(frames)


def _click(dur, amplitude, rng, brightness):
    """One mechanical click: a burst of noise under a fast exponential decay.

    `brightness` (0..1) mixes in the sample-to-sample difference of the noise,
    a crude high-pass: more of it sounds like a small, hard part snapping."""
    n = int(_FRAMERATE * dur)
    frames = bytearray()
    prev = 0.0
    for i in range(n):
        white = rng.uniform(-1.0, 1.0)
        s = (1.0 - brightness) * white + brightness * (white - prev)
        prev = white
        env = math.exp(-9.0 * i / n)
        val = max(-1.0, min(1.0, amplitude * env * s))
        frames += struct.pack("<h", int(val * 32767))
    return bytes(frames)


def _shutter_frames(amplitude):
    """A camera shutter: the blades opening, a short gap, and closing.

    The closing click is lower and softer, which is what makes two clicks read
    as one shutter rather than a double tap. Seeded so the cached file sounds
    the same on every run."""
    rng = random.Random(1826)
    return (_click(0.018, amplitude * 1.6, rng, 0.8)
            + _silence(0.045)
            + _click(0.030, amplitude * 1.1, rng, 0.4))


def _rasp(freq, dur, amplitude, flutter=40.0):
    """A raspy buzz peaking at `amplitude`: a sawtooth built from its first
    harmonics, each at 1/h, so it stays clean of aliasing, under a tremolo at
    `flutter` Hz that adds the rattle a plain tone lacks."""
    n = int(_FRAMERATE * dur)
    fn = max(1, int(_FRAMERATE * 0.006))
    top = min(16, int(_FRAMERATE / 2 / freq))
    wave_ = []
    for i in range(n):
        env = min(1.0, i / fn, (n - i) / fn)
        t = i / _FRAMERATE
        tremolo = 0.65 + 0.35 * math.sin(2 * math.pi * flutter * t)
        wave_.append(env * tremolo * sum(
            math.sin(2 * math.pi * freq * h * t) / h for h in range(1, top + 1)))
    scale = amplitude / max(abs(v) for v in wave_)
    return b"".join(struct.pack("<h", int(v * scale * 32767)) for v in wave_)


def _not_here_frames(amplitude):
    """A key that does nothing in the conversation, usually a message typed
    there by mistake. Short and at half the other cues' level, as it plays
    for every such key, and raspy, so it reads as "wrong" without the length
    of the error buzz."""
    return _rasp(160.0, 0.11, amplitude * 0.5)


def _tool_frames(amplitude):
    """Claude used a tool: one soft mallet tap peaking at about 60% of the
    other cues and decaying at once. A turn can use dozens, so it sits under
    everything else, and its overtones set it apart from the plain beeps that
    ask for attention."""
    return _decay(587.33, 0.08, amplitude * 0.35, harmonics=(1.0, 0.5, 0.25))


def _still_listening_frames(amplitude):
    """The listen lock is on and nothing is happening: one tap, quieter than
    the tool cue, since it repeats for as long as the lock is left on."""
    return _decay(880.0, 0.03, amplitude * 0.2, harmonics=(1.0, 0.3))


def _wind_down_frames(amplitude):
    """Claude stopped because the user said so: one soft tone falling away as
    it fades, the opposite of a cue asking for attention."""
    return _glide(700.0, 350.0, 0.5, amplitude * 0.7)


# Cues that are not a sequence of tones, rendered by a function of amplitude.
_SHAPED_CUES = {
    "drive_shutter": _shutter_frames,
    "not_here": _not_here_frames,
    "tool": _tool_frames,
    "voice_cancel": _wind_down_frames,
    "voice_lock_listening": _still_listening_frames,
}


def _cue_frames(name, amplitude):
    """Raw frames for cue `name`, or None if there is no such cue."""
    shaped = _SHAPED_CUES.get(name)
    if shaped is not None:
        return shaped(amplitude)
    sequence = _CUES.get(name)
    if not sequence:
        return None
    return b"".join(_tone(freq, dur / 1000.0, amplitude) for freq, dur in sequence)


def _is_cue(name):
    return name in _CUES or name in _SHAPED_CUES


def _thinking_frames(style, scale):
    """Raw frames for one play of thinking-cue `style` at volume `scale`."""
    if style == "tick":
        tick = _decay(1150.0, 0.045, 0.22 * scale)
        return tick + _silence(0.10) + tick
    if style == "pulse":
        return _thump(196.0, 0.42, 0.28 * scale)
    if style == "drop":
        return _glide(920.0, 470.0, 0.16, 0.30 * scale)
    if style == "clock":
        # Tick, then a lower tock half a second later: Access Caster's working
        # cue. High and short, so it carries on laptop speakers, which barely
        # reproduce the heartbeat's low thump.
        tick = _clock_click(1800.0, _CLOCK_PEAK * scale)
        tock = _clock_click(1350.0, _CLOCK_PEAK * scale)
        return tick + _silence(0.5 - _CLICK_SECONDS) + tock
    if style == "rising":
        up1 = _decay(440.0, 0.14, 0.22 * scale, harmonics=(1.0, 0.2))
        up2 = _decay(587.33, 0.18, 0.22 * scale, harmonics=(1.0, 0.2))
        return up1 + _silence(0.05) + up2
    # default "heartbeat": "lub" (lower, stronger) then a softer "dub", both well
    # down in pitch so it reads as a heart, not a medical bleep.
    lub = _thump(130.0, 0.10, 0.20 * scale)
    dub = _thump(100.0, 0.11, 0.15 * scale)
    return lub + _silence(0.085) + dub


def _write_wav(path, frames):
    with wave.open(path, "w") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(_FRAMERATE)
        w.writeframes(frames)


def _cached_wav(key, stem, render):
    """The path of a cached .wav holding render()'s sound, or None if it
    cannot be created.

    The file name carries a hash of the sound, so a release that changes a cue
    writes a new file rather than playing the one an earlier version left, and
    removes that earlier one. It is written under a temporary name and
    renamed, so a process killed part way leaves no truncated cue under the
    real name. Rendering costs a few milliseconds, once per cue per process."""
    cached = _wav_cache.get(key)
    if cached and os.path.exists(cached):
        return cached
    try:
        frames = render()
        digest = hashlib.sha256(frames).hexdigest()[:12]
        folder = paths.sounds_dir()
        name = f"{stem}_{digest}.wav"
        path = os.path.join(folder, name)
        if not os.path.exists(path):
            partial = f"{path}.{os.getpid()}.part"
            _write_wav(partial, frames)
            os.replace(partial, path)
            _remove_earlier(folder, stem, name)
        _wav_cache[key] = path
        return path
    except (OSError, wave.Error, ValueError) as exc:
        if key not in _wav_failed:
            _wav_failed.add(key)
            log(f"sounds: {stem} could not be written, so it is silent: {exc}")
        return None


def _remove_earlier(folder, stem, keep):
    """Delete this cue's files from earlier releases. Matched on the exact
    stem and hash shape: "cue_voice_start" is a prefix of
    "cue_voice_start_assistant", a different cue."""
    earlier = re.compile(re.escape(stem) + r"_[0-9a-f]{12}\.wav")
    for name in os.listdir(folder):
        if name != keep and earlier.fullmatch(name):
            # One still playing in an older Claudio cannot go; the next
            # change of cue tries again.
            with contextlib.suppress(OSError):
                os.remove(os.path.join(folder, name))


def _build_cue_wav(name, level):
    if not _is_cue(name):
        return None
    amp = _CUE_AMPLITUDE * _scale_for(level)
    return _cached_wav((name, level), f"cue_{name}_{level}",
                       lambda: _cue_frames(name, amp))


def _build_thinking_wav(style, level):
    return _cached_wav(("thinking", style, level),
                       f"thinking_{style}_{level}",
                       lambda: _thinking_frames(style, _scale_for(level)))


def play(cue_name):
    """Play a named cue asynchronously. Unknown names, the disabled state and the
    background rules are all handled here; callers just say what happened."""
    _follow()
    if not _enabled or not _is_cue(cue_name):
        return
    if not _cue_enabled.get(cue_name, True):
        return
    level = _current_level()
    if level is None:
        return
    path = _build_cue_wav(cue_name, level)
    if path:
        play_wav(path)


def play_full(cue_name):
    """Play a cue at full volume and return how long it lasts, in seconds, so
    the caller can let it finish before speaking.

    Ignores the background volume rules, for the cues that exist BECAUSE
    Claudio is in the background: Self Drive's, with another app in front by
    definition, and voice's, used from any app. Dimming the one signal of what
    is happening inverts its purpose. The per-cue toggles still apply.
    """
    _follow()
    if not _enabled or not _is_cue(cue_name):
        return 0.0
    if not _cue_enabled.get(cue_name, True):
        return 0.0
    path = _build_cue_wav(cue_name, "full")
    if path:
        play_wav(path)
        return _wav_seconds(path)
    return 0.0


def _wav_seconds(path):
    try:
        with wave.open(path, "r") as w:
            return w.getnframes() / float(w.getframerate())
    except (OSError, wave.Error):
        return 0.0


def _play_thinking(style, full=False):
    """One tick in `style`, under the thinking toggle. `full` ignores the
    background rules, for the reason `play_full` does."""
    _follow()
    if not _enabled or not _cue_enabled["thinking"]:
        return
    level = "full" if full else _current_level()
    if level is None:
        return
    path = _build_thinking_wav(style, level)
    if path:
        play_wav(path)


def play_heartbeat():
    """Play one thinking tick in the currently chosen style. Respects the on/off
    toggle and the same focus/background rules as the other cues."""
    _play_thinking(_thinking_style)


def play_clock():
    """Play one tick-tock, for work that runs longer than a turn and reports
    no progress, such as installing Claude Code. Whatever the chosen thinking
    style, under the same toggles and background rules as the thinking tick:
    a reassurance that the window is alive, played once a second."""
    _play_thinking("clock")


def play_heartbeat_full():
    """Play one thinking tick at full volume, for a Self Drive run or a voice
    turn, ignoring the background rules for the reason `play_full` does. The
    silence it fills can run past 20 seconds, which reads as an app that has
    died. Governed by the ordinary "thinking" toggle: same sound, same
    meaning.
    """
    _play_thinking(_thinking_style, full=True)


def preview_thinking(style):
    """Play a thinking-cue style once at full volume, for auditioning in the
    settings dialog. Ignores the focus/background rules and the master toggle so
    the user always hears what they picked while choosing."""
    path = _build_thinking_wav(style, "full")
    if path:
        play_wav(path)
