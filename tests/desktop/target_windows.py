"""Windows built to be driven, each run in a process of its own.

    python target_windows.py <mouse|drag|activate|typing>

A child process rather than a frame in the test process, because the channel's
waits block the thread they run on, and a window on that thread could not
answer them.

The protocol, over the pipes: the window prints `AT <name> <numbers>` for each
place the test needs, in the FRAME's client coordinates, which is the space the
channel works in, and then `READY`. It reports what it received through its own
TITLE, which another process can read with one Win32 call and no UI Automation,
so a test cannot fail because the reading was wrong rather than the input. The
typing window also answers `value` and `clear` on stdin.

Every window closes itself when stdin reaches its end. The test's end of the
pipe closes however the test process ends, killed included, so a run stopped
part way leaves no window on the user's desktop.
"""

import json
import os
import sys
import threading


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "Project"))

import display_scaling


# Before wx, as the app does it. Without it the window is virtualised and every
# coordinate is wrong by the display's scale factor.
display_scaling.declare()

import wx  # noqa: E402


TITLES = {
    "mouse": "Self Drive mouse check",
    "drag": "Self Drive drag check",
    "activate": "Self Drive activate check",
    "typing": "Self Drive typing check",
}

# In the drag panel's coordinates, and well apart: the gesture needs a real
# distance in it.
DRAG_SOURCE = (60, 60, 200, 120)
DRAG_TARGET = (460, 320, 220, 140)

# How late the slow checkbox applies its value: inside uia's settle budget and
# well outside anything a single reading could catch.
SLOW_BY = 1.2


def at(name, panel, *numbers):
    """Report a place in frame client coordinates. The panel's offset is added
    rather than assumed: a frame with a toolbar would not have it at 0,0."""
    origin = panel.GetPosition()
    x, y, *rest = numbers
    print("AT", name, origin.x + x, origin.y + y, *rest, flush=True)


