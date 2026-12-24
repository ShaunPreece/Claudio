"""The native transcript window: what lands in the rich edit, where the caret
goes, and what is raised for a screen reader.

Built hidden, so nothing is shown, focus does not move, and the window is
never active, which keeps every notification away from the user's reader.
"""

import pytest


wx = pytest.importorskip("wx")

from chat.speech import CHUNK_LIMIT  # noqa: E402
from ui import native_transcript  # noqa: E402
from ui.find_dialog import FindDialog  # noqa: E402
from ui.native_transcript import NativeTranscript  # noqa: E402
from ui.transcript_base import STOP_BUSY, STOP_IDLE  # noqa: E402


pytestmark = pytest.mark.usefixtures("no_focus")

REPLY = ("Run `claude --version`, then read [the notes](https://a.b/notes).\n\n"
         "```\ncd x\nclaude update\n```")


@pytest.fixture
def made(app, monkeypatch):
    """(transcript, what on_send got, what on_code_list got, what was said)."""
    monkeypatch.setattr(native_transcript.chat_control, "running_readers", set)
    frame = wx.Frame(None)
    sent, lists, said = [], [], []
    view = NativeTranscript(frame, on_send=sent.append, on_stop=lambda: None,
                            on_code_list=lambda items, here: lists.append((items, here)))
    monkeypatch.setattr(view._notifier, "say",
                        lambda text, processing, activity: said.append((text, activity)))
    yield view, sent, lists, said
    frame.Destroy()


def fill(view):
    view.append("System", "Welcome.")
    view.append("You", "Hello")
    view.append("Claude (tool)", "Read main.py")
    view.append("Claude", REPLY)


def test_speaker_lines_and_links_are_where_the_model_put_them(made):
    view, *_ = made
    fill(view)
    for placed in view._model.placed:
        display = view._model.messages[placed.index].display
        assert view.chat.GetRange(placed.start, placed.start + len(display)) == display
    link = view._model.links[0]
    assert view.chat.GetRange(link.start, link.end) == "the notes"
    assert view.chat.GetLastPosition() == view._model.length


def test_a_new_message_leaves_the_caret_where_it_was(made):
    view, *_ = made
    fill(view)
    view.chat.SetInsertionPoint(view._model.placed[1].start)
    view.append("Claude", "More.")
    assert view._caret() == view._model.placed[1].start


def test_a_filter_keeps_the_caret_on_its_message(made):
    view, *_ = made
    fill(view)
    view.append("Tool result", "120 lines")
    view.append("Claude", "Done.")
    last = len(view._model.messages) - 1
    view.chat.SetInsertionPoint(view._model.start_of(last) + 2)
    view.set_detail("responses")
    assert view._model.message_at(view._caret()) == last
    assert "Read main.py" not in view.chat.GetValue()


def test_a_resume_is_drawn_once_with_the_caret_on_the_last_message(made):
    view, *_ = made
    done = []
    view.append_many([("You", "Hi"), ("Claude", REPLY), ("System", "End.")],
                     then=lambda: done.append(True))
    assert view._caret() == view._model.placed[-1].start
    assert view.chat.GetLastPosition() == view._model.length
    assert not done, "then is called after a turn of the loop"


def test_the_code_list_takes_the_latest_reply_when_the_transcript_is_not_focused(made):
    view, _sent, lists, _said = made
    fill(view)
    view.append("You", "Thanks")
    view.request_code_list()
    items, here = lists[-1]
    assert not here
    assert [item["text"] for item in items] == ["claude --version", "cd x\nclaude update"]
    assert [item["block"] for item in items] == [False, True]


def test_enter_on_a_link_opens_it_and_says_so(made, monkeypatch):
    view, _sent, _lists, said = made
    fill(view)
    opened = []
    monkeypatch.setattr("ui.browser.webbrowser.open",
                        lambda url: opened.append(url) or True)
    monkeypatch.setattr(view.widget.GetTopLevelParent(), "IsActive", lambda: True)
    view.chat.SetInsertionPoint(view._model.links[0].start + 1)
    view._activate()
    assert opened == ["https://a.b/notes"]
    assert said[-1] == ("Opening the link in your browser.", "status")


