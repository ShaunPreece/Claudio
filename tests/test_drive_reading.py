"""The wording of `look` and `read` (`selfdrive.reading`), which every
system's drive shares."""

from helpers import control_list
from selfdrive import reading


def _control(index, name, role="button", **detail):
    return reading.Control(index, name, role, role, True, **detail)


def test_a_control_says_its_number_role_name_and_state():
    found = _control(3, "Flag it", "checkbox", state="not checked")
    assert found.describe() == "3: checkbox 'Flag it', not checked"
    assert _control(4, "").describe() == "4: button, no name"


def test_a_generated_or_numeric_id_is_left_out():
    assert _control(1, "Save", automation_id="saveButton").describe() == \
        "1: button 'Save', id 'saveButton'"
    assert _control(1, "Save", automation_id="1001").describe() == \
        "1: button 'Save'"


def test_a_narrowed_reading_keeps_the_whole_windows_numbers():
    found = control_list(_control(1, "Open"), _control(2, "Save"),
                         _control(3, "Close"), containing="sa")
    text = reading.describe("Editor", found).text
    assert "1 of the 3 things that can be acted on mention 'sa'" in text
    assert "  2: button 'Save'" in text
    assert "1: button 'Open'" not in text


def test_a_scope_narrows_to_the_controls_it_holds():
    found = control_list(
        _control(1, "Open", identity="a"), _control(2, "OK", identity="b"),
        scope=reading.Scope("the dialog 'Save'", {"b"}))
    text = reading.describe("Editor", found, "dialog").text
    assert "are in the dialog 'Save'" in text
    assert "  2: button 'OK'" in text and "Open" not in text


def test_a_within_the_window_has_no_part_for_is_said_and_ignored():
    found = control_list(_control(1, "Open"))
    text = reading.describe("Editor", found, "dialog").text
    assert reading.NO_PART["dialog"] in text
    assert "  1: button 'Open'" in text


def test_an_open_menu_is_named_ahead_of_the_list():
    found = control_list(
        _control(1, "Edit"), _control(2, "Copy", "menu item", popup=True))
    lines = reading.describe("Editor", found).text.splitlines()
    assert lines[1].startswith("A menu is open over the window: number 2 is")


def test_an_empty_window_gives_the_systems_own_account():
    result = reading.describe("Game", control_list(),
                              nothing_readable="Use see.")
    assert result.empty and result.text == "Window: Game\nUse see."


def test_a_cut_reading_says_so():
    text = reading.read("Page", ["one", "two"], True)
    assert text.startswith("Window: Page\none\ntwo\n(Cut short, with more")
    assert reading.read("Page", [], False, "zebra") == \
        "Window: Page\nNo text containing 'zebra'."


def test_words_not_found_in_a_cut_reading_may_be_further_on():
    text = reading.read("Page", [], True, "zebra")
    assert "'zebra' in the part that was read" in text
    assert "may be further on" in text


def test_one_control_read_with_words_keeps_its_name_and_the_lines_holding_them():
    text = "html content 'Prices'\nText: Tea\n10\nCoffee\n12"
    assert reading.control(text, "coffee") == "html content 'Prices'\nCoffee"
    assert reading.control(text) == text


def test_a_search_of_part_of_a_control_says_there_was_more():
    held = "edit 'Log'\nText: heron 1\nquiet\n" + reading.CUT_SHORT
    assert reading.control(held, "heron") == (
        "edit 'Log'\nText: heron 1\n" + reading.CUT_SHORT)


def test_more_lines_with_the_words_than_one_reading_returns_are_cut():
    line = "heron " + "x" * 93
    text = "\n".join(["edit 'Log'", *[line] * 1000])
    said = reading.control(text, "heron")
    assert said.endswith("\n" + reading.CUT_SHORT)
    assert len(said) < reading.CONTROL_TEXT_LIMIT + 200


def test_one_control_without_the_words_says_so_and_where_they_may_be():
    held = "html content 'Page'\nText: Paragraph 1\n" + reading.CUT_SHORT
    assert reading.control(held, "Paragraph 300") == (
        "html content 'Page'\nNo text containing 'Paragraph 300', but the "
        "control holds more than one reading covers, so it may be further on.")
    assert reading.control("button 'Send'\nIt holds no text beyond its name.",
                           "tea") == "button 'Send'\nNo text containing 'tea'."
