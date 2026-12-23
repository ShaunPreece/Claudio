"""The user guide describes App settings as the dialog builds it."""

import pytest


pytest.importorskip("wx")

from spoken import spoken_list
from ui import user_guide_dialog


_COUNTS = {7: "seven", 8: "eight", 9: "nine", 10: "ten", 11: "eleven",
           12: "twelve"}


def test_the_guide_names_every_settings_tab_in_order(build_settings):
    notebook = build_settings().notebook
    tabs = [notebook.GetPageText(i) for i in range(notebook.GetPageCount())]
    guide = " ".join(user_guide_dialog.GUIDE.split())
    expected = f"on {_COUNTS[len(tabs)]} tabs: {spoken_list(tabs)}."
    assert expected in guide


def test_each_system_sees_its_own_lines_without_their_marks():
    text = ("Both.\n[Windows] Only Windows.\n"
            "  [Mac] Only the Mac, Ctrl+E on this PC.")
    assert (user_guide_dialog.for_system(text, "Windows")
            == "Both.\nOnly Windows.")
    assert (user_guide_dialog.for_system(text, "Mac")
            == "Both.\n  Only the Mac, Command+E on this Mac.")


def test_a_sentence_both_systems_share_is_whole_on_each():
    for system in ("Windows", "Mac"):
        guide = " ".join(user_guide_dialog.for_system(
            user_guide_dialog.GUIDE_TEXT, system).split())
        assert ("with Y, N or A. A question waiting takes your answer "
                "wherever you are, even with a Claudio window in front."
                in guide)


def test_neither_guide_keeps_a_mark_or_the_other_systems_words():
    from ui.user_guide_dialog import GUIDE_TEXT, for_system

    for system in ("Windows", "Mac"):
        guide = for_system(GUIDE_TEXT, system)
        assert "[Windows]" not in guide and "[Mac]" not in guide
    mac = for_system(GUIDE_TEXT, "Mac")
    for word in ("Ctrl+", "NVDA", "JAWS", "File Explorer", "notification area",
                 "Alt+", " PC"):
        assert word not in mac, word
