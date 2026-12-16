import os
import time

from chat import saving
from chat.detail import TOOL_LINES
from chat.model import Transcript


def test_every_message_is_saved_in_full_whatever_is_shown():
    t = Transcript()
    t.add("You", "Run the tests")
    t.add("Claude (tool)", "Running: pytest")
    t.add("Tool result", "collected 3\n3 passed")
    t.add("Claude", "All **three** pass. See [the log](https://a.b/log).")
    t.detail = TOOL_LINES
    assert saving.conversation_text(t.messages) == (
        "You\nRun the tests\n\n"
        "Claude, tool request\nRunning: pytest\n\n"
        "Tool result\ncollected 3\n3 passed\n\n"
        "Claude\nAll **three** pass. See [the log](https://a.b/log).\n")


def test_the_name_is_the_project_and_a_spoken_date():
    when = time.mktime((2026, 11, 10, 12, 0, 0, 0, 0, -1))
    folder = os.path.join(os.path.abspath(os.sep), "Projects", "Claudio")
    assert saving.suggested_name(folder + os.sep * 2, when) == (
        "Claudio conversation, 10th November 2026.txt")
    assert saving.suggested_name(None, when).startswith("Claudio conversation")
