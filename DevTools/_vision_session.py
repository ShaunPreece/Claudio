"""Finding a window and running one Claude turn, for the vision check
(`selfdrive_drive_check.py`).

Importing this module puts `Project` on the path and makes the process
per-monitor DPI aware, so it has to be imported before anything from the app.
Without the DPI call, window rectangles and captures come back in scaled
pixels and a coordinate read off a picture misses on any display above 100%.
"""

import base64
import os
import queue
import sys
import time


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Project"))

import display_scaling


display_scaling.declare()

import win32gui  # noqa: E402
from claude_agent_sdk import create_sdk_mcp_server  # noqa: E402

import engine_events as ev  # noqa: E402
from _engine_session import approve  # noqa: E402
from engine import Engine  # noqa: E402


def find(fragment):
    """The first visible top-level window whose title contains `fragment`."""
    found = []

    def visit(hwnd, _):
        title = win32gui.GetWindowText(hwnd)
        if win32gui.IsWindowVisible(hwnd) and fragment.lower() in title.lower():
            found.append((hwnd, title))

    win32gui.EnumWindows(visit, None)
    return found[0] if found else (None, None)


def image_result(shot, title):
    """A tool result carrying the picture and its grid legend."""
    return {"content": [
        {"type": "image",
         "data": base64.b64encode(shot.png).decode("ascii"),
         "mimeType": "image/png"},
        {"type": "text", "text": shot.legend(title)},
    ]}


def run(server_name, tools, prompt, timeout):
    """Send `prompt` to a session restricted to `tools` and print the replies.

    Ends when Claude goes idle after using at least one tool. Returns a process
    exit code.
    """
    server = create_sdk_mcp_server(name=server_name, tools=tools)
    events = queue.Queue()
    engine = Engine(
        on_event=events.put,
        permission_handler=approve,
        mcp_servers={server_name: server},
        allowed_tools=[f"mcp__{server_name}__{t.name}" for t in tools],
    )
    engine.start()
    called = None
    try:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                event = events.get(timeout=1)
            except queue.Empty:
                continue
            if isinstance(event, ev.Ready):
                engine.send(prompt)
            elif isinstance(event, ev.Error):
                print(f"ERROR: {event.message}")
                return 1
            elif isinstance(event, ev.ToolUse):
                called = time.monotonic()
            elif isinstance(event, ev.AssistantText):
                # Timed because the gap after a picture is the longest silence
                # in a run, and it is what the spoken "please wait" has to be
                # honest about.
                if called is not None:
                    print(f"  [{time.monotonic() - called:.1f}s from the last "
                          f"tool call to this reply]")
                print("\n" + event.text)
            elif (isinstance(event, ev.Busy) and not event.busy
                  and called is not None):
                break
    finally:
        engine.shutdown()
    return 0
