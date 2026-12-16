"""The markdown converter for the native transcript: what a reply reads as, and
where its links and code are."""

from chat.markdown import (
    BLOCK_END,
    BOLD,
    BULLET,
    CODE,
    ITALIC,
    PLAIN,
    render,
    render_plain,
    units,
)


def spans(rendered, items):
    """Each item's range as the text it covers."""
    text = rendered.text.encode("utf-16-le")
    return [text[i.start * 2:i.end * 2].decode("utf-16-le") for i in items]


def test_plain_paragraphs_keep_their_words_and_lose_extra_blank_lines():
    out = render("\n\nFirst line\nsecond line\n\n\n\nNext paragraph.\n\n")
    assert out.text == "First line\nsecond line\n\nNext paragraph."


def test_emphasis_markers_go_and_the_style_stays():
    out = render("A **bold** word, an *italic* one and __another__.")
    assert out.text == "A bold word, an italic one and another."
    assert ("bold", BOLD) in out.runs
    assert ("italic", ITALIC) in out.runs
    assert ("another", BOLD) in out.runs


def test_snake_case_and_arithmetic_are_not_emphasis():
    assert render("Set my_long_name to 2 * 3 * 4.").text == \
        "Set my_long_name to 2 * 3 * 4."


def test_an_unclosed_marker_is_left_as_written():
    assert render("A ** stray and a ` tick").text == "A ** stray and a ` tick"


def test_headings_are_bold_lines():
    out = render("## The plan\nBody. Learn C#")
    assert out.text == "The plan\nBody. Learn C#"
    assert out.runs[0] == ("The plan", BOLD)


def test_headings_are_recorded_with_their_level():
    out = render("# Guide\nIntro\n\n## Starting **now**\nBody")
    assert [(h.text, h.level) for h in out.headings] == [("Guide", 1),
                                                        ("Starting now", 2)]
    assert spans(out, out.headings) == ["Guide", "Starting now"]


def test_closing_hashes_go_but_a_hash_in_a_word_stays():
    assert render("# Notes on C# ##").text == "Notes on C#"


def test_lists_keep_numbers_and_get_a_bullet_character():
    out = render("- one\n* two\n  + nested\n1. first\n2) second")
    assert out.text == (f"{BULLET} one\n{BULLET} two\n  {BULLET} nested\n"
                        "1. first\n2) second")


def test_list_items_are_recorded_from_their_bullet_or_number():
    out = render("Intro\n- one\n  + nested\n2) two")
    assert [(out.text[i.start:i.end], i.first) for i in out.items] == [
        (f"{BULLET} one", True), (f"{BULLET} nested", False), ("2) two", False)]
    assert [i.text for i in out.items] == [f"{BULLET} one", f"{BULLET} nested", "2) two"]


def test_a_list_runs_on_across_blank_lines_and_indented_lines_and_code():
    out = render("1. Run this:\n   ```\n   make\n   ```\n\n   then wait\n\n2. Next")
    assert [i.first for i in out.items] == [True, False]


def test_an_unindented_paragraph_or_heading_ends_a_list():
    out = render("- a\n\nBetween\n- b\n## Heading\n- c\n```\nx\n```\n- d")
    assert [i.first for i in out.items] == [True, True, True, True]


def test_an_items_text_survives_an_emoji_before_it():
    out = render("\U0001F600 Done:\n- **bold** item")
    [item] = out.items
    assert item.text == f"{BULLET} bold item"


def test_a_rule_is_dropped():
    assert render("Above\n\n---\n\nBelow").text == "Above\n\nBelow"


def test_a_code_block_sits_between_its_label_and_end_lines():
    out = render("Run:\n```bash\ncd here\npython go.py\n```\nDone.")
    assert out.text == ("Run:\nCode, 2 lines:\ncd here\npython go.py\n"
                        f"{BLOCK_END}\nDone.")
    [block] = out.code
    assert block.block and block.text == "cd here\npython go.py"
    assert spans(out, [block]) == [f"Code, 2 lines:\ncd here\npython go.py\n{BLOCK_END}"]
    assert ("cd here\npython go.py", CODE) in out.runs


def test_a_code_block_keeps_markdown_and_blank_lines_literal():
    out = render("```\n**not bold**\n\n# not a heading\n```")
    assert out.code[0].text == "**not bold**\n\n# not a heading"


def test_an_indented_fence_in_a_list_is_dedented_by_its_own_indent():
    out = render("1. Run this:\n   ```\n   make\n     indented\n   ```")
    assert out.code[0].text == "make\n  indented"


def test_an_unclosed_fence_runs_to_the_end():
    out = render("```\nstill code")
    assert out.code[0].text == "still code"
    assert out.text.endswith(BLOCK_END)


def test_one_line_block_says_line():
    assert render("```\nx\n```").text.startswith("Code, 1 line:\n")


def test_inline_code_is_registered_and_literal():
    out = render("Run `claude --version` and `**x**`.")
    assert out.text == "Run claude --version and **x**."
    assert [c.text for c in out.code] == ["claude --version", "**x**"]
    assert not any(c.block for c in out.code)
    assert spans(out, out.code) == ["claude --version", "**x**"]


def test_a_markdown_link_reads_as_its_text():
    out = render("See [the **docs**](https://docs.claude.com/x) now.")
    assert out.text == "See the docs now."
    [link] = out.links
    assert (link.url, link.text) == ("https://docs.claude.com/x", "the docs")
    assert spans(out, [link]) == ["the docs"]


def test_a_bare_address_leaves_out_the_full_stop():
    out = render("Notes at https://github.com/a/b/releases. And (https://x.org/y).")
    assert [link.url for link in out.links] == ["https://github.com/a/b/releases",
                                                "https://x.org/y"]


def test_only_allowed_schemes_become_links():
    out = render("[a file](file:///c/x) and [a path](src/main.py)")
    assert out.links == []
    assert out.text == "[a file](file:///c/x) and [a path](src/main.py)"


def test_a_table_reads_as_header_value_lines_a_row_at_a_time():
    out = render("Before\n| Name | Size |\n|:---|---:|\n| a.py | 3 KB |\n"
                 "| b.py | |\nAfter")
    assert out.text == ("Before\nName: a.py\nSize: 3 KB\n\nName: b.py\nAfter")


def test_a_pipe_without_a_rule_line_is_not_a_table():
    assert render("a | b\nc | d").text == "a | b\nc | d"


def test_a_pipe_above_a_rule_with_fewer_cells_stays_prose():
    out = render("Pipe it: git log | head\n---\nNext part.")
    assert out.text == "Pipe it: git log | head\nNext part."


def test_a_table_with_no_rows_keeps_its_headers():
    assert render("| Name | Size |\n|---|---|").text == "Name\nSize"


def test_positions_count_an_emoji_as_two():
    out = render("\U0001F600 `code` [link](https://a.b)")
    assert units("\U0001F600") == 2
    assert out.code[0].start == 3
    assert spans(out, out.code + out.links) == ["code", "link"]


def test_control_characters_and_carriage_returns_go():
    out = render_plain("\x1b[31mred\x1b[0m\r\nnext\rline")
    assert out.text == "[31mred[0m\nnext\nline"
    assert out.length == units(out.text)


def test_plain_text_is_not_converted():
    out = render_plain("**as** `written`")
    assert out.runs == [("**as** `written`", PLAIN)]
    assert out.links == [] and out.code == []
