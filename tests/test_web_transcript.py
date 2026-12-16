"""The Mac's web view conversation: what reaches the page, and what the page
is allowed to do. Built hidden, so nothing is shown and nothing is said."""

import sys
import time

import pytest


if sys.platform != "darwin":
    pytest.skip("the Mac's conversation", allow_module_level=True)

wx = pytest.importorskip("wx")

from ui import transcript_base  # noqa: E402
from ui.web_transcript import WebTranscript  # noqa: E402


pytestmark = pytest.mark.usefixtures("no_focus")


def settle(app, until=lambda: True, seconds=10):
    """Run the loop until `until()` holds, and a little after, so scripts
    sent to the page have run."""
    end = time.monotonic() + seconds
    while not until() and time.monotonic() < end:
        app.Yield(True)
        time.sleep(0.01)
    for _ in range(10):
        app.Yield(True)
        time.sleep(0.01)
    assert until()


def page(view, script):
    ok, result = view.view.RunScript(script)
    assert ok
    return result


@pytest.fixture
def made(app):
    """(transcript, what on_send got, what on_copy_code got)."""
    frame = wx.Frame(None)
    sent, copied = [], []
    view = WebTranscript(frame, on_send=sent.append, on_stop=lambda: None,
                         on_copy_code=lambda text, block: copied.append((text, block)))
    yield view, sent, copied
    frame.Destroy()


def headings(view):
    return page(view, "[...document.querySelectorAll('h2, h3, h4')]"
                      ".map(h => h.tagName + ' ' + h.textContent).join('|')")


def test_messages_sent_before_the_page_is_ready_arrive_in_order(app, made):
    view, *_ = made
    view.append("You", "Hello <b>there</b>")
    view.append("Claude", "Hi.")
    settle(app, lambda: view._ready)
    assert headings(view) == "H3 You|H2 Claude"
    assert page(view, "document.querySelector('.plain').textContent") \
        == "Hello <b>there</b>"


def test_a_message_after_the_page_is_ready_is_added_to_it(app, made):
    view, *_ = made
    settle(app, lambda: view._ready)
    view.append("Claude (tool)", "Read main.py")
    settle(app)
    assert headings(view) == "H4 Claude, tool request"


def test_the_detail_level_hides_by_class_and_newest_shown_follows(app, made):
    view, *_ = made
    view.append("Claude (tool)", "Read main.py")
    view.set_detail("responses")
    settle(app, lambda: view._ready)
    assert "responses" in page(view, "document.body.className")
    assert page(view, "getComputedStyle(document.querySelector('.k-tool'))"
                      ".display") == "none"
    assert not view.newest_shown()


def test_the_theme_is_a_body_class(app, made):
    view, *_ = made
    view.set_theme("dark")
    settle(app, lambda: view._ready)
    assert page(view, "document.body.className").startswith("dark ")


def test_clear_empties_the_page(app, made):
    view, *_ = made
    view.append("You", "Hello")
    view.clear()
    settle(app, lambda: view._ready)
    assert page(view, "document.getElementById('chat').children.length") == "0"
    assert view.messages() == []


def test_a_resumed_conversation_is_one_page_and_then_runs_after_it(app, made):
    view, *_ = made
    settle(app, lambda: view._ready)
    done = []
    view.append_many([("You", "One"), ("Claude", "Two")],
                     then=lambda: done.append(view._ready))
    settle(app, lambda: done)
    assert done == [True]
    assert headings(view) == "H3 You|H2 Claude"


def test_a_link_opens_in_the_browser_and_the_page_stays(app, made, monkeypatch):
    view, *_ = made
    opened = []
    monkeypatch.setattr(transcript_base, "open_in_browser",
                        lambda url: opened.append(url) or True)
    view.append("Claude", "See [the docs](https://example.com/docs).")
    settle(app, lambda: view._ready)
    page(view, "document.querySelector('a').click()")
    settle(app, lambda: opened)
    assert opened == ["https://example.com/docs"]
    assert view.view.GetCurrentURL() == "about:blank"
    assert headings(view) == "H2 Claude"


def test_send_takes_the_draft(made):
    view, sent, _ = made
    view.set_draft("Hello")
    view._send_draft()
    assert sent == ["Hello"]


def test_a_copy_button_copies_its_own_block(app, made):
    view, _, copied = made
    view.append("Claude", "First:\n\n```\nls\n```\n\nThen:\n\n```\ncd x\nmake\n```")
    settle(app, lambda: view._ready)
    page(view, "document.querySelectorAll('button.copy')[1].click()")
    settle(app, lambda: copied)
    assert copied == [("cd x\nmake", True)]


def test_the_selection_says_which_message_is_being_read(app, made):
    view, *_ = made
    view.append("You", "One")
    view.append("Claude", "Two")
    settle(app, lambda: view._ready)
    page(view, "getSelection().collapse(document.querySelector('#m1 p').firstChild, 1)")
    settle(app, lambda: view._here == 1)


def test_the_lists_follow_the_message_being_read_while_the_page_has_the_keyboard(app, made):
    view, *_ = made
    view.append("Claude", "See [one](https://example.com/1).")
    view.append("Claude", "And [two](https://example.com/2).")
    settle(app, lambda: view._ready)
    page(view, "getSelection().collapse(document.querySelector('#m0 a').firstChild, 1)")
    settle(app, lambda: view._here == 0)
    assert view._message_being_read() is None
    page(view, "post('inside 1')")
    settle(app, lambda: view._inside)
    assert view._message_being_read() == 0


