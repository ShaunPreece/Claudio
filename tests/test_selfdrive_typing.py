"""Typing into a field: text arrives as it was written.

  - Emoji go as surrogate pairs, and line breaks are pasted rather than typed.
  - Each character waits for the one before it to show.
  - A WinUI field never moves the Win32 witness, so its own value is the
    evidence, and a field that drops the typing is pasted into.
  - Typing is refused where letters would act: a button, an open menu.
"""

import pytest
import win32con

from helpers import FakeNarrator, QuietChannel, bare_run
from selfdrive.channel import MOVED, ActionResult, ChannelError, Target
from win.selfdrive import native, uia


pytestmark = pytest.mark.usefixtures("live_windows")


def test_an_emoji_goes_as_its_surrogate_pair():
    events = native._unicode_events("a\U0001F600")
    units = [event.ki.wScan for event in events[::2]]
    assert units == [ord("a"), 0xD83D, 0xDE00]
    assert all(event.ki.dwFlags & native.KEYEVENTF_UNICODE for event in events)


@pytest.mark.parametrize("text", ["line one\nline two", "short\r\n"])
def test_a_line_break_is_pasted_not_typed(monkeypatch, text):
    channel = native.NativeChannel()
    pasted, typed = [], []
    monkeypatch.setattr(channel, "_require_focus", lambda _target: 7)
    monkeypatch.setattr(native, "_witness", lambda _hwnd: ("same",))
    monkeypatch.setattr(native, "_drain", lambda *_args, **_kw: True)
    monkeypatch.setattr(native.uia, "focus_in", lambda **_kwargs: None)

    def paste(t, _hwnd, _focus):
        pasted.append(t)
        return True

    monkeypatch.setattr(channel, "_paste", paste)
    monkeypatch.setattr(native, "_send", lambda events: typed.append(events))
    channel.type_text(Target(7, "Notepad"), text)
    assert pasted == [text] and typed == []


def test_a_clipboard_not_put_back_is_told_to_the_user(monkeypatch):
    channel = native.NativeChannel()
    monkeypatch.setattr(channel, "_require_focus", lambda _target: 7)
    monkeypatch.setattr(native, "_witness", lambda _hwnd: ("same",))
    monkeypatch.setattr(native, "_drain", lambda *_args, **_kw: True)
    monkeypatch.setattr(native.uia, "focus_in", lambda **_kwargs: None)
    monkeypatch.setattr(channel, "_paste", lambda *_args: False)
    result = channel.type_text(Target(7, "Notepad"), "x" * 40)
    assert "could not be put back" in result.detail
    assert "what you had copied" in result.warning


def test_a_steps_warning_is_said_aloud():
    # Aloud, so a silent drive says it too: tool results are not spoken
    # during a drive, so the user hears it from the run or not at all.
    narrator = FakeNarrator()
    run = bare_run(QuietChannel(), narrator=narrator)
    run._perform("type it", lambda: ActionResult(
        True, MOVED, "typed.", warning="The clipboard holds the typed text."))
    assert narrator.aloud == ["The clipboard holds the typed text."]


def test_typing_into_a_button_is_refused_before_a_key_is_sent(monkeypatch):
    channel = native.NativeChannel()
    sent = []
    monkeypatch.setattr(channel, "_require_focus", lambda _target: 5)
    monkeypatch.setattr(native.uia, "focus_in", lambda **_kw: uia.Focus(
        (1,), "Send", "button", None, None))
    monkeypatch.setattr(native, "_type_paced", sent.append)
    with pytest.raises(ChannelError, match="button 'Send'"):
        channel.type_text(Target(5, "Claudio"), "hello")
    assert sent == []


def test_typing_into_an_open_menu_is_refused(monkeypatch):
    # Each letter would choose the item it is the access key of.
    channel = native.NativeChannel()
    sent = []
    monkeypatch.setattr(channel, "_require_focus", lambda _target: 5)
    monkeypatch.setattr(native.uia, "focus_in", lambda **_kw: uia.Focus(
        (1,), "Context", "menu", None, None))
    monkeypatch.setattr(native, "_type_paced", sent.append)
    with pytest.raises(ChannelError, match="does not take text"):
        channel.type_text(Target(5, "Notepad"), "x")
    assert sent == []


def test_a_typed_character_is_never_named_in_the_log():
    from win.selfdrive.presence import key_label
    assert key_label(0x09) == "key 0x09"
    for vk in (0x41, 0x31, 0x20, 0x61, 0xBA):
        assert key_label(vk) == "a character key"


# ---- WinUI fields, as in Hydra ---------------------------------------------

def field(value):
    return uia.Focus(("edit",), "Find in INBOX", "edit", value, None)


