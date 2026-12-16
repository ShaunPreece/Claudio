"""Claudio explains, once, before the system asks to let it hear the screen
reader, and only with the window in front, the screen reader on and nothing
else open over the window."""

import pytest


wx = pytest.importorskip("wx")

import settings  # noqa: E402
from ui import main_frame  # noqa: E402


class Frame:
    def __init__(self, active=True, driving=False):
        self.active = active
        self.driving = driving

    def IsActive(self):
        return self.active

    def _drive_active(self):
        return self.driving


@pytest.fixture
def offer(monkeypatch):
    allowed, shown = [], []
    answer = [wx.ID_OK]

    class Dialog:
        def __init__(self, parent, text, title, style):
            shown.append(title)

        def SetOKCancelLabels(self, ok, cancel):
            pass

        def ShowModal(self):
            return answer[0]

        def Destroy(self):
            pass

    permission = main_frame.reader_audio_permission
    monkeypatch.setattr(permission, "NEEDED", True)
    monkeypatch.setattr(permission, "reader_on", lambda: True)
    monkeypatch.setattr(permission, "allow", lambda: allowed.append(True))
    monkeypatch.setattr(main_frame.chrome, "behind_a_modal", lambda w: False)
    monkeypatch.setattr(main_frame.wx, "MessageDialog", Dialog)
    return allowed, shown, answer


def test_it_is_offered_once_then_never_again(offer, saved_settings):
    allowed, shown, _ = offer
    main_frame.MainFrame.offer_reader_audio(Frame())
    main_frame.MainFrame.offer_reader_audio(Frame())
    assert shown == [main_frame.READER_AUDIO_TITLE] and allowed == [True]
    assert saved_settings[settings.READER_AUDIO_OFFERED] is True


def test_not_now_asks_the_system_nothing(offer, saved_settings):
    allowed, shown, answer = offer
    answer[0] = wx.ID_CANCEL
    main_frame.MainFrame.offer_reader_audio(Frame())
    assert shown and allowed == []
    assert settings.READER_AUDIO_ALLOWED not in saved_settings


@pytest.mark.parametrize("frame", [Frame(active=False), Frame(driving=True)])
def test_it_waits_for_the_window_to_be_free(offer, saved_settings, frame):
    allowed, shown, _ = offer
    main_frame.MainFrame.offer_reader_audio(frame)
    assert shown == [] and settings.READER_AUDIO_OFFERED not in saved_settings


def test_it_waits_for_the_screen_reader(offer, saved_settings, monkeypatch):
    allowed, shown, _ = offer
    monkeypatch.setattr(main_frame.reader_audio_permission, "reader_on",
                        lambda: False)
    main_frame.MainFrame.offer_reader_audio(Frame())
    assert shown == [] and settings.READER_AUDIO_OFFERED not in saved_settings


def test_nothing_is_offered_where_the_system_does_not_ask(offer, monkeypatch):
    allowed, shown, _ = offer
    monkeypatch.setattr(main_frame.reader_audio_permission, "NEEDED", False)
    main_frame.MainFrame.offer_reader_audio(Frame())
    assert shown == [] and allowed == []