def test_a_resumed_conversation_focuses_nothing_in_the_page(app, made):
    view, *_ = made
    settle(app, lambda: view._ready)
    done = []
    view.append_many([("You", "One"), ("Claude", "Two")], then=lambda: done.append(1))
    settle(app, lambda: done)
    assert page(view, "document.activeElement.tagName") == "BODY"


def find(app, view, needle, forward=True):
    view._needle = needle
    view._call("find", needle, forward)
    settle(app)
    return page(view, "(() => { const m = document.querySelector('mark');"
                      " return m ? messageOf(m) + ' ' + m.textContent : ''; })()")


def test_find_moves_on_from_the_last_match_and_wraps(app, made):
    view, *_ = made
    view.append("You", "a squirrel")
    view.append("Claude", "Another **Squir**rel, and a squirrel.")
    settle(app, lambda: view._ready)
    assert find(app, view, "squirrel") == "0 squirrel"
    assert find(app, view, "squirrel") == "1 Squirrel"
    assert find(app, view, "squirrel") == "1 squirrel"
    assert find(app, view, "squirrel") == "0 squirrel"
    assert find(app, view, "squirrel", forward=False) == "1 squirrel"
    assert page(view, "document.querySelectorAll('mark').length") == "1"


def test_find_skips_hidden_messages_and_reports_none(app, made):
    view, *_ = made
    view.append("Claude (tool)", "Read squirrel.py")
    view.set_detail("responses")
    settle(app, lambda: view._ready)
    said = []
    view._not_found = lambda: said.append(True)
    assert find(app, view, "squirrel") == ""
    settle(app, lambda: said)


def test_a_match_never_runs_across_two_lines(app, made):
    view, *_ = made
    view.append("Claude", "one\ntwo")
    settle(app, lambda: view._ready)
    assert find(app, view, "onetwo") == ""


def test_the_mark_goes_when_the_selection_leaves_it(app, made):
    view, *_ = made
    view.append("Claude", "A squirrel here.\n\nAnd more.")
    settle(app, lambda: view._ready)
    find(app, view, "squirrel")
    page(view, "getSelection().collapse(document.querySelectorAll('#m0 p')[1]"
               ".firstChild, 0)")
    settle(app)
    assert page(view, "document.querySelectorAll('mark').length") == "0"
    assert page(view, "document.querySelector('#m0 p').childNodes.length") == "1"


def test_letters_from_send_go_to_the_first_or_latest_message(made, monkeypatch):
    view, *_ = made
    view.append("You", "One")
    view.append("Claude", "Two")
    view.append("Claude", "Three")
    went = []
    monkeypatch.setattr(view, "_focus", lambda ctrl, message=None: went.append(message))
    view._enter("2", latest=False)
    view._enter("2", latest=True)
    view._enter("3", latest=True)
    assert went == [1, 2, 0]


def test_a_sent_message_leaves_a_fresh_box_in_the_old_ones_place(app, made):
    # VoiceOver reads back the text deleted from the box it is on, however it
    # is emptied (`mac/chat_control.empty_sent`).
    view, sent = made[0], made[1]
    old = view.msg
    sizer = old.GetContainingSizer()
    place = [item.GetWindow() for item in sizer.GetChildren()].index(old)
    old.SetValue("Hello there")
    view._send_draft()
    settle(app, lambda: not bool(old))
    assert sent == ["Hello there"]
    assert view.msg is not old and view.msg.GetValue() == ""
    assert [item.GetWindow() for item in sizer.GetChildren()][place] is view.msg
    view.msg.SetValue("Again")
    view._send_draft()
    assert sent == ["Hello there", "Again"]


def test_speak_my_sent_messages_empties_the_same_box(app, made, monkeypatch):
    import settings

    monkeypatch.setattr(settings, "SPEAK_SENT",
                        settings.flag("speak_sent", True))
    view, sent = made[0], made[1]
    old = view.msg
    old.SetValue("Hello there")
    view._send_draft()
    assert sent == ["Hello there"]
    assert view.msg is old and old.GetValue() == ""


class TabKey:
    def GetKeyCode(self):
        return wx.WXK_TAB

    def ControlDown(self):
        return False

    AltDown = ShiftDown = ControlDown

    def Skip(self):
        self.skipped = True


def test_tab_from_focus_stranded_on_the_panel_goes_to_the_message_box(
        made, monkeypatch):
    # macOS can leave focus on the window when the web view gives it up,
    # where Tab goes nowhere.
    view, *_ = made
    went = []
    monkeypatch.setattr(view.msg, "SetFocus", lambda: went.append("message"))
    monkeypatch.setattr(wx.Window, "FindFocus", staticmethod(lambda: view.widget))
    view._on_char_hook(TabKey())
    assert went == ["message"]


def test_tab_from_a_control_is_left_to_the_tab_order(made, monkeypatch):
    view, *_ = made
    went = []
    monkeypatch.setattr(view.msg, "SetFocus", lambda: went.append("message"))
    monkeypatch.setattr(wx.Window, "FindFocus", staticmethod(lambda: view.send))
    key = TabKey()
    view._on_char_hook(key)
    assert went == [] and key.skipped
