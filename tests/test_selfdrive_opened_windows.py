"""Windows' Self Drive takes over a window a step opens or leaves in front,
and moves sliders, as the Mac's does (`win.selfdrive.native`, `uia`)."""

from types import SimpleNamespace

import pytest

from selfdrive.channel import MOVED, NO_EVIDENCE, ActionResult, Target
from win.selfdrive import native, uia


def _opened(monkeypatch, front, app_windows):
    monkeypatch.setattr(native.win32gui, "GetForegroundWindow", lambda: front)
    monkeypatch.setattr(native, "_app_windows", lambda pid: set(app_windows))
    monkeypatch.setattr(native.DesktopChannel, "_target_of",
                        staticmethod(lambda hwnd: Target(hwnd, f"Window {hwnd}")))


def test_a_new_window_in_front_becomes_the_target(monkeypatch):
    """Ctrl+N's new document has the keyboard."""
    _opened(monkeypatch, front=9, app_windows={7, 9})
    pressed = ActionResult(None, NO_EVIDENCE, "pressed ctrl+n.")
    result = native._with_opened(pressed, 7, 100, before={7})
    assert result.landed and result.evidence == MOVED
    assert result.opened.key == "9"
    assert "now the target" in result.detail


def test_a_window_already_open_is_not_taken(monkeypatch):
    _opened(monkeypatch, front=9, app_windows={7, 9})
    pressed = ActionResult(None, NO_EVIDENCE, "pressed tab.")
    assert native._with_opened(pressed, 7, 100, before={7, 9}) is pressed


def test_a_dialog_is_left_to_its_window(monkeypatch):
    """A dialog is owned, so `_app_windows` never lists it."""
    _opened(monkeypatch, front=12, app_windows={7})
    pressed = ActionResult(None, NO_EVIDENCE, "pressed Save As.")
    assert native._with_opened(pressed, 7, 100, before={7}) is pressed


def test_a_window_in_front_after_the_target_closes_becomes_the_target(
        monkeypatch):
    _opened(monkeypatch, front=9, app_windows={9})
    monkeypatch.setattr(native.win32gui, "IsWindow", lambda hwnd: hwnd != 7)
    monkeypatch.setattr(native.win32gui, "GetWindowText",
                        lambda hwnd: "Untitled")
    monkeypatch.setattr(native, "_pid_of", lambda hwnd: 100)
    result = native._closed(7, "pressed New Document", pid=100)
    assert result.opened.key == "9"
    assert "in front in its place" in result.detail


def test_a_closed_target_with_no_window_of_its_app_is_only_reported(
        monkeypatch):
    _opened(monkeypatch, front=0, app_windows=set())
    monkeypatch.setattr(native.win32gui, "IsWindow", lambda hwnd: False)
    monkeypatch.setattr(native, "_REPLACED_WITHIN", 0)
    result = native._closed(7, "pressed Cancel", pid=100)
    assert result.opened is None
    assert result.detail == "pressed Cancel, and the window closed."


@pytest.mark.parametrize("change", [
    lambda result: result.noted("A note."),
    lambda result: native._noting_held(result, ("Shift",)),
])
def test_a_note_keeps_the_window_that_opened(change):
    opened = Target(9, "Untitled")
    result = change(ActionResult(True, MOVED, "pressed it", action="pressed",
                                 warning="Careful.", opened=opened))
    assert result.opened is opened
    assert result.detail.startswith("pressed it. ")
    assert result.action.startswith("pressed. ")
    assert result.warning.startswith("Careful.")


def test_opening_a_window_keeps_what_the_user_must_hear(monkeypatch):
    _opened(monkeypatch, front=9, app_windows={7, 9})
    pressed = ActionResult(None, NO_EVIDENCE, "pressed ctrl+n.",
                           warning="Shift was held down.")
    result = native._with_opened(pressed, 7, 100, before={7})
    assert result.warning == "Shift was held down."


