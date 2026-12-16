"""The native transcript's message model: what is placed where, what the
filters hide, and the positions the letter keys and the lists work from."""

import pytest

from chat.detail import RESPONSES, TOOL_LINES
from chat.markdown import speaker_line, units
from chat.model import SEPARATOR, Transcript, line_style, speaker_info


def text_of(runs):
    return "".join(text for text, _style in runs)


@pytest.fixture
def chat():
    t = Transcript()
    t.add("System", "Welcome.")
    t.add("You", "Hello")
    t.add("Claude (tool)", "Read main.py")
    t.add("Tool result", "120 lines")
    t.add("Claude", "See `main.py` and [docs](https://a.b).")
    return t


def test_each_message_is_its_speaker_line_then_its_body(chat):
    assert text_of(chat.layout()) == SEPARATOR.join([
        "System\nWelcome.", "You\nHello", "Claude, tool request\nRead main.py",
        "Tool result\n120 lines", "Claude\nSee main.py and docs."])


def test_the_speaker_line_is_styled_by_its_tone():
    t = Transcript()
    assert t.add("Claude", "Hi")[0] == ("Claude", speaker_line("claude"))
    assert t.add("Claudio update", "1.32")[1] == ("Claudio update", speaker_line("you"))
    assert line_style("toolresult") == line_style("system") == speaker_line("meta")


def test_adding_returns_exactly_what_a_full_redraw_would_append(chat):
    added = text_of(chat.add("Claude", "More."))
    whole = text_of(chat.layout())
    assert whole.endswith(added) and added.startswith(SEPARATOR)
    assert units(whole) == chat.length


def test_starts_point_at_speaker_lines(chat):
    whole = text_of(chat.layout())
    assert [whole[p.start:].split("\n")[0] for p in chat.placed] == [
        "System", "You", "Claude, tool request", "Tool result", "Claude"]


def test_only_claudes_markdown_is_converted(chat):
    chat.add("You", "**literal**")
    chat.add("Claude (background)", "**bold**")
    chat.add("Claude (thinking)", "`thought`")
    assert chat.messages[-3].spoken == "**literal**"
    assert chat.messages[-2].spoken == "bold"
    assert chat.messages[-1].spoken == "thought"


def test_links_and_code_are_placed_absolutely_with_their_message(chat):
    whole = text_of(chat.layout())
    [code] = chat.code
    [link] = chat.links
    assert whole[code.start:code.end] == "main.py" and code.message == 4
    assert whole[link.start:link.end] == "docs" and link.item.url == "https://a.b"
    assert chat.code_at(code.start) is code and chat.code_at(code.end + 1) is None
    assert chat.link_at(link.start + 1) is link


def test_the_caret_just_after_an_item_is_on_it_unless_another_starts_there():
    t = Transcript()
    t.add("Claude", "`a``b` and `c`.")
    first, second, third = t.code
    assert t.code_at(first.end) is second, "an item starting at the caret wins"
    assert t.code_at(third.end) is third
    assert t.code_at(third.end + 1) is None


def test_responses_only_hides_tools_and_keeps_claudios_own_voice(chat):
    chat.add("Claude (thinking)", "Hmm")
    chat.add("Claudio update", "Claudio 1.33.0 is available.")
    chat.add("Error", "The API refused the request.")
    chat.add("Not installed", "A title used as a speaker")
    chat.detail = RESPONSES
    chat.layout()
    kinds = [chat.messages[p.index].kind for p in chat.placed]
    assert kinds == ["system", "you", "claude", "update", "error", "system"]


def test_thinking_has_its_own_switch_under_responses_only(chat):
    chat.add("Claude (thinking)", "Hmm")
    chat.detail = RESPONSES
    chat.show_thinking = True
    chat.layout()
    assert chat.messages[chat.placed[-1].index].kind == "thinking"


def test_a_hidden_message_adds_nothing(chat):
    chat.detail = RESPONSES
    chat.layout()
    length = chat.length
    assert chat.add("Tool result", "x") is None
    assert chat.length == length and len(chat.messages) == 6


def test_newest_shown_follows_the_filter(chat):
    assert chat.newest_shown()
    chat.detail = RESPONSES
    chat.layout()
    chat.add("Claude (tool)", "Read")
    assert not chat.newest_shown()
    chat.add("Claude", "Done.")
    assert chat.newest_shown()
    assert not Transcript().newest_shown()


def test_next_and_previous_stop(chat):
    chat.layout()
    stops = chat.message_stops()
    starts = [p.start for p in chat.placed]
    assert [start for start, _line in stops] == starts
    assert chat.next_stop(stops, 0) == (starts[1], "You")
    assert chat.next_stop(stops, starts[1])[0] == starts[2]
    assert chat.next_stop(stops, starts[-1]) is None
    assert chat.previous_stop(stops, starts[2])[0] == starts[1]
    assert chat.previous_stop(stops, starts[2] + 3)[0] == starts[2]
    assert chat.previous_stop(stops, 0) is None


