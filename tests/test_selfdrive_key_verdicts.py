"""What a step reports after a key: focus moving, the window only redrawing,
the key going to the screen reader's quick navigation, the app answering by
announcing, or the window closing."""

import pytest

from selfdrive import reports
from win.selfdrive import native, uia


pytestmark = pytest.mark.usefixtures("live_windows")


def test_a_key_that_reads_exactly_as_before_claims_no_move(monkeypatch):
    # Notepad's editor can come back with a new runtime id after a key that
    # changes nothing, which must not be reported as focus moving.
    channel = native.NativeChannel()
    before = uia.Focus((1,), "Text editor", "document", "Hello", None)
    after = uia.Focus((2,), "Text editor", "document", "Hello", None)
    monkeypatch.setattr(channel, "_settled_focus", lambda _f, *a, **_k: after)
    result = channel._key_verdict(7, ("same",), before, "pressed x")
    assert result.evidence == native.NO_EVIDENCE
    assert "moved" not in result.detail.split("whether")[0]


def test_text_added_past_the_reported_part_is_a_change():
    long = "x" * 200
    before = uia.Focus(1, "Body", "edit", long[:80] + "...", None, 200)
    after = uia.Focus(1, "Body", "edit", long[:80] + "...", None, 230)
    assert native._focus_changed(before, after)


# ---- a key that changes only what is drawn ---------------------------------

def unchanged_key(monkeypatch, redrew):
    channel = native.NativeChannel()
    here = uia.Focus((1,), "Text editor", "document", "Hello", None)
    monkeypatch.setattr(channel, "_settled_focus", lambda _f, *a, **_k: here)
    monkeypatch.setattr(native.capture, "fingerprint", lambda _hwnd: "after")
    monkeypatch.setattr(native.capture, "moved", lambda _a, _b: redrew)
    return channel._key_verdict(7, ("same",), here, "pressed ctrl++",
                                still="before")


def test_a_key_that_only_redraws_is_reported_as_a_redraw(monkeypatch):
    # Notepad's zoom changes neither focus nor the text.
    result = unchanged_key(monkeypatch, redrew=True)
    assert result.evidence == native.REDREW
    assert reports.outcome({"outcome": "done", "detail": result.detail,
                           "landed": None, "evidence": result.evidence}
                          ).startswith("Sent (")


def test_a_key_with_no_redraw_still_says_it_cannot_tell(monkeypatch):
    result = unchanged_key(monkeypatch, redrew=False)
    assert result.evidence == native.NO_EVIDENCE


# ---- a screen reader's quick navigation key --------------------------------

def quick_nav_key(monkeypatch, in_document, role="button"):
    channel = native.NativeChannel()
    here = uia.Focus((1,), "Mute", role, None, None)
    monkeypatch.setattr(channel, "_settled_focus", lambda _f, *a, **_k: here)
    monkeypatch.setattr(native.capture, "fingerprint", lambda _hwnd: "after")
    monkeypatch.setattr(native.capture, "moved", lambda _a, _b: True)
    monkeypatch.setattr(native.uia, "focus_in_document", lambda: in_document)
    return channel._key_verdict(7, ("same",), here, "pressed p",
                                reader_may_take=True, quick_nav=True,
                                still="before")


def test_a_letter_in_a_page_is_the_readers_and_not_a_failure(monkeypatch):
    # The reader scrolls to the paragraph, which redraws the page: that is not
    # the page doing something.
    result = quick_nav_key(monkeypatch, in_document=True)
    assert result.evidence == native.READER
    said = reports.outcome({"outcome": "done", "detail": result.detail,
                           "landed": None, "evidence": result.evidence})
    assert said.startswith("Sent to your screen reader")
    assert "Do NOT repeat" not in said


def test_a_letter_outside_a_document_is_not_called_the_readers(monkeypatch):
    assert quick_nav_key(monkeypatch, in_document=False).evidence != native.READER


def test_a_letter_in_a_control_that_takes_letters_is_not_the_readers(
        monkeypatch):
    # A list's type-ahead, even inside a page.
    result = quick_nav_key(monkeypatch, in_document=True, role="list item")
    assert result.evidence != native.READER


def test_quick_navigation_presses_every_time(monkeypatch):
    # Focus standing still is the reader's cursor moving, not the end of a
    # list, so P three times is three presses.
    channel = native.NativeChannel()
    here = uia.Focus((1,), "Mute", "button", None, None)
    sent = []
    monkeypatch.setattr(native, "_send", lambda events: sent.append(events))
    monkeypatch.setattr(native, "_drain", lambda _hwnd: None)
    monkeypatch.setattr(channel, "_settled_focus", lambda _f, *a, **_k: here)
    monkeypatch.setattr(channel, "_key_verdict",
                        lambda *a, **_k: native.ActionResult(None, native.READER,
                                                            "sent"))
    result = channel._press_repeatedly(7, "p", [["p"]], 3, None, ("same",), here,
                                       True, quick_nav=True)
    assert len(sent) == 3
    assert "stopped there" not in result.detail


def test_a_window_moving_by_itself_gives_no_picture_to_judge_by(monkeypatch):
    # A playing video redraws whatever the key did.
    frames = iter(["frame 1", "frame 2"])
    monkeypatch.setattr(native.capture, "fingerprint", lambda _hwnd: next(frames))
    monkeypatch.setattr(native.capture, "moved", lambda a, b: a != b)
    monkeypatch.setattr(native, "_STILL_GAP", 0)
    assert native._still_picture(7) is None


# ---- buttons that answer by announcing, as in Calculator -------------------

def test_an_answered_step_does_not_say_nothing_changed():
    # Calculator announces "Display is 7" while its witness stays put.
    said = reports.outcome({
        "outcome": "done", "landed": None, "evidence": native.NO_EVIDENCE,
        "detail": "activated 7, but nothing observable changed.",
        "action": "activated 7"}, answered=True)
    assert said == "Sent (activated 7)."


def test_focus_on_the_pressed_button_ends_the_wait_soon(monkeypatch):
    channel = native.NativeChannel()
    seven = uia.Focus((7,), "Seven", "button", "", None)
    monkeypatch.setattr(native.uia, "focus_in", lambda **_kwargs: seven)
    monkeypatch.setattr(native, "_POLL", 0.01)
    began = native.time.monotonic()
    after = channel._settled_focus(
        uia.Focus((1,), "Display", "text", "", None), budget=5,
        ignore=lambda _focus: True, grace=0.05)
    assert after is seven
    assert native.time.monotonic() - began < 1


def test_a_key_that_closes_the_window_says_so(monkeypatch):
    channel = native.NativeChannel()
    monkeypatch.setattr(native.win32gui, "IsWindow", lambda _hwnd: False)
    here = uia.Focus((1,), "Message", "edit", "", None)
    monkeypatch.setattr(channel, "_settled_focus", lambda _f, *a, **_k: here)
    result = channel._key_verdict(7, ("same",), here, "pressed alt+f4")
    assert result.detail == "pressed alt+f4, and the window closed."
