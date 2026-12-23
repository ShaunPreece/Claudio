"""Where the tree says each control is, and what that is used for.

  - A POSITION IS IN THE WINDOW'S OWN COORDINATES, the space click and see use,
    and clipped to it: a control scrolled out of view has none.
  - AN UNNAMED CONTROL IS NUMBERED IF IT HAS A SIZE, so the picture can say
    what it is. One with no size, the self-drawing app's 0,0,0,0, is not.
  - `see` OUTLINES EACH PLACED CONTROL WITH ITS NUMBER and refreshes the
    numbering to match, so a number read off the picture is one activate
    accepts.
  - CLICK BY NUMBER READS THE POSITION WHEN IT CLICKS, not when the step was
    proposed, and refuses a control with no position.
"""

import pytest

from helpers import (
    FakeAutomation,
    ToolRun,
    UiaElement,
    UiaTree,
    call_tool,
    control_list,
)
from selfdrive.channel import ActionResult, ChannelError, Target
from win.selfdrive import capture, desktop, native, uia


BUTTON, EDIT = 50000, 50004

# A client area 800 by 600 whose top left is at 100, 50 on screen.
FRAME = ((100, 50), (800, 600))


def test_a_box_is_moved_into_the_window_and_clipped_to_it():
    assert uia.client_box((110, 60, 150, 90), FRAME) == (10, 10, 50, 40)
    assert uia.client_box((50, 40, 150, 90), FRAME) == (0, 0, 50, 40)
    assert uia.client_box((850, 600, 950, 700), FRAME) == (750, 550, 800, 600)


def test_no_box_for_nothing_out_of_view_or_no_size():
    assert uia.client_box(None, FRAME) is None
    assert uia.client_box((0, 0, 0, 0), FRAME) is None
    # Scrolled below the window.
    assert uia.client_box((110, 700, 150, 740), FRAME) is None


# ---- which controls are numbered -------------------------------------------

def numbered(monkeypatch, *elements):
    monkeypatch.setattr(uia, "automation",
                        lambda: FakeAutomation({1: UiaTree(elements)}))
    walk = uia._actionable(1)
    return [(control, name) for _element, control, name, _identity in walk]


def test_an_unnamed_button_with_a_size_is_numbered(monkeypatch):
    assert numbered(
        monkeypatch,
        UiaElement(BUTTON, "Save", (0, 0, 10, 10)),
        UiaElement(BUTTON, "", (20, 0, 40, 20)),
        # The self-drawing app: unnamed, and nowhere.
        UiaElement(BUTTON, "", (0, 0, 0, 0)),
        UiaElement(BUTTON, "", None),
        UiaElement(EDIT, "", None),
    ) == [(BUTTON, "Save"), (BUTTON, ""), (EDIT, "")]


def test_an_unnamed_control_says_so():
    assert uia.Found(3, "", BUTTON, True).describe() == "3: button, no name"


# ---- see -------------------------------------------------------------------

@pytest.fixture
def channel(monkeypatch):
    made = desktop.RehearsalChannel()
    monkeypatch.setattr(made, "_hwnd", lambda _target: 7)
    return made


def test_see_outlines_placed_controls_and_renumbers(channel, monkeypatch):
    grabbed = {}
    monkeypatch.setattr(desktop, "in_front", lambda _hwnd: True)
    monkeypatch.setattr(uia, "boxes", lambda _hwnd, hit_test: control_list(
        uia.Found(1, "Save", BUTTON, True, box=(10, 10, 50, 40)),
        uia.Found(2, "", BUTTON, True),
        uia.Found(3, "", EDIT, True, box=(0, 100, 300, 130)),
        # Covered by a dialog: numbered, but not outlined.
        uia.Found(4, "Delete", BUTTON, True, covered=True),
    ))
    monkeypatch.setattr(desktop.capture, "grab",
                        lambda hwnd, **asked: grabbed.update(asked))
    channel._numbered[7] = {1: (BUTTON, "Old")}
    channel.see(Target(7, "App"))
    assert grabbed["marks"] == [(1, (10, 10, 50, 40)), (3, (0, 100, 300, 130))]
    assert grabbed["hidden"] == 1
    # The last look numbered 1 as something else, so the picture says so.
    assert grabbed["renumbered"] is True
    assert channel._numbered[7] == {1: (BUTTON, "Save"), 2: (BUTTON, ""),
                                    3: (EDIT, ""), 4: (BUTTON, "Delete")}


def test_a_shorter_reading_of_the_same_window_is_not_a_renumbering():
    found = control_list(uia.Found(1, "Save", BUTTON, True))
    assert not found.renumbers(None)
    assert not found.renumbers({1: (BUTTON, "Save"), 2: (BUTTON, "Delete")})
    assert found.renumbers({1: (BUTTON, "Delete")})


def test_the_legend_says_when_some_controls_were_not_looked_at():
    def legend(cut):
        return capture.Shot(b"", 100, 100, 1.0, capture._grid_for(100, 100),
                            capture.SCREEN, marked=3, cut=cut).legend("Hydra")
    assert "more controls than one picture outlines" in legend(True)
    assert "more controls" not in legend(False)


def test_hidden_controls_are_counted_in_the_legend():
    shot = capture.Shot(b"", 100, 100, 1.0, capture._grid_for(100, 100),
                        capture.SCREEN, marked=3, hidden=2)
    assert "2 more are covered" in shot.legend("Hydra")


