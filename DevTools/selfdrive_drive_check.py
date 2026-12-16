"""A small drive: look at a window, name a control, click it, check it worked.

The narrowest test of what vision and the mouse are FOR. Claude gets three
tools against a real window, and has to find something by eye, name it, click
it by coordinate and confirm the result by looking again.

Deliberately NOT the whole Self Drive loop. Speech, the hotkey gate and the
approval bracket are exercised by `selfdrive_run_check.py` and by driving the
app itself; running them here would mean a person at the keyboard for what is
otherwise an unattended check.

WHAT IT PROVES that the other checks do not: that a coordinate read off a
PICTURE lands on the control it was read from. Every other check clicks a
coordinate somebody already knew.

    .venv\\Scripts\\python.exe DevTools\\selfdrive_drive_check.py "paint" "select the eraser tool"
"""

import sys
import time
from typing import Annotated

from claude_agent_sdk import tool

import _vision_session as session  # first: puts Project on the path
from selfdrive.channel import ChannelError, Target
from win.selfdrive import capture, native


PROMPT = """You are driving a window on behalf of a user who cannot see it.

Task: {task}

Use see to look at the window, then click what you need by its coordinates,
then use see again to check what happened. Say what you find at each stage.

Two rules, and the second one is the point of the exercise:
- click takes a control argument. Name what you are clicking as it appears on
  screen. If you cannot name it, do not click it: say what you can see and
  stop. That is a real answer and a better one than a guess.
- Report honestly whether the task worked. If you cannot tell, say so.
"""


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    hwnd, title = session.find(sys.argv[1])
    if hwnd is None:
        print(f"Nothing open matches {sys.argv[1]!r}.")
        return 1
    task = sys.argv[2]
    print(f"Target: {title}\nTask:   {task}\n")

    channel = native.NativeChannel()
    target = Target(hwnd, title)
    channel.focus(target)
    time.sleep(0.5)

    @tool("see", "Look at the window as a picture.", {})
    async def see(_args):
        shot = capture.grab(hwnd)
        print(f"  [see: {shot.width}x{shot.height} via {shot.source}]")
        return session.image_result(shot, title)

    @tool(
        "click",
        "Click a point on the window.",
        {
            "x": Annotated[int, "X, in the coordinates see gave you."],
            "y": Annotated[int, "Y, in the coordinates see gave you."],
            "control": Annotated[str, "What you are clicking, named as it "
                                      "appears on screen."],
        },
    )
    async def click(args):
        control = (args.get("control") or "").strip()
        if not control:
            return {"content": [{"type": "text", "text":
                    "Refused: that click has no control name."}],
                    "is_error": True}
        print(f"  [click: {args['x']},{args['y']} = {control!r}]")
        try:
            result = channel.click(target, int(args["x"]), int(args["y"]))
        except ChannelError as exc:
            return {"content": [{"type": "text", "text": str(exc)}],
                    "is_error": True}
        print(f"    -> landed={result.landed} {result.detail}")
        return {"content": [{"type": "text", "text":
                f"Sent. {result.detail}. That is not proof it hit what you "
                f"aimed at, and a click is never repeated: look and say what "
                f"you find."}]}

    code = session.run("drive", [see, click], PROMPT.format(task=task), timeout=300)
    if code:
        return code
    # Read the window back through the tree afterwards. Claude's own account of
    # whether it worked is the thing under test, so it cannot also be the
    # verdict: this is the independent half.
    print("\nThe window afterwards, read through the tree:")
    try:
        from win.selfdrive import uia
        for item in uia.read_window(hwnd):
            print("  " + item.describe())
    except Exception as exc:
        print(f"  could not be read: {exc}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