def test_typed_text_is_judged_by_the_focused_field(monkeypatch):
    # A WinUI field never moves the Win32 witness, so the field's own value is
    # the evidence.
    channel = native.NativeChannel()
    readings = iter([field(""), field("hello")])
    monkeypatch.setattr(native.uia, "focus_in", lambda **_kwargs: next(readings))
    monkeypatch.setattr(channel, "_require_focus", lambda _target: 7)
    monkeypatch.setattr(native, "_witness", lambda _hwnd: ("same",))
    monkeypatch.setattr(native, "_drain", lambda _hwnd: False)
    monkeypatch.setattr(native, "_send", lambda _events: None)
    monkeypatch.setattr(native.uia, "focused_text", lambda: None)
    monkeypatch.setattr(native, "_KEY_GAP", 0)
    result = channel.type_text(Target(7, "Hydra"), "hello")
    assert result.evidence == native.MOVED
    assert "edit 'Find in INBOX' now shows 'hello'" in result.detail


def test_a_paste_is_seen_by_the_field_without_the_witness(monkeypatch):
    readings = iter([field("a long phrase")])
    monkeypatch.setattr(native.uia, "focus_in", lambda **_kwargs: next(readings))
    monkeypatch.setattr(native, "_witness", lambda _hwnd: ("same",))
    monkeypatch.setattr(native, "_POLL", 0)
    assert native._wait_for_paste(7, field("")) is True


class _NoClipboard:
    restored = True

    def __init__(self, _text):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


def _paste_twice_if(monkeypatch, reading):
    """How many times Ctrl+V is sent when the first paste shows nothing and
    the field then reads `reading`."""
    sent = []
    seen = iter([False, True])
    monkeypatch.setattr(native.clipboard, "Borrowed", _NoClipboard)
    monkeypatch.setattr(native, "_send", sent.append)
    monkeypatch.setattr(native, "_wait_for_paste", lambda *_args: next(seen))
    monkeypatch.setattr(native.uia, "focus_in", lambda **_kwargs: reading)
    native.NativeChannel()._paste("a long phrase", 7, reading)
    return len(sent)


def test_a_paste_the_field_shows_never_arrived_is_sent_again(monkeypatch):
    # A paste landing while another program reads the clipboard pastes
    # nothing, and a field that reports its value proves it.
    assert _paste_twice_if(monkeypatch, field("")) == 2


def test_a_paste_into_a_field_with_no_value_is_not_doubled(monkeypatch):
    # With no value pattern the field reads empty whatever it holds, so the
    # first paste may have arrived.
    assert _paste_twice_if(monkeypatch, field(None)) == 1


def typing_into(monkeypatch, channel, readings):
    """Type into a field that reads back `readings` in turn, the last one for
    good, and report what was sent and what was pasted."""
    sent, pasted = [], []
    left = list(readings)
    monkeypatch.setattr(native, "_FOCUS_SETTLE", 0)
    monkeypatch.setattr(native.uia, "focus_in",
                        lambda **_kwargs: left.pop(0) if len(left) > 1
                        else left[0])
    monkeypatch.setattr(channel, "_require_focus", lambda _target: 7)
    monkeypatch.setattr(native, "_witness", lambda _hwnd: ("same",))
    monkeypatch.setattr(native, "_drain", lambda _hwnd: False)
    monkeypatch.setattr(native, "_send", lambda events: sent.append(events))
    monkeypatch.setattr(native.uia, "focused_text", lambda: None)
    monkeypatch.setattr(native, "_KEY_GAP", 0)
    monkeypatch.setattr(channel, "_paste",
                        lambda text, _hwnd, _focus: pasted.append(text))
    return sent, pasted


def test_each_character_waits_for_the_one_before_to_show(monkeypatch):
    # Sent as one batch, "Alpha beta" can reach a Notepad busy after the space
    # as "Alpha aaaa".
    shown = [""]
    sent = []

    def send(events):
        sent.append("".join(chr(event.ki.wScan) for event in events[::2]))
        shown[0] += sent[-1]

    monkeypatch.setattr(native, "_send", send)
    monkeypatch.setattr(native.uia, "focused_text", lambda: shown[0])
    native._type_paced("ab c")
    assert sent == ["a", "b", " ", "c"]


def test_a_field_that_never_shows_a_key_is_never_sent_one_twice(monkeypatch):
    # Waited on for the first key and for the next as the probe, then typed
    # unwatched: a resend into a field that takes keys unseen would double one.
    waits, sent = [], []
    monkeypatch.setattr(native, "_send", sent.append)
    monkeypatch.setattr(native.uia, "focused_text", lambda: "same")
    monkeypatch.setattr(native.uia, "focus_in", lambda **_kwargs: None)
    monkeypatch.setattr(native, "_shown_after",
                        lambda before: waits.append(before))
    monkeypatch.setattr(native, "_KEY_GAP", 0)
    native._type_paced("abc")
    assert waits == ["same", "same"]
    assert len(sent) == 3


class _Field:
    """A text field fed by `native._send`: typed characters land at the end,
    Backspace removes the last. Send numbers in `drop` are lost; those in
    `late` show only with the next send."""

    def __init__(self, drop=(), late=()):
        self.value = ""
        self.sends = 0
        self.backspaces = 0
        self._drop, self._late, self._held = set(drop), set(late), ""

    def send(self, events):
        self.sends += 1
        down = [event.ki for event in events
                if not event.ki.dwFlags & native.KEYEVENTF_KEYUP]
        if down and down[0].wVk == native.win32con.VK_BACK:
            self.backspaces += 1
            self.value = self.value[:-1]
            return
        typed = "".join(chr(key.wScan) for key in down)
        if self.sends in self._drop:
            return
        if self.sends in self._late:
            self._held += typed
            return
        self.value += self._held + typed
        self._held = ""


