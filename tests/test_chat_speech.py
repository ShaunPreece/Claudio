"""How a reply is cut into the notifications a screen reader is sent."""

from chat.speech import CHUNK_LIMIT, RESULT_LINE_LIMIT, chunks, result_summary


def test_a_short_reply_is_one_piece():
    assert chunks("  Yes.\n") == ["Yes."]
    assert chunks("  \n") == []


def test_paragraphs_are_packed_whole_up_to_the_limit():
    # Three fit in one piece with their blank lines; four do not.
    paragraph = "x" * (CHUNK_LIMIT * 3 // 10)
    text = "\n\n".join([paragraph] * 7)
    out = chunks(text)
    assert out == ["\n\n".join([paragraph] * 3)] * 2 + [paragraph]
    assert all(len(piece) <= CHUNK_LIMIT for piece in out)


def test_a_long_paragraph_is_cut_at_sentences():
    sentence = "This sentence is about forty characters. "
    paragraph = (sentence * (CHUNK_LIMIT * 3 // len(sentence))).strip()
    out = chunks(paragraph)
    assert len(out) > 1
    assert all(len(piece) <= CHUNK_LIMIT for piece in out)
    assert all(piece.endswith(".") for piece in out)
    assert " ".join(out) == paragraph


def test_a_long_code_block_is_cut_at_line_ends():
    lines = [f"line {n} of the code" for n in range(CHUNK_LIMIT // 6)]
    out = chunks("\n".join(lines))
    assert all(len(piece) <= CHUNK_LIMIT for piece in out)
    assert "\n".join(out) == "\n".join(lines)


def test_text_with_no_break_at_all_is_cut_hard():
    out = chunks("y" * (CHUNK_LIMIT * 2 + 500))
    assert [len(piece) for piece in out] == [CHUNK_LIMIT, CHUNK_LIMIT, 500]


def test_a_one_line_result_is_heard_whole():
    assert result_summary("  File created.\n") == "File created."


def test_a_longer_result_is_its_first_worded_line_and_its_line_count():
    assert result_summary("\n  \nFiles found:\na.py\nb.py") == "Files found. 3 lines."
    assert result_summary("Done.\nmore") == "Done. 2 lines."


def test_a_long_first_line_is_cut_at_a_word():
    out = result_summary(("word " * 100) + "\nnext")
    assert len(out) <= RESULT_LINE_LIMIT + len(". 2 lines.")
    assert out.endswith("word. 2 lines.")