def test_a_picture_to_describe_is_not_outlined(channel, monkeypatch):
    grabbed = {}
    monkeypatch.setattr(uia, "boxes", lambda _hwnd, **_kw: pytest.fail("walked"))
    monkeypatch.setattr(desktop.capture, "grab",
                        lambda hwnd, **asked: grabbed.update(asked))
    channel.see(Target(7, "App"), grid=False)
    assert not grabbed["marks"]


def test_an_unreadable_tree_still_gives_a_picture(channel, monkeypatch):
    def broken(_hwnd, **_kw):
        raise uia.UiaError("no tree")
    grabbed = {}
    monkeypatch.setattr(uia, "boxes", broken)
    monkeypatch.setattr(desktop.capture, "grab",
                        lambda hwnd, **asked: grabbed.update(asked))
    channel._numbered[7] = {1: (BUTTON, "Save")}
    channel.see(Target(7, "App"))
    assert not grabbed["marks"]
    assert channel._numbered[7] == {1: (BUTTON, "Save")}


# ---- click by number -------------------------------------------------------

def test_the_point_is_the_middle_of_the_control(channel, monkeypatch):
    asked = []
    monkeypatch.setattr(uia, "box_of", lambda hwnd, index, expect: (
        asked.append((hwnd, index, expect)) or (10, 20, 50, 40)))
    channel._numbered[7] = {4: (BUTTON, "Save")}
    assert channel.point_of(Target(7, "App"), 4) == (30, 30)
    assert asked == [(7, 4, (BUTTON, "Save"))]


def test_a_control_with_no_position_is_refused(channel, monkeypatch):
    monkeypatch.setattr(uia, "box_of", lambda *_a: None)
    channel._numbered[7] = {4: (BUTTON, "Save")}
    with pytest.raises(ChannelError, match="no position on screen"):
        channel.point_of(Target(7, "App"), 4)


def test_a_number_no_look_gave_is_refused(channel):
    with pytest.raises(ChannelError, match="had no number 4"):
        channel.point_of(Target(7, "App"), 4)


class ClickChannel:
    def __init__(self):
        self.clicked = []
        self.places = []

    def numbered(self, _target, _index):
        return None

    def point_of(self, _target, index):
        self.places.append(index)
        return 30, 30

    def click(self, _target, x, y, button, count):
        self.clicked.append((x, y, button, count))
        return ActionResult(None, "no evidence", "clicked")


class ClickRun(ToolRun):
    def __init__(self):
        super().__init__(ClickChannel(), Target(7, "App"))
        self.proposed = []

    def act(self, description, perform, _always=False, _needs=None):
        # Nothing is read until the step is approved and performed.
        self.proposed.append((description, list(self.channel.places)))
        return super().act(description, perform, _always)


def click(run, **args):
    return call_tool(
        run, "click", {"control": "Save", "description": "click Save", **args})


def test_click_by_number_reads_the_position_once_approved():
    run = ClickRun()
    click(run, number=4)
    assert run.proposed == [("click Save", [])]
    assert run.channel.places == [4]
    assert run.channel.clicked == [(30, 30, "left", 1)]


def test_click_by_point_still_works():
    run = ClickRun()
    click(run, x=5, y=6)
    assert run.channel.clicked == [(5, 6, "left", 1)]


@pytest.mark.parametrize("args", [{}, {"number": 4, "x": 5, "y": 6}, {"x": 5}])
def test_click_needs_a_number_or_a_point(args):
    run = ClickRun()
    out = click(run, **args)
    assert out.get("is_error") is True
    assert run.channel.clicked == []


def test_a_document_is_numbered(monkeypatch):
    # Where typing goes: Notepad's editor, or a web page.
    assert numbered(
        monkeypatch,
        UiaElement(uia.CONTROL_DOCUMENT, "Text editor", (0, 0, 500, 400)),
    ) == [(uia.CONTROL_DOCUMENT, "Text editor")]


@pytest.mark.parametrize("title, said", [
    ("Calculator", "Calculator is covering that point"),
    ("", "The taskbar is covering that point"),
])
def test_the_window_covering_a_click_is_named(monkeypatch, title, said):
    # A control scrolled to the bottom of a maximised window sits under the
    # taskbar, which has no title: reporting that empty title gives "would have
    # landed on .", which reads as a fault in the tool rather than in the aim.
    monkeypatch.setattr(native.win32gui, "GetClientRect",
                        lambda _hwnd: (0, 0, 800, 600))
    monkeypatch.setattr(native.win32gui, "ClientToScreen",
                        lambda _hwnd, point: point)
    monkeypatch.setattr(native.win32gui, "WindowFromPoint", lambda _point: 9)
    monkeypatch.setattr(native.win32gui, "GetWindowText", lambda _hwnd: title)
    monkeypatch.setattr(native.win32gui, "GetClassName",
                        lambda _hwnd: "Shell_TrayWnd")
    monkeypatch.setattr(native._user32, "GetAncestor", lambda _hwnd, _flag: 9)
    monkeypatch.setattr(native, "_is_popup_of", lambda _root, _hwnd: False)
    with pytest.raises(ChannelError) as refusal:
        native.NativeChannel()._point_on(7, 10, 10)
    assert said in str(refusal.value)
