"""A Claudio window knows itself by the handle `foreground.front_window`
gives while it is in front, so the voice key's words for the window in front
reach it and not the assistant."""

import os
import sys

import pytest


@pytest.mark.skipif(sys.platform != "darwin", reason="the Mac's handles")
def test_a_mac_window_is_its_process_as_front_window_names_it(monkeypatch):
    from mac import foreground

    class App:
        def processIdentifier(self):
            return os.getpid()

        def localizedName(self):
            return "Claudio"

    class Workspace:
        def frontmostApplication(self):
            return App()

    class NSWorkspace:
        @staticmethod
        def sharedWorkspace():
            return Workspace()

    monkeypatch.setattr(foreground, "NSWorkspace", NSWorkspace)
    handle, pid, _name = foreground.front_window()
    assert handle == foreground.own_handle(object()) == pid
