"""The Mac's posted input for Self Drive (`mac/selfdrive/keyboard`,
`presence`, `reader_audio`), with the layout and the posting faked: nothing
here presses a key."""

import pytest


pytest.importorskip("Quartz")

import Quartz

from mac.selfdrive import keyboard, presence, reader_audio
from selfdrive import keys
from selfdrive.channel import ChannelError


# A US layout's few keys: (Mac key code, needs Shift).
US = {"a": (0, False), "s": (1, False), "z": (6, False), "/": (44, False),
      "?": (44, True), ",": (43, False), "=": (24, False), "+": (24, True),
      "1": (18, False), "!": (18, True)}


@pytest.fixture(autouse=True)
def us_layout(monkeypatch):
    monkeypatch.setattr(keyboard, "_layout", lambda: US)


@pytest.fixture
def posted(monkeypatch):
    events = []

    def post(event):
        events.append((Quartz.CGEventGetType(event),
                       Quartz.CGEventGetIntegerValueField(
                           event, Quartz.kCGKeyboardEventKeycode),
                       Quartz.CGEventGetFlags(event)
                       & ~Quartz.kCGEventFlagMaskNonCoalesced))

    monkeypatch.setattr(keyboard, "_post", post)
    return events


@pytest.mark.parametrize("key,expected", [
    ("cmd+s", ([keyboard.VK_LWIN], ord("S"))),
    ("Command + S", ([keyboard.VK_LWIN], ord("S"))),
    ("win+s", ([keyboard.VK_LWIN], ord("S"))),
    ("option+shift+z", ([keyboard.VK_MENU, keys.SHIFT], ord("Z"))),
    ("cmd+?", ([keyboard.VK_LWIN, keys.SHIFT], 0xBF)),
    ("cmd+comma", ([keyboard.VK_LWIN], 0xBC)),
    ("cmd++", ([keyboard.VK_LWIN], keyboard.VK_OEM_PLUS)),
    ("shift+tab", ([keys.SHIFT], keys.TAB)),
    ("page_down", ([], keys.PAGE_DOWN)),
    ("ctrl", ([], keyboard.VK_CONTROL)),
])
def test_keys_are_read_as_windows_codes(key, expected):
    assert keyboard.parse_key(key) == expected


@pytest.mark.parametrize("key", ["cmd+squiggle", "hyper+s", "cmd+é", "menu"])
def test_a_key_it_cannot_press_is_refused(key):
    with pytest.raises(ChannelError):
        keyboard.parse_key(key)


def test_a_character_off_the_layout_is_typed_as_itself():
    assert keyboard.typed_character("é") == "é"
    assert keyboard.typed_character("a") is None


def test_a_chord_presses_its_modifiers_as_keys_and_releases_them(posted):
    keyboard.press([keyboard.VK_LWIN, keys.SHIFT], ord("S"))
    command, shift = (Quartz.kCGEventFlagMaskCommand,
                      Quartz.kCGEventFlagMaskShift)
    changed, down, up = (Quartz.kCGEventFlagsChanged, Quartz.kCGEventKeyDown,
                         Quartz.kCGEventKeyUp)
    assert posted == [(changed, 55, command), (changed, 56, command | shift),
                      (down, 1, command | shift), (up, 1, command | shift),
                      (changed, 56, command), (changed, 55, 0)]


def test_modifiers_come_up_even_when_the_key_fails(posted, monkeypatch):
    real = keyboard._key

    def failing(source, code, down, flags):
        if code == 1:
            raise RuntimeError("posting failed")
        real(source, code, down, flags)

    monkeypatch.setattr(keyboard, "_key", failing)
    with pytest.raises(RuntimeError):
        keyboard.press([keyboard.VK_LWIN], ord("S"))
    assert posted[-1][1:] == (55, 0)


def test_a_modifier_alone_is_pressed_and_released(posted):
    keyboard.press([], keyboard.VK_CONTROL)
    assert [code for _kind, code, _flags in posted] == [59, 59]
    assert posted[-1][2] == 0


def test_voiceovers_copy_of_a_posted_key_is_matched_once(posted):
    keyboard.press([], keyboard.VK_LEFT)
    assert keyboard.claim_echo(123)
    assert not keyboard.claim_echo(123)


def test_a_key_the_drive_did_not_post_is_not_an_echo():
    assert not keyboard.claim_echo(124)


def test_presence_judges_keys():
    never = lambda: pytest.fail("asked whether it was an echo")  # noqa: E731
    chord = (Quartz.kCGEventFlagMaskControl | Quartz.kCGEventFlagMaskCommand
             | Quartz.kCGEventFlagMaskShift)
    assert presence.judge_key(keyboard.STAMP, 0, never) is presence.PASS
    assert presence.judge_key(0, chord, never) is presence.PASS
    assert presence.judge_key(0, 0, lambda: True) is presence.PASS
    assert presence.judge_key(0, 0, lambda: False) is presence.PAUSE
    partial = Quartz.kCGEventFlagMaskControl | Quartz.kCGEventFlagMaskShift
    assert presence.judge_key(0, partial, lambda: False) is presence.PAUSE


class Audio:
    """VoiceOver playing once, after which the listener is stopped."""

    def __init__(self, listener_stop):
        self._stop = listener_stop

    def playing(self):
        self._stop.set()
        return True


def test_the_reader_listener_follows_voiceovers_output():
    times = iter([1.0, 5.0])
    listener = reader_audio.Listener(audio=object(), clock=lambda: next(times),
                                     tap=lambda: None)
    listener._audio = Audio(listener._stop)
    listener._listen()
    assert listener.last_sound == 5.0


class _Sounding:
    """A listener that has just heard VoiceOver, whatever the time."""

    def __init__(self, clock, heard):
        self._clock = clock
        self.heard = heard

    @property
    def last_sound(self):
        return self._clock[0]


def _waited(heard):
    clock = [0.0]

    def sleep(seconds):
        clock[0] += seconds

    return reader_audio.wait_until_quiet(_Sounding(clock, heard),
                                         clock=lambda: clock[0], sleep=sleep)


def test_without_the_tap_a_step_waits_no_longer_than_the_cap():
    # VoiceOver's output state stays on through long silences.
    assert _waited(heard=False) == pytest.approx(reader_audio.UNHEARD_LONGEST,
                                                 abs=0.1)


def test_with_the_tap_a_reader_still_talking_is_waited_for_longer():
    assert _waited(heard=True) > reader_audio.UNHEARD_LONGEST + 1
