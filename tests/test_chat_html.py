"""The HTML converter for the Mac's web view conversation: the same words as
the Windows transcript, as real page structure, with nothing from a reply
reaching the page unescaped."""

from html.parser import HTMLParser

from chat import html as chat_html
from chat.detail import DETAIL_LEVELS
from chat.markdown import render
from chat.model import Message, Transcript


class _Text(HTMLParser):
    """The page's text as VoiceOver gets it, and its tags in order, checked
    for nesting as they go."""

    VOID = {"br"}
    # Tags that end a run of words, as a line or block break does.
    BREAKS = {"br", "p", "li", "pre", "div", "td", "th", "tr", "h2", "h3", "h4"}

    def __init__(self):
        super().__init__()
        self.text, self.tags, self.open = [], [], []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        if tag in self.BREAKS:
            self.text.append(" ")
        if tag not in self.VOID:
            self.open.append(tag)

    def handle_endtag(self, tag):
        assert self.open and self.open[-1] == tag, f"</{tag}> closes {self.open}"
        self.open.pop()
        if tag in self.BREAKS:
            self.text.append(" ")

    def handle_data(self, data):
        self.text.append(data)


def parse(markup):
    page = _Text()
    page.feed(markup)
    page.close()
    assert not page.open, f"left open: {page.open}"
    return page


def words(markup):
    return " ".join("".join(parse(markup).text).split())


def test_paragraphs_keep_their_line_breaks():
    out, _codes = chat_html.body("First line\nsecond line\n\n\nNext paragraph.")
    assert out == "<p>First line<br>second line</p><p>Next paragraph.</p>"


def test_inline_styles_become_elements():
    out, _codes = chat_html.body("A **bold** word, an *italic* one and `code`.")
    assert out == ("<p>A <strong>bold</strong> word, an <em>italic</em> one "
                   "and <code>code</code>.</p>")


def test_a_reply_cannot_put_html_in_the_page():
    out, _codes = chat_html.body('<script>alert(1)</script> and <b onclick="x">')
    assert "<script" not in out and "<b " not in out
    assert words(out) == '<script>alert(1)</script> and <b onclick="x">'


def test_links_open_only_the_allowed_schemes():
    out, _codes = chat_html.body("[docs](https://example.com/a?b=1&c=2) and "
                                 "[bad](javascript:alert(1))")
    assert '<a href="https://example.com/a?b=1&amp;c=2">docs</a>' in out
    assert 'href="javascript' not in out


def test_a_bare_address_is_a_link_without_its_full_stop():
    out, _codes = chat_html.body("See https://example.com.")
    assert out == '<p>See <a href="https://example.com">https://example.com</a>.</p>'


def test_lists_are_real_and_nest():
    out, _codes = chat_html.body("- one\n- two\n  - inner\n- three\n\nAfter.")
    assert out == ("<ul><li>one</li><li>two<ul><li>inner</li></ul></li>"
                   "<li>three</li></ul><p>After.</p>")


def test_numbered_lists_keep_the_numbers_written():
    out, _codes = chat_html.body("3. three\n4. four")
    assert out == '<ol><li value="3">three</li><li value="4">four</li></ol>'


def test_a_change_of_list_kind_starts_a_new_list():
    out, _codes = chat_html.body("- dot\n1. one")
    assert out == '<ul><li>dot</li></ul><ol><li value="1">one</li></ol>'


def test_blank_lines_between_items_keep_one_list():
    out, _codes = chat_html.body("- one\n\n- two")
    assert out == "<ul><li>one</li><li>two</li></ul>"


def test_code_blocks_have_a_copy_button_and_their_text():
    out, codes = chat_html.body("Run:\n\n```\nls -lt\n```\n\nDone.")
    assert out == ('<p>Run:</p><pre><code>ls -lt</code></pre>'
                   '<button type="button" class="copy" aria-label="Copy code block, '
                   '1 line" data-code="0">Copy</button>'
                   "<p>Done.</p>")
    assert codes == ["ls -lt"]


def test_the_copy_button_is_named_with_the_block_s_line_count():
    out, _codes = chat_html.body("```\ncd x\nmake\n```")
    assert 'aria-label="Copy code block, 2 lines"' in out


def test_code_inside_a_list_item_stays_in_it():
    out, codes = chat_html.body("- step\n  ```\n  make\n  ```\n- next")
    page = parse(out)
    assert page.tags == ["ul", "li", "pre", "code", "button", "li"]
    assert codes == ["make"]


def test_an_empty_code_block_has_no_button():
    out, codes = chat_html.body("```\n```")
    assert out == "<pre><code></code></pre>" and codes == []


def test_a_heading_in_a_reply_is_bold_text_not_a_heading():
    out, _codes = chat_html.body("## Steps\nDo this.")
    assert out == '<p class="heading"><strong>Steps</strong></p><p>Do this.</p>'


def test_tables_are_real_tables():
    out, _codes = chat_html.body("| Name | Size |\n|---|---|\n| a | 1 |\n| b | 2 |")
    assert out == ('<table><thead><tr><th scope="col">Name</th>'
                   '<th scope="col">Size</th></tr></thead><tbody>'
                   "<tr><td>a</td><td>1</td></tr><tr><td>b</td><td>2</td></tr>"
                   "</tbody></table>")


def test_the_words_match_the_windows_transcript():
    """Apart from what Windows adds as text and the page gives as structure:
    bullets, code labels and end lines, and table headers on each row."""
    reply = ("Intro with **bold** and [a link](https://example.com).\n\n"
             "## A heading\n\nSecond paragraph\nover two lines.")
    assert words(chat_html.body(reply)[0]) == " ".join(render(reply).text.split())


def test_a_message_is_a_div_with_a_heading_at_its_level():
    out, _codes = chat_html.message(Message.make("Claude", "Hi."), 4)
    assert out == ('<div class="message k-claude" id="m4">'
                   '<h2 tabindex="-1" class="t-claude">Claude</h2>'
                   '<div class="full"><p>Hi.</p></div></div>')
    assert "<h3" in chat_html.message(Message.make("You", "Hi"), 0)[0]
    assert "<h4" in chat_html.message(Message.make("System", "Hi"), 0)[0]


def test_your_messages_and_tool_output_are_shown_as_written():
    out, _codes = chat_html.message(Message.make("You", "**not bold** <x>"), 0)
    assert '<div class="plain">**not bold** &lt;x&gt;</div>' in out


def test_a_tool_result_carries_its_one_line_form():
    out, _codes = chat_html.message(Message.make("Tool result", "a\nb\nc"), 0)
    assert '<div class="brief"><div class="plain">a. 3 lines.</div></div>' in out


def test_the_css_hides_what_the_model_hides():
    css = chat_html.visibility_css()
    model = Transcript()
    for speaker in ("Claude", "Claude (thinking)", "Claude (tool)", "Tool result",
                    "You", "System"):
        model.messages = [Message.make(speaker, "x")]
        kind = model.messages[0].kind
        for detail in DETAIL_LEVELS:
            for thinking in (False, True):
                model.detail, model.show_thinking = detail, thinking
                flag = ".thinking" if thinking else ":not(.thinking)"
                hidden = f"body.{detail}{flag} .k-{kind}" in css
                assert hidden == (not model.visible(0)), (speaker, detail, thinking)


def test_body_classes():
    assert chat_html.body_classes("full", False) == "full"
    assert chat_html.body_classes("lines", True) == "lines thinking"