def test_a_window_not_in_front_raises_nothing_but_the_log_still_sees_it(made):
    view, _sent, _lists, said = made
    logged = []
    view.set_focus_reporter(lambda source, fields: logged.append(fields))
    view.announce("Stopped.")
    assert said == []
    assert logged[-1] == {"what": "live", "region": "status", "text": "Stopped."}


def test_news_for_the_listen_lock_is_heard_with_the_window_not_in_front(made):
    view, _sent, _lists, said = made
    heard = []
    view.announce_away("Claude is still working.")
    assert heard == [] and said == [], "nothing without the lock's reader"
    view.read_away(heard.append)
    view.announce_away("Claude is still working.")
    view.announce("Stopped.")
    assert heard == ["Claude is still working."], "a plain status stays put"
    assert said == []


def test_a_window_the_lock_has_left_stops_reading_away_once_visited(made):
    view, _sent, _lists, _said = made
    heard = []
    view.read_away(heard.append)
    view.go_quiet()
    view.announce_reply("Hydra's reply.")
    # The user looks in on this window for a moment, then leaves it.
    view.end_quiet()
    view.announce_reply("Another reply.")
    assert heard == [], "it would talk over the window the lock talks to"


def test_typing_ends_reading_away_and_the_lock_brings_it_back(made):
    view, _sent, _lists, _said = made
    heard = []
    view.read_away(heard.append)
    view.end_away()
    view.announce_away("Claude is still working.")
    assert heard == []
    view.read_away(heard.append)
    view.end_quiet()
    view.announce_away("Claude is still working.")
    assert heard == ["Claude is still working."], "ending quiet keeps it"


