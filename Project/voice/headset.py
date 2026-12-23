"""What is played as the microphone opens, on a headset that goes silent then.

A headset with a microphone has one mode for listening and another for calls.
Opening the microphone moves it to the second, and its earphones drop out
while it switches, taking whatever is played in that moment with them. It
drops back a few seconds after the microphone closes, so this happens at
nearly every press of the voice key.
"""

import threading

import sound_devices
import sounds
from applog import log


# Bluetooth changes profile, which is slow. On AirPods Pro, 1 s loses the
# first words of a line.
BLUETOOTH_GAP_S = 2.0
# Measured on a Logi Zone 750, a USB headset: silent for a little under 0.4 s.
WIRED_GAP_S = 0.5


def _is(question):
    try:
        return question()
    except Exception as exc:  # noqa: BLE001 - logged, and unknown is an answer
        log(f"voice: microphone connection not read: {exc!r}", name="voice")
        return None


def line_wait():
    """How long after the microphone opens a spoken line waits. Unknown is
    treated as Bluetooth: a late line is better than one with its start
    missing."""
    if _is(sound_devices.input_is_wired_headset):
        return WIRED_GAP_S
    if _is(sound_devices.input_is_bluetooth) is False:
        return 0.0
    return BLUETOOTH_GAP_S


def play_start_cue(cue, still_open):
    """Play the cue that says the microphone is open, where it can be heard.

    Late on a wired headset, whose gap is short enough to wait out. The
    microphone is already recording, so somebody who does not wait for the cue
    loses nothing. At once on Bluetooth, though the cue may be lost: two
    seconds late, it would come after the user had started talking.

    `still_open()`: asked before a late cue, which must not follow the sound
    of the microphone closing."""
    if not _is(sound_devices.input_is_wired_headset):
        sounds.play_full(cue)
        return

    def late():
        if still_open():
            sounds.play_full(cue)

    timer = threading.Timer(WIRED_GAP_S, late)
    timer.daemon = True
    timer.start()
