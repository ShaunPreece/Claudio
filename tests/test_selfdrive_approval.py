"""Which driving steps are put to the user and which merely happen.

The gate splits by CONSEQUENCE, not by mechanism, through two lists. Both look
harmless to extend and each fails differently: a key added to the free list
changes something without asking, and a word dropped from the irreversible list
lets supervised mode buy something in silence.
"""

import pytest

from selfdrive import approval


@pytest.mark.parametrize("key", ["tab", "shift+tab"])
def test_keys_that_only_move_are_free(key):
    assert not approval.key_needs_approval(key, "move to the next control")


@pytest.mark.parametrize("key", ["home", "end", "pageup", "page down"])
@pytest.mark.parametrize("role", ["edit", "document"])
def test_caret_keys_are_free_in_text(key, role):
    assert not approval.key_needs_approval(key, "move to the end", role=role)


@pytest.mark.parametrize("key", ["home", "end", "pageup", "page down"])
@pytest.mark.parametrize("role", ["slider", "spinner", "combo box", "list",
                                  "tab", None])
def test_caret_keys_are_asked_about_elsewhere(key, role):
    # End on a slider sets it to maximum; Page Down in a list selects. An
    # unreadable focus (None) asks.
    assert approval.key_needs_approval(key, "move to the end", role=role)


@pytest.mark.parametrize("key", ["up", "down", "left", "right"])
def test_arrows_are_asked_about(key):
    # On a combo box, a slider or a spin control an arrow CHANGES THE VALUE.
    assert approval.key_needs_approval(key, "move down the list")


@pytest.mark.parametrize("key", ["enter", "space", "ctrl+s", "delete", "f5",
                                 "alt+f4"])
def test_keys_that_act_are_asked_about(key):
    assert approval.key_needs_approval(key, "press the button")


def test_free_key_is_asked_about_when_the_step_cannot_be_undone():
    assert approval.key_needs_approval("tab", "tab to the Submit button and send it")


@pytest.mark.parametrize("description", [
    "click the Buy now button",
    "press Send to post the message",
    "delete the selected recording",
    "confirm the payment",
    "publish the page",
    # Other forms of a listed word, and the irregular ones.
    "press Enter, which sends the reply",
    "carry on deleting the old recordings",
    "check the form is submitted",
    "make sure it was sent",
    "move the email to the trash",
    "empty the recycle bin",
    "unsubscribe from the newsletter",
    "discard the draft",
])
def test_irreversible_steps(description):
    assert approval.is_irreversible(description)


@pytest.mark.parametrize("description", [
    "click the Play button",
    "type the address into the search box",
    "open the settings page",
    "move to the next tab",
    # Whole words, not substrings: each of these CONTAINS an irreversible word.
    "type the postcode into the address field",
    "reorder the list by name",
    "click inside the border",
    # Left out on purpose: Cancel is the safe answer in a dialog.
    "press Cancel to close the dialog",
    "format the heading as bold",
])
def test_ordinary_steps(description):
    assert not approval.is_irreversible(description)


@pytest.mark.parametrize("key", ["shift + tab", "Shift+Tab", "TAB"])
def test_every_spelling_of_a_free_key_is_free(key):
    # Judged as the key the channel sends, whatever the spelling.
    assert not approval.key_needs_approval(key, "move to the next control")


@pytest.mark.parametrize("key", ["pgdn", "pgup", "page_down", "prior", "next"])
def test_every_spelling_of_a_caret_key_is_free_in_text(key):
    assert not approval.key_needs_approval(key, "move down", role="edit")


@pytest.mark.parametrize("key", ["ctrl+tab", "shift+end", "squiggle", ""])
def test_a_chord_or_an_unreadable_key_is_asked_about(key):
    assert approval.key_needs_approval(key, "move along", role="edit")