def test_a_long_reply_goes_out_in_pieces_one_gap_apart(made, monkeypatch):
    view, _sent, _lists, said = made
    monkeypatch.setattr(view.widget.GetTopLevelParent(), "IsActive", lambda: True)
    paragraph = "x" * (CHUNK_LIMIT * 3 // 4)
    view.announce_reply(f"{paragraph}\n\n{paragraph}")
    assert said == [(paragraph, "reply")]
    assert view._pieces == [paragraph] and view._pump is not None
    view._pump.Stop()
    view._next_piece()
    assert said[-1] == (paragraph, "reply")


def test_a_reply_waits_while_the_lock_hears_the_user(made, monkeypatch):
    # Read the moment it arrived, it would talk over the user's next words.
    view, _sent, _lists, said = made
    monkeypatch.setattr(view.widget.GetTopLevelParent(), "IsActive", lambda: True)
    view.hold_replies()
    view.announce_reply("The reply.")
    assert said == []
    view.release_replies()
    assert said == [("The reply.", "reply")]


def test_enter_in_the_message_box_sends_the_draft_and_empties_it(made):
    view, sent, *_ = made
    view.msg.SetValue("Hello there")
    view._send_draft()
    assert sent == ["Hello there"] and view.msg.GetValue() == ""
    view._send_draft()
    assert sent == ["Hello there"], "an empty box sends nothing"


def test_stop_has_two_labels_and_is_enabled_only_while_busy(made):
    view, *_ = made
    view.set_busy(True)
    assert view.stop.GetLabel() == STOP_BUSY and view.stop.IsEnabled()
    view.set_busy(False)
    assert view.stop.GetLabel() == STOP_IDLE and not view.stop.IsEnabled()


def test_going_idle_leaves_a_focused_stop_enabled(made, monkeypatch):
    """A focused control that becomes disabled leaves focus on no control,
    and a screen reader has nothing to report. The label still changes at
    once: a button saying Claude is working after the turn would be lying."""
    view, *_ = made
    view.set_busy(True)
    monkeypatch.setattr(wx.Window, "FindFocus", staticmethod(lambda: view.stop))
    view.set_busy(False)
    assert view.stop.GetLabel() == STOP_IDLE and view.stop.IsEnabled()


def test_clear_empties_the_transcript_and_the_reply_queue(made):
    view, *_ = made
    fill(view)
    view._pieces = ["left over"]
    view.clear()
    assert view.chat.GetValue() == "" and view._pieces == []
    assert view._model.messages == []


def test_clear_moves_focus_out_of_the_transcript_first(made, monkeypatch):
    # Otherwise focus is left on a control with nothing in it.
    view, *_ = made
    fill(view)
    moved = []
    monkeypatch.setattr(wx.Window, "FindFocus", staticmethod(lambda: view.chat))
    monkeypatch.setattr(view, "focus_input",
                        lambda: moved.append(view.chat.GetValue() != ""))
    view.clear()
    assert moved == [True]


@pytest.fixture
def inside(made, monkeypatch):
    """`made`, active, with focus taken to be in the transcript."""
    view = made[0]
    monkeypatch.setattr(view.widget.GetTopLevelParent(), "IsActive", lambda: True)
    monkeypatch.setattr(wx.Window, "FindFocus", staticmethod(lambda: view.chat))
    return made


def test_the_number_keys_move_by_speaker_and_say_the_speaker_line(inside):
    view, _sent, _lists, said = inside
    fill(view)
    view.append("You", "Thanks")
    view.chat.SetInsertionPoint(0)
    view._jump("3", 1)
    assert view._caret() == view._model.placed[1].start
    view._jump("3", 1)
    assert view._caret() == view._model.placed[-1].start
    view._jump("2", -1)
    assert view._caret() == view._model.placed[3].start
    view._jump("4", -1)
    assert view._caret() == view._model.placed[2].start
    assert [text for text, _activity in said] == [
        "You", "You", "Claude", "Claude, tool request"]


def test_i_and_l_move_by_list_item_and_list_and_say_the_item(inside):
    view, _sent, _lists, said = inside
    view.append("Claude", "First:\n\n- a\n- b\n\nSecond:\n\n1. c")
    view.chat.SetInsertionPoint(0)
    view._jump("I", 1)
    view._jump("I", 1)
    view._jump("L", 1)
    view._jump("L", -1)
    assert [text for text, _activity in said] == ["• a", "• b", "1. c", "• a"]
    view._jump("L", -1)
    assert said[-1] == ("No more lists", "navigation")


def test_f3_moves_through_matches_wrapping_round_and_says_the_line(inside):
    view, _sent, _lists, said = inside
    fill(view)
    view.append("Claude", "Update done.")
    view._needle = "update"
    view.chat.SetInsertionPoint(0)
    view.find_again(1)
    first = view._caret()
    assert said[-1] == ("claude update", "navigation")
    view.find_again(1)
    assert said[-1] == ("Update done.", "navigation")
    view.find_again(1)
    assert view._caret() == first, "past the last match it wraps to the first"
    view.find_again(-1)
    assert said[-1] == ("Update done.", "navigation")


def test_f3_with_no_match_says_so_and_leaves_the_caret(inside):
    view, _sent, _lists, said = inside
    fill(view)
    view._needle = "absent"
    view.chat.SetInsertionPoint(5)
    view.find_again(1)
    assert view._caret() == 5
    assert said[-1] == ("Not found: absent", "navigation")


class FakeFind:
    """FindDialog answered with `typed` and Find, as ShowModal would."""
    typed = ""

    def __init__(self, parent, text, on_find):
        self._on_find = on_find

    def ShowModal(self):
        self._on_find(self.typed)
        return wx.ID_OK

    def Destroy(self):
        pass


def test_the_find_dialog_opens_on_the_last_search_and_finds_what_is_typed(app):
    frame = wx.Frame(None)
    found = []
    dlg = FindDialog(frame, "box", found.append)
    try:
        assert dlg.entry.GetValue() == "box"
        dlg.entry.SetValue("notes")
        dlg._on_ok(type("Event", (), {"Skip": lambda self: None})())
        assert found == ["notes"]
    finally:
        dlg.Destroy()
        frame.Destroy()


def test_the_find_dialog_moves_the_caret_before_it_closes(inside, monkeypatch):
    view, *_ = inside
    fill(view)
    moves = []
    monkeypatch.setattr(native_transcript, "FindDialog", FakeFind)
    monkeypatch.setattr(FakeFind, "typed", "notes")
    monkeypatch.setattr(view, "_move_caret",
                        lambda pos, line, entering: moves.append((pos, line, entering)))
    view.chat.SetInsertionPoint(0)
    view.find()
    [(pos, line, entering)] = moves
    assert view._caret() == pos, "set while the dialog was still open"
    assert entering and "notes" in line
    assert view._needle == "notes"


def test_from_outside_the_transcript_shift_h_is_the_latest_and_h_the_first(made):
    view, *_ = made
    fill(view)
    view.chat.SetInsertionPoint(0)
    view._jump("H", -1)
    assert view._caret() == view._model.placed[-1].start
    view._jump("H", 1)
    assert view._caret() == view._model.placed[0].start


@pytest.fixture
def shown(made, monkeypatch):
    """`made`, in a window that is active and on screen."""
    top = made[0].widget.GetTopLevelParent()
    monkeypatch.setattr(top, "IsActive", lambda: True)
    monkeypatch.setattr(top, "IsShown", lambda: True)
    return made


def test_entering_with_jaws_running_raises_the_line_after_focus(shown, monkeypatch):
    view, _sent, _lists, said = shown
    fill(view)
    monkeypatch.setattr(native_transcript.chat_control, "running_readers", lambda: {"jaws"})
    view._jump("H", -1)
    assert said == []
    wx.GetApp().ProcessPendingEvents()
    assert said == [("Claude", "navigation")]


def test_entering_with_narrator_running_moves_the_caret_first_and_raises_the_line(
        shown, monkeypatch):
    view, _sent, _lists, said = shown
    fill(view)
    monkeypatch.setattr(native_transcript.chat_control, "running_readers",
                        lambda: {"narrator"})
    view._jump("H", -1)
    wx.GetApp().ProcessPendingEvents()
    assert said == [("Claude", "navigation")]


def test_entering_with_nvda_alone_raises_nothing(shown):
    view, _sent, _lists, said = shown
    fill(view)
    view._jump("H", -1)
    wx.GetApp().ProcessPendingEvents()
    assert said == []


def test_activation_with_focus_on_no_control_puts_it_in_the_message_box(made, monkeypatch):
    view, *_ = made
    focused = []
    monkeypatch.setattr(view.widget.GetTopLevelParent(), "IsActive", lambda: True)
    monkeypatch.setattr(view.msg, "SetFocus", lambda: focused.append("msg"))
    view._settle_focus(None)
    assert focused == ["msg"]


def test_focus_settled_after_the_window_has_gone_does_nothing(app, monkeypatch):
    """Activation queues `_settle_focus`, and the window can be destroyed
    before it runs."""
    monkeypatch.setattr(native_transcript.chat_control, "running_readers", set)
    frame = wx.Frame(None)
    view = NativeTranscript(frame, on_send=lambda text: None, on_stop=lambda: None,
                            on_code_list=lambda items, here: None)
    msg = view.msg
    frame.Destroy()
    wx.GetApp().Yield(True)
    assert not view.widget
    view._settle_focus(None)
    view._settle_focus(msg)


def test_the_message_box_is_tinted_while_the_lock_talks_here(made):
    view = made[0]
    palette = native_transcript.PALETTES["light"]
    view.set_listening(True)
    assert view.msg.GetBackgroundColour() == wx.Colour(*palette["listening"])
    view.set_listening(False)
    assert view.msg.GetBackgroundColour() == wx.Colour(*palette["field"])


def test_typing_that_does_nothing_in_the_transcript_is_stray():
    stray = NativeTranscript._is_stray_key
    assert stray(ord("W"), False) and stray(ord("5"), False)
    assert stray(ord(" "), False) and stray(ord("?"), False)
    # The quick navigation letters, and anything with Ctrl or Alt.
    assert not stray(ord("H"), False) and not stray(ord("2"), False)
    assert not stray(ord("W"), True)
    assert not stray(wx.WXK_DOWN, False) and not stray(wx.WXK_NUMPAD5, False)