def test_typing_that_closes_the_target_moves_to_the_window_in_its_place(
        monkeypatch):
    """The process is the target's own, not an earlier step's."""
    _opened(monkeypatch, front=9, app_windows={9})
    gone = []
    monkeypatch.setattr(native.win32gui, "IsWindow", lambda _hwnd: not gone)
    monkeypatch.setattr(native.win32gui, "GetWindowText", lambda _h: "Main")
    monkeypatch.setattr(native, "_pid_of", lambda _hwnd: 100)
    monkeypatch.setattr(native, "_clear_modifiers", lambda: ())
    monkeypatch.setattr(native, "_witness", lambda _hwnd: None)
    monkeypatch.setattr(native, "_drain", lambda _hwnd: None)
    monkeypatch.setattr(native, "_type_paced", gone.append)
    monkeypatch.setattr(native, "_FOCUS_SETTLE", 0)
    here = uia.Focus((1,), "Code", "edit", "", None)
    monkeypatch.setattr(native.uia, "focus_in", lambda **_kwargs: here)
    channel = native.NativeChannel()
    monkeypatch.setattr(channel, "_require_focus", lambda _target: 7)
    assert channel.type_text(Target(7, "Sign in"), "1234").opened.key == "9"


@pytest.mark.parametrize("swapped, asked, sent", [
    (0, "left", "left"), (1, "left", "right"), (1, "right", "left"),
    (1, "middle", "middle"),
])
def test_a_switched_primary_button_is_allowed_for(monkeypatch, swapped, asked,
                                                  sent):
    monkeypatch.setattr(native.win32api, "GetSystemMetrics",
                        lambda _which: swapped)
    assert native._button_flags(asked) == native._BUTTONS[sent]


# ---- sliders ------------------------------------------------------------------

class _Slider:
    """A slider with a range value pattern. Chromium's has a value pattern
    as well, which takes a number as text."""

    def __init__(self, level, takes=True, step=1):
        self.level = level
        self.takes = takes
        self.step = step

    def control_type(self):
        return uia._SLIDER

    def native_handle(self):
        return 0

    def name(self):
        return "Volume"

    def set_value(self, text):
        raise AssertionError("a slider is set by its level")

    def set_range_value(self, number):
        if self.takes:
            self.level = round(number / self.step) * self.step
        return True

    def range_value(self):
        return self.level


def test_a_slider_is_moved_through_its_range_value(monkeypatch):
    monkeypatch.setattr(uia, "_SETTLE_FOR", 0)
    what, landed = uia._operate(_Slider(40), "70")
    assert landed is True and "70" in what


def test_a_slider_that_stays_put_is_not_called_moved(monkeypatch):
    """A slider a web page draws itself can take the call and not move."""
    monkeypatch.setattr(uia, "_SETTLE_FOR", 0)
    what, landed = uia._operate(_Slider(50, takes=False), "70")
    assert landed is None and "still reads 50" in what
    assert "press the arrow keys" in what


def test_a_slider_that_stops_at_its_nearest_step_has_moved(monkeypatch):
    monkeypatch.setattr(uia, "_SETTLE_FOR", 0)
    what, landed = uia._operate(_Slider(40, step=5), "72")
    assert landed is True and "now reads 70" in what


def test_a_slider_shows_its_level_in_a_reading():
    """In `look`, in `read`, and read by its number."""
    slider = SimpleNamespace(is_password=lambda: False, value=lambda: None,
                             range_value=lambda: 40.0,
                             state_of=lambda *_: None,
                             control_type=lambda: uia._SLIDER,
                             name=lambda: "Volume", text=lambda _limit: None)
    assert uia._state_words(slider, uia._SLIDER) == "showing '40'"
    assert uia._line_for(slider, 100)[0] == "slider 'Volume', showing '40'"
    assert "Value: 40" in uia._describe_whole(slider)
