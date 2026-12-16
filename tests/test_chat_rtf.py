"""The RTF the native transcript is drawn with on Windows, and the one thing
the whole model rests on: that the conversation control loaded through
`chat_control` has its text at exactly the positions the model counted.

Built hidden: nothing is shown and focus does not move.
"""

import pytest

from chat import rtf
from chat.markdown import (
    BLOCK_END,
    BOLD,
    CODE,
    ITALIC,
    PLAIN,
    block_label,
    speaker_line,
)
from chat.model import Transcript
from ui import chat_control


wx = pytest.importorskip("wx")

pytestmark = pytest.mark.usefixtures("no_focus")


def test_escape_covers_rtf_syntax_and_everything_past_ascii():
    assert rtf.escape("a\\b{c}\n\td") == r"a\\b\{c\}\par \tab d"
    assert rtf.escape("\u2022 \U0001F600") == r"\u8226? \u-10179?\u-8704?"


def test_each_style_is_its_own_group():
    doc = rtf.document([("a", PLAIN), ("b", BOLD), ("c", ITALIC), ("d", CODE)],
                       "Segoe UI", 10.5)
    assert doc.startswith(r"{\rtf1\ansi\deff0{\fonttbl{\f0 Segoe UI;}{\f1 Consolas;}}\f0\fs21 ")
    assert doc.endswith(r"a{\b b}{\i c}{\f1 d}}")
    doc.encode("ascii")


def test_colours_go_in_a_table_and_speaker_lines_take_their_tone():
    colours = {tone: (n, n, n) for n, tone in enumerate(rtf.TONES)}
    doc = rtf.document([("Claude", speaker_line("claude")), ("x", PLAIN)],
                       "Segoe UI", 10, colours)
    assert (r"{\colortbl;\red0\green0\blue0;\red1\green1\blue1;"
            r"\red2\green2\blue2;\red3\green3\blue3;\red4\green4\blue4;}"
            r"\f0\cf1\fs20 ") in doc
    assert doc.endswith(r"{\b\cf2 Claude}x}")
    plain = rtf.document([("Claude", speaker_line("claude"))], "Segoe UI", 10)
    assert "colortbl" not in plain and plain.endswith(r"{\b Claude}}")


@pytest.fixture
def edit(app):
    frame = wx.Frame(None)
    ctrl = wx.TextCtrl(frame, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2)
    yield ctrl
    frame.Destroy()


def loaded(ctrl, runs, at_end=False):
    font = ctrl.GetFont()
    load = chat_control.append if at_end else chat_control.replace
    load(ctrl, runs, font.GetFaceName(), font.GetPointSize(), None, [])


REPLY = ("Hi \U0001F600, see [the docs](https://a.b) and `x = {1}`.\n\n"
         "| Name | Size |\n|---|---|\n| a\\b | 3 |\n\n"
         "```\nfor i in range(3):\n\tprint('\u00e9')\n```\n- done")


def test_the_control_holds_every_item_where_the_model_put_it(edit):
    chat = Transcript()
    chat.add("System", "Welcome.")
    chat.add("You", "Tab\there, {braces} and \\ backslash")
    chat.add("Claude", REPLY)
    loaded(edit, chat.layout())
    assert edit.GetLastPosition() == chat.length
    assert len(chat.links) == 1 and len(chat.code) == 2
    for anchor in chat.links + chat.code:
        shown = chat_control.text_at(edit, anchor.start, anchor.end)
        shown = shown.replace("\r", "\n")
        text = anchor.item.text
        if getattr(anchor.item, "block", False):
            text = f"{block_label(text.count(chr(10)) + 1)}\n{text}\n{BLOCK_END}"
        assert shown == text
    for placed in chat.placed:
        name = chat.messages[placed.index].display
        assert chat_control.text_at(
            edit, placed.start, placed.start + len(name)) == name
    [item] = chat.items
    assert chat_control.text_at(edit, item.start, item.end) == item.item.text


def test_appending_at_the_end_matches_the_model(edit):
    chat = Transcript()
    loaded(edit, chat.layout())
    for speaker, text in [("System", "Welcome."), ("Claude", REPLY), ("You", "Thanks")]:
        runs = chat.add(speaker, text)
        loaded(edit, runs, at_end=True)
        assert edit.GetLastPosition() == chat.length
    [link] = chat.links
    assert chat_control.text_at(edit, link.start, link.end) == "the docs"
