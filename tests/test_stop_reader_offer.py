"""Claudio offers once, from a window just spoken to, to have the system let
it stop the screen reader, and only where the system asks."""

import pytest


wx = pytest.importorskip("wx")

import settings  # noqa: E402
from ui import main_frame  # noqa: E402


class Frame:
    def __init__(self, active=True):
        self.active = active

    def IsActive(self):
        return self.active


@pytest.fixture
def offer(monkeypatch):
    asked, shown = [], []

    class Dialog:
        def __init__(self, parent, text, title, style):
            shown.append(title)

        def SetOKCancelLabels(self, ok, cancel):
            pass

        def ShowModal(self):
            return wx.ID_OK

        def Destroy(self):
            pass

    permission = main_frame.stop_reader_permission
    monkeypatch.setattr(permission, "NEEDED", True)
    monkeypatch.setattr(permission, "granted", lambda: False)
    monkeypatch.setattr(permission, "ask", lambda: asked.append(True))
    monkeypatch.setattr(main_frame.wx, "MessageDialog", Dialog)
    return asked, shown


def test_it_is_offered_once_then_never_again(offer, saved_settings):
    asked, shown = offer
    main_frame.MainFrame.offer_stop_reader(Frame())
    main_frame.MainFrame.offer_stop_reader(Frame())
    assert shown == [main_frame.STOP_READER_TITLE] and asked == [True]
    assert saved_settings[settings.STOP_READER_OFFERED] is True


def test_a_window_behind_waits_for_next_time(offer, saved_settings):
    asked, shown = offer
    main_frame.MainFrame.offer_stop_reader(Frame(active=False))
    assert shown == [] and settings.STOP_READER_OFFERED not in saved_settings


def test_nothing_is_offered_where_the_system_does_not_ask(offer, monkeypatch):
    asked, shown = offer
    monkeypatch.setattr(main_frame.stop_reader_permission, "NEEDED", False)
    main_frame.MainFrame.offer_stop_reader(Frame())
    assert shown == [] and asked == []