def mouse(frame, panel):
    """A button that counts clicks, and a long list to scroll."""
    button = wx.Button(panel, label="Target", pos=(300, 120), size=(140, 48))
    text = wx.TextCtrl(panel, pos=(40, 260), size=(660, 200),
                       style=wx.TE_MULTILINE | wx.TE_READONLY)
    text.SetValue("\n".join(f"line {n}" for n in range(1, 300)))
    clicks = [0]

    def on_click(_event):
        clicks[0] += 1
        frame.SetTitle(f"{TITLES['mouse']}: clicked {clicks[0]}")

    button.Bind(wx.EVT_BUTTON, on_click)
    frame.SetTitle(f"{TITLES['mouse']}: clicked 0")

    def report():
        rect, scroller = button.GetRect(), text.GetRect()
        at("button", panel, rect.x + rect.width // 2, rect.y + rect.height // 2)
        at("scroller", panel, scroller.x + scroller.width // 2,
           scroller.y + scroller.height // 2)
    return report, None


def drag(frame, panel):
    """Counts drops, and the motion events between each press and release.

    PAINTED RATHER THAN BUILT FROM CONTROLS: a child control under the path
    swallows the motion events being counted, and a window of one flat colour
    reads as a BLANK capture, which sends the gesture down a path a real
    application never takes.
    """
    state = {"holding": False, "from_source": False, "moves": 0, "drops": 0}

    def inside(rect, point):
        x, y, w, h = rect
        return x <= point[0] < x + w and y <= point[1] < y + h

    def show():
        frame.SetTitle(f"{TITLES['drag']}: drops {state['drops']} "
                       f"moves {state['moves']}")

    def on_down(event):
        state.update(holding=True, moves=0,
                     from_source=inside(DRAG_SOURCE, event.GetPosition()))
        if not panel.HasCapture():
            panel.CaptureMouse()
        show()

    def on_motion(event):
        if state["holding"] and event.Dragging():
            state["moves"] += 1

    def on_up(event):
        if not state["holding"]:
            return
        state["holding"] = False
        if panel.HasCapture():
            panel.ReleaseMouse()
        # A drop is all three at once: started on the source, travelled with
        # the button down, released over the target.
        if (state["from_source"] and state["moves"] > 1
                and inside(DRAG_TARGET, event.GetPosition())):
            state["drops"] += 1
        show()

    def on_paint(_event):
        dc = wx.PaintDC(panel)
        dc.SetPen(wx.Pen(wx.Colour(30, 30, 30)))
        dc.SetBrush(wx.Brush(wx.Colour(70, 110, 170)))
        dc.DrawRectangle(*DRAG_SOURCE)
        dc.SetBrush(wx.Brush(wx.Colour(190, 130, 60)))
        dc.DrawRectangle(*DRAG_TARGET)
        dc.DrawText("drag me", DRAG_SOURCE[0] + 12, DRAG_SOURCE[1] + 12)
        dc.DrawText("drop here", DRAG_TARGET[0] + 12, DRAG_TARGET[1] + 12)
        for row in range(20):
            dc.DrawText(f"row {row}", 300, 20 + row * 22)

    panel.Bind(wx.EVT_PAINT, on_paint)
    panel.Bind(wx.EVT_LEFT_DOWN, on_down)
    panel.Bind(wx.EVT_MOTION, on_motion)
    panel.Bind(wx.EVT_LEFT_UP, on_up)
    # Losing the capture is not a release, but without this the panel keeps
    # believing the button is down.
    panel.Bind(wx.EVT_MOUSE_CAPTURE_LOST,
               lambda _e: state.update(holding=False))
    show()

    def report():
        for name, (x, y, w, h) in (("source", DRAG_SOURCE),
                                   ("target", DRAG_TARGET)):
            at(name, panel, x + w // 2, y + h // 2)
    return report, None


def activate(frame, panel):
    """Three checkboxes that differ only in how they answer, a list, and a
    slider that puts each level it is told of in the title.

    Instant behaves normally. Slow reverts the moment it is toggled and applies
    the value SLOW_BY seconds later, like a control talking to hardware. Dropped
    reverts and never applies. To a single reading, Slow and Dropped look the
    same.
    """
    sizer = wx.BoxSizer(wx.VERTICAL)
    instant = wx.CheckBox(panel, label="Instant")
    slow = wx.CheckBox(panel, label="Slow")
    dropped = wx.CheckBox(panel, label="Dropped")
    choices = wx.ListBox(panel, choices=["First choice", "Second choice"])
    choices.SetSelection(0)
    level = wx.Slider(panel, value=40, name="Level")
    level.Bind(wx.EVT_SLIDER, lambda event: frame.SetTitle(
        f"{TITLES['activate']}: level {event.GetInt()}"))
    for control in (instant, slow, dropped, choices, level):
        sizer.Add(control, 0, wx.ALL, 8)
    panel.SetSizer(sizer)

    def on_slow(event):
        wanted = event.IsChecked()
        slow.SetValue(not wanted)
        wx.CallLater(int(SLOW_BY * 1000), slow.SetValue, wanted)

    slow.Bind(wx.EVT_CHECKBOX, on_slow)
    dropped.Bind(wx.EVT_CHECKBOX,
                 lambda event: dropped.SetValue(not event.IsChecked()))
    frame.SetTitle(TITLES["activate"])
    return (lambda: None), None


def typing(frame, panel):
    """A text box whose contents the test reads back over stdin."""
    box = wx.TextCtrl(panel, style=wx.TE_MULTILINE)
    sizer = wx.BoxSizer(wx.VERTICAL)
    sizer.Add(box, 1, wx.EXPAND | wx.ALL, 10)
    panel.SetSizer(sizer)
    frame.SetTitle(TITLES["typing"])

    def answer(command):
        if command == "clear":
            box.SetValue("")
            print("OK", flush=True)
        elif command == "value":
            print(json.dumps(box.GetValue()), flush=True)

    return box.SetFocus, answer


# Each builds its window and returns (report, answer): `report()` runs once the
# window is shown, and `answer(command)` takes each line from stdin, or is None
# for a window that takes no commands.
BUILDERS = {"mouse": mouse, "drag": drag, "activate": activate,
            "typing": typing}


def main(kind):
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    app = wx.App()
    frame = wx.Frame(None, title=TITLES[kind], size=(760, 560))
    panel = wx.Panel(frame)
    report, answer = BUILDERS[kind](frame, panel)
    frame.Show()

    def ready():
        report()
        print("READY", flush=True)

    def listen():
        for line in sys.stdin:
            if answer is not None:
                wx.CallAfter(answer, line.strip())
        wx.CallAfter(frame.Close)

    wx.CallAfter(ready)
    threading.Thread(target=listen, daemon=True).start()
    app.MainLoop()


if __name__ == "__main__":
    main(sys.argv[1])