@pytest.fixture
def fake_field(monkeypatch):
    def make(**kwargs):
        made = _Field(**kwargs)
        monkeypatch.setattr(native, "_send", made.send)
        monkeypatch.setattr(native.uia, "focused_text", lambda: made.value)
        monkeypatch.setattr(native.uia, "focus_in", lambda **_kwargs: None)
        monkeypatch.setattr(native, "_KEY_ARRIVAL", 0.01)
        monkeypatch.setattr(native, "_KEY_POLL", 0)
        return made
    return make


def test_a_dropped_character_is_put_back_in_order(fake_field):
    # Notepad can drop a typed character with no modifier down.
    typed = fake_field(drop={1})
    native._type_paced("tes")
    assert typed.value == "tes"
    assert typed.backspaces == 1


def test_a_slow_character_is_not_typed_twice(fake_field):
    typed = fake_field(late={1})
    native._type_paced("abc")
    assert typed.value == "abc"
    assert typed.backspaces == 0


def test_a_dropped_letter_of_a_pair_is_typed_once_more(fake_field):
    typed = fake_field(drop={1})
    native._type_paced("ll")
    assert typed.value == "ll"
    assert typed.backspaces == 0


def test_an_emoji_is_typed_as_one_character(monkeypatch):
    sent = []
    monkeypatch.setattr(native, "_send", sent.append)
    monkeypatch.setattr(native.uia, "focused_text", lambda: None)
    monkeypatch.setattr(native, "_KEY_GAP", 0)
    native._type_paced("\U0001F600")
    assert len(sent) == 1 and len(sent[0]) == 4


def test_a_field_that_drops_the_typing_is_pasted_into(monkeypatch):
    # Hydra's command search re-selects its own contents between keystrokes,
    # so eight typed characters leave only the last one.
    channel = native.NativeChannel()
    readings = [field(""), field("k"), field("put back")]
    sent, pasted = typing_into(monkeypatch, channel, readings)
    result = channel.type_text(Target(7, "Hydra"), "put back")
    assert pasted == ["put back"]
    # Select all first, or the paste adds to what the typing left behind.
    assert [event.ki.wVk for event in sent[-1]] == [
        win32con.VK_CONTROL, ord("A"), ord("A"), win32con.VK_CONTROL]
    assert "pasted 8 characters after the field dropped the typing" in (
        result.detail)
    assert "now shows 'put back'" in result.detail


def test_the_paste_over_dropped_typing_is_judged_after_the_select(monkeypatch):
    # Ctrl+A selects what the typing left, which against the reading from
    # before it looks like the paste arriving, and the clipboard would go back
    # before the target had pasted.
    channel = native.NativeChannel()
    selected = uia.Focus(("edit",), "Find in INBOX", "edit", "k", None,
                         selection="k")
    readings = [field(""), field("k"), selected, field("put back")]
    typing_into(monkeypatch, channel, readings)
    judged_by = []
    monkeypatch.setattr(channel, "_paste",
                        lambda _text, _hwnd, focus: judged_by.append(focus))
    channel.type_text(Target(7, "Hydra"), "put back")
    assert judged_by == [selected]


def test_a_field_that_took_the_typing_is_left_alone(monkeypatch):
    channel = native.NativeChannel()
    readings = [field(""), field("put back")]
    _sent, pasted = typing_into(monkeypatch, channel, readings)
    channel.type_text(Target(7, "Hydra"), "put back")
    assert pasted == []


def test_a_field_that_held_text_is_not_pasted_over(monkeypatch):
    # The repair selects all, so in a document that already held text it
    # would erase every line, not just the phrase that was dropped.
    channel = native.NativeChannel()
    readings = [field("First line"), field("First line ")]
    _sent, pasted = typing_into(monkeypatch, channel, readings)
    channel.type_text(Target(7, "Notepad"), " second phrase")
    assert pasted == []


def test_a_field_with_no_value_of_its_own_is_not_pasted_into(monkeypatch):
    # A multiline editor has no value pattern, so it reads as empty however
    # much it holds: nothing to judge the typing by.
    channel = native.NativeChannel()
    editor = uia.Focus(("document",), "Text editor", "document", "", None)
    readings = [editor]
    _sent, pasted = typing_into(monkeypatch, channel, readings)
    channel.type_text(Target(7, "Notepad"), "put back")
    assert pasted == []


def test_typing_that_moved_focus_is_not_pasted_again(monkeypatch):
    # Something else took the keys; the field is no longer where they go.
    channel = native.NativeChannel()
    readings = [field(""), uia.Focus(("list",), "Results", "list item",
                                     "Put back", None)]
    _sent, pasted = typing_into(monkeypatch, channel, readings)
    channel.type_text(Target(7, "Hydra"), "put back")
    assert pasted == []
