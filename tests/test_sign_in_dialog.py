"""The sign-in dialogs: what each stage shows, in what order, and labels.

Built hidden with no event loop running, and the login's `start` and the
browser watcher replaced, so nothing opens, no browser starts, and no window of
the user's is mistaken for one.
"""

import pytest


wx = pytest.importorskip("wx")

pytestmark = pytest.mark.usefixtures("no_focus")

import foreground  # noqa: E402
from helpers import heard_name, tab_stops, windows_only  # noqa: E402
from ui import sign_in_dialog  # noqa: E402


@pytest.fixture
def dialog(app, monkeypatch):
    made = sign_in_dialog._WaitingDialog(None, "You are not signed in.",
                                         "&Later")
    made.started = []
    monkeypatch.setattr(made.login, "start",
                        lambda: made.started.append(True))
    # The watcher takes whatever window is in front for the browser, which in
    # a test run is the window the user is typing in, and a later Continue
    # raises it and moves focus into it.
    monkeypatch.setattr(made, "_watch_for_browser", lambda: None)
    monkeypatch.setattr(sign_in_dialog.login, "log", lambda _line: None)
    yield made
    made.Destroy()


def test_before_continue_only_continue_terminal_and_the_way_out(dialog):
    assert tab_stops(dialog) == [dialog.continue_btn, dialog.terminal_btn,
                                 dialog.cancel_btn]
    assert dialog.cancel_btn.GetLabel() == "&Later"


def test_nothing_starts_until_continue(dialog):
    # The browser takes the foreground the moment the login starts, so a
    # dialog that started it on opening would be cut off after a word.
    assert dialog.started == []
    dialog._on_continue(None)
    dialog._on_continue(None)
    assert dialog.started == [True]


def test_after_continue_the_two_kinds_of_help(dialog):
    dialog._on_continue(None)
    # Continue keeps focus as the status a returning user hears first.
    assert tab_stops(dialog) == [dialog.continue_btn, dialog.code_btn,
                                 dialog.no_browser_btn, dialog.cancel_btn]
    assert dialog.cancel_btn.GetLabel() == "Cancel"


@pytest.fixture
def returning(dialog, monkeypatch):
    """The return run in line: its worker thread and the CallAfter back to
    the UI thread both happen inside the call."""
    dialog._on_continue(None)
    monkeypatch.setattr(sign_in_dialog.wx, "CallAfter",
                        lambda work, *args: work(*args))

    def go():
        dialog._returning = True
        dialog._raise_browser()

    return go


@windows_only
def test_the_waiting_button_returns_to_the_page(dialog, returning,
                                                monkeypatch):
    from win import foreground as win_foreground

    taken_to = []
    focused = []

    class Landed:
        landed = True

    monkeypatch.setattr(win_foreground.win32gui, "IsWindow", lambda h: True)
    monkeypatch.setattr(win_foreground.win32gui, "GetWindowText",
                        lambda h: "Sign in - Claude")
    monkeypatch.setattr(win_foreground.native.NativeChannel, "focus",
                        lambda self, target: taken_to.append(target.key)
                        or Landed())
    monkeypatch.setattr(win_foreground.uia, "focus_document",
                        lambda hwnd: focused.append(hwnd) or True)
    monkeypatch.setattr(win_foreground.uia, "focus_in", lambda **_kwargs: None)
    dialog._browser = 4242
    returning()
    assert taken_to == ["4242"]
    assert focused == [4242]
    assert dialog.continue_btn.GetLabel() == sign_in_dialog._WAITING
    assert dialog._returning is False


def test_a_lost_browser_is_said_on_the_button(dialog, returning):
    dialog._browser = None
    returning()
    assert "could not be found" in dialog.continue_btn.GetLabel()