def test_matches_ignore_case_and_count_positions_past_an_emoji():
    t = Transcript()
    t.add("You", "\U0001F600 claude, find me")
    t.add("Claude", "**Find** `me` too")
    whole = text_of(t.layout())
    found = t.matches("FIND")
    assert len(found) == 2
    # Python indexes drift by one after the emoji, so the second is checked
    # against the UTF-16 text, which is what rich edit counts in.
    wide = whole.encode("utf-16-le", "surrogatepass")
    for start, end in found:
        assert wide[start * 2:end * 2].decode("utf-16-le").lower() == "find"
    starts = [start for start, _end in t.matches("claude")]
    assert len(starts) == 2 and starts[1] == t.placed[1].start, "speaker lines count"


def test_message_stops_by_level(chat):
    chat.layout()
    assert [line for _start, line in chat.message_stops(2)] == ["Claude"]
    assert [line for _start, line in chat.message_stops(3)] == ["You"]
    assert [line for _start, line in chat.message_stops(4)] == [
        "System", "Claude, tool request", "Tool result"]


def test_thinking_is_a_level_2_stop_beside_the_replies(chat):
    chat.add("Claude (thinking)", "Hmm")
    chat.layout()
    assert [line for _start, line in chat.message_stops(2)] == [
        "Claude", "Claude is thinking"]


def test_item_stops_are_placed_absolutely_and_lists_start_at_their_first_item(chat):
    chat.add("Claude", "Steps:\n\n1. one\n2. two\n\nThen:\n\n- three")
    whole = text_of(chat.layout())
    items = chat.item_stops()
    assert [line for _start, line in items] == ["1. one", "2. two", "• three"]
    assert all(whole[start:].startswith(line) for start, line in items)
    assert [line for _start, line in chat.item_stops(firsts=True)] == [
        "1. one", "• three"]


def test_message_at(chat):
    chat.layout()
    assert chat.message_at(chat.placed[2].start + 4) == 2
    assert chat.message_at(chat.length) == 4


def test_the_caret_keeps_its_message_across_a_filter_change(chat):
    chat.layout()
    chat.detail = RESPONSES
    chat.layout()
    # The tool request is hidden, so the caret goes to the next message shown.
    assert chat.start_of(2) == chat.placed[2].start
    assert chat.message_at(chat.start_of(2)) == 4
    assert chat.message_at(chat.start_of(1)) == 1


def test_the_response_is_the_latest_reply_unless_shown_thinking_follows(chat):
    chat.layout()
    reply = chat.placed[-1].start
    assert chat.response_start() == reply
    chat.add("Claude (thinking)", "The answer is in here")
    assert chat.response_start() == chat.placed[-1].start
    chat.detail = RESPONSES
    chat.layout()
    assert chat.response_start() == chat.placed[-1].start
    assert chat.messages[chat.placed[-1].index].kind == "claude"


def test_with_no_reply_the_response_is_the_last_message():
    t = Transcript()
    assert t.response_start() is None
    t.add("System", "Welcome.")
    assert t.response_start() == 0


def test_scoped_lists_take_the_caret_message_or_the_latest_with_any(chat):
    chat.add("Claude", "No code here.")
    chat.add("Claude", "`one` and `two`")
    chat.layout()
    items, here = chat.scoped(chat.code)
    assert not here and [a.item.text for a in items] == ["one", "two"]
    items, here = chat.scoped(chat.code, 4)
    assert here and [a.item.text for a in items] == ["main.py"]
    assert chat.scoped(chat.code, 5) == ([], True)


def test_clear_forgets_everything(chat):
    chat.layout()
    chat.clear()
    assert chat.messages == [] and chat.placed == [] and chat.length == 0
    assert chat.layout() == []


def test_extend_then_layout_matches_adding_one_at_a_time(chat):
    pairs = [(m.speaker, m.text) for m in chat.messages]
    other = Transcript()
    other.extend(pairs)
    assert text_of(other.layout()) == text_of(chat.layout())
    assert other.placed == chat.placed


def test_an_unmapped_speaker_is_a_system_notice_under_its_own_name():
    assert speaker_info("Remote Control") == (4, "system", "Remote Control")


def test_tool_lines_keeps_each_request_and_cuts_each_result_to_one_line(chat):
    chat.add("Tool result", "collected 12 items\n\n12 passed\nall good")
    chat.detail = TOOL_LINES
    text = text_of(chat.layout())
    assert "Claude, tool request\nRead main.py" in text
    assert "Tool result\ncollected 12 items. 4 lines." in text
    assert "12 passed" not in text
    assert chat.matches("12 passed") == []
