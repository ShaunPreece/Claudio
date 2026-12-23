"""The Mac's listener for what a target says (`mac/selfdrive/announcements`),
over a made-up accessibility tree: nothing here watches a real app."""

import pytest


pytest.importorskip("ApplicationServices")

from mac.selfdrive import announcements, ax


class Element:
    def __init__(self, role, children=(), **attrs):
        self.attrs = {"AXRole": role, "AXChildren": list(children), **attrs}


@pytest.fixture(autouse=True)
def fake_tree(monkeypatch):
    monkeypatch.setattr(ax, "read", lambda element, attribute:
                        element.attrs.get(attribute))


def test_a_live_region_is_heard_by_its_words():
    region = Element("AXGroup", [
        Element("AXStaticText", AXValue="Your password needs"),
        Element("AXGroup", [Element("AXStaticText", AXValue="a number.")])])
    listener = announcements.Listener(pid=0)
    listener._on_live_region(region)
    assert listener.take() == ["Your password needs a number."]


def test_an_emptied_live_region_says_nothing():
    listener = announcements.Listener(pid=0)
    listener._on_live_region(Element("AXGroup"))
    assert listener.take() == []