@pytest.mark.parametrize("route", ["_on_code_shown", "_on_no_browser"])
def test_each_route_asks_for_the_code_in_a_modal_of_its_own(dialog,
                                                            monkeypatch,
                                                            route):
    """Tab stays on the box, OK and Cancel: the waiting dialog's buttons are
    out of reach until the code dialog is answered."""
    seen = []

    def show(code_dialog):
        order = tab_stops(code_dialog)
        assert order[0] is code_dialog.code
        seen.append((heard_name(code_dialog.code),
                     [w.GetLabel() for w in order[1:]]))
        assert dialog._code_dialog is code_dialog
        return wx.ID_CANCEL

    monkeypatch.setattr(sign_in_dialog._CodeDialog, "ShowModal", show)
    monkeypatch.setattr(sign_in_dialog, "copy_to_clipboard", lambda _url: True)
    monkeypatch.setattr(dialog.login, "url", "https://claude.com/sign-in")
    dialog._on_continue(None)
    getattr(dialog, route)(None)
    [(label, buttons)] = seen
    assert "code" in label.lower()
    assert buttons == ["&OK", "Cancel"]
    assert dialog._code_dialog is None


@pytest.fixture
def code_dialog(app):
    sent = []
    made = sign_in_dialog._CodeDialog(
        None, "&Paste the code from the website here, then press Enter.",
        lambda code: sent.append(code) or True)
    made.sent = sent
    yield made
    made.Destroy()


def test_ok_sends_the_code_and_waits_for_the_answer(code_dialog):
    ended = []
    code_dialog.EndModal = ended.append
    code_dialog.code.SetValue("abc")
    code_dialog._on_ok(None)
    assert code_dialog.sent == ["abc"]
    assert ended == []


def test_a_rejected_code_is_put_before_the_instruction(code_dialog):
    code_dialog.code.SetValue("abc")
    code_dialog.answered("Invalid code & more.")
    label = code_dialog.label.GetLabel()
    assert label.startswith("Invalid code && more. ")
    assert "Paste the code from the website here" in label
    assert code_dialog.code.GetStringSelection() == "abc"


class _OpenCodeDialog:
    def __init__(self):
        self.ended = []
        self.answers = []

    def EndModal(self, code):
        self.ended.append(code)

    def answered(self, reply):
        self.answers.append(reply)


def test_the_sign_in_ending_closes_the_code_dialog_first(dialog, monkeypatch):
    """Its modal loop runs inside the waiting dialog's, so it must end
    first."""
    later = []
    monkeypatch.setattr(sign_in_dialog.wx, "CallAfter",
                        lambda work, *args: later.append(work))
    dialog._code_dialog = open_dialog = _OpenCodeDialog()
    dialog._end(sign_in_dialog.SIGNED_IN)
    assert open_dialog.ended == [wx.ID_OK]
    assert later == [dialog._end_modal]
    assert dialog.outcome == sign_in_dialog.SIGNED_IN


def test_a_reply_superseded_or_after_the_end_is_not_said(dialog, monkeypatch):
    dialog._on_continue(None)
    dialog._code_dialog = open_dialog = _OpenCodeDialog()
    monkeypatch.setattr(dialog.login, "reply", "Login successful.")
    monkeypatch.setattr(dialog.login, "replies", 2)
    dialog._code_answered(1)
    monkeypatch.setattr(dialog.login, "finished", True)
    dialog._code_answered(2)
    assert open_dialog.answers == []
    dialog._code_dialog = None


# One of the system's own programs, such as Windows' Explorer, which owns the
# Alt+Tab switcher.
_SHELL = sorted(foreground.SHELL_PROCESSES)[0]


@pytest.mark.parametrize("process, browser, taken", [
    ("msedge.exe", "msedge.exe", True),
    (_SHELL, "msedge.exe", False),
    ("firefox.exe", "msedge.exe", False),
    # The default browser unknown: anything but the system's own programs.
    ("firefox.exe", "", True),
    (_SHELL, "", False),
    ("", "", False),
])
def test_only_the_default_browser_is_taken_for_the_browser(process, browser,
                                                           taken):
    assert sign_in_dialog.is_browser(process, browser) is taken


@windows_only
def test_the_default_browser_is_named_by_its_executable():
    browser = foreground.default_browser()
    assert browser == "" or browser.endswith(".exe")


@pytest.mark.parametrize("offer_terminal", [True, False])
def test_the_result_dialog_builds(app, offer_terminal):
    dialog = sign_in_dialog._ResultDialog(
        None, "Signed in", "You are signed in.", offer_terminal)
    dialog.Destroy()
