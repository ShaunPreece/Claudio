"""The sign-in dialogs: what each stage shows, in what order, and labels.

Built hidden with no event loop running, and the login's `start` and the
browser watcher replaced, so nothing opens, no browser starts, and no window of
the user's is mistaken for one.
"""

from types import SimpleNamespace

import pytest


wx = pytest.importorskip("wx")

pytestmark = pytest.mark.usefixtures("no_focus")

import foreground  # noqa: E402
from helpers import heard_name, tab_stops, windows_only  # noqa: E402
from ui import sign_in, sign_in_dialog  # noqa: E402


@pytest.fixture
def opening():
    return sign_in_dialog.Opening("You are not signed in.", "&Later")


@pytest.fixture
def dialog(app, monkeypatch, opening):
    made = sign_in_dialog._WaitingDialog(None, opening)
    made.started = []
    monkeypatch.setattr(made.login, "start",
                        lambda: made.started.append(True))
    # The watcher takes whatever window is in front for the browser, which in
    # a test run is the window the user is typing in, and a later Continue
    # raises it and moves focus into it.
    monkeypatch.setattr(made, "_watch_for_browser", lambda *_args: None)
    monkeypatch.setattr(sign_in_dialog.foreground, "default_browser",
                        lambda: "msedge.exe")
    monkeypatch.setattr(sign_in_dialog.foreground, "windows_of",
                        lambda _exe: {})
    # The real grant would let any window of the run take the user's front.
    made.granted = []
    monkeypatch.setattr(sign_in_dialog.foreground, "let_any_take_front",
                        lambda: made.granted.append(True))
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
    assert dialog.started == dialog.granted == []
    dialog._on_continue(None)
    dialog._on_continue(None)
    assert dialog.started == [True]
    # Claude Code runs hidden, so the browser may take the front only by
    # Claudio's grant, given while Claudio is in front.
    assert dialog.granted == [True]


def test_after_continue_the_two_kinds_of_help(dialog):
    dialog._on_continue(None)
    # Continue keeps focus as the status a returning user hears first.
    assert tab_stops(dialog) == [dialog.continue_btn, dialog.code_btn,
                                 dialog.no_browser_btn, dialog.cancel_btn]
    assert dialog.cancel_btn.GetLabel() == "Cancel"


def _text(dialog):
    return " ".join(" ".join(w.GetLabel() for w in dialog.GetChildren()
                             if isinstance(w, wx.StaticText)).split())


_KEEPING = sign_in.account_opening(
    {"loggedIn": True, "email": "a@b.c", "subscriptionType": "pro"})


@pytest.mark.parametrize("opening", [_KEEPING])
def test_a_working_account_is_a_question_answered_by_keep(dialog):
    assert dialog.GetTitle() == "Your Claude account"
    assert tab_stops(dialog) == [dialog.cancel_btn, dialog.continue_btn,
                                 dialog.terminal_btn]
    assert dialog.cancel_btn.GetLabel() == "&Keep this account"
    assert dialog.GetDefaultItem() == dialog.cancel_btn
    # Only what the question needs: no plans, codes or approving.
    assert _text(dialog) == " ".join(_KEEPING.intro.split())


@pytest.mark.parametrize("opening", [_KEEPING])
def test_switching_account_becomes_the_same_wait_as_signing_in(dialog):
    dialog._on_continue(None)
    assert dialog.started == [True]
    assert dialog.GetTitle() == "Sign in to Claude"
    assert tab_stops(dialog) == [dialog.continue_btn, dialog.code_btn,
                                 dialog.no_browser_btn, dialog.cancel_btn]
    assert dialog.GetDefaultItem() == dialog.continue_btn
    assert dialog.cancel_btn.GetLabel() == "Cancel"
    assert "keep using" not in _text(dialog)
    assert sign_in_dialog._HELP in _text(dialog)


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


@pytest.mark.parametrize("now, arrived", [
    ({1: "Inbox - Edge"}, None),
    ({1: "Inbox - Edge", 2: "Sign in - Edge"}, 2),
    ({1: "Sign in - Edge"}, 1),
    ({}, None),
])
def test_the_page_arrives_in_a_new_or_retitled_window(now, arrived):
    assert sign_in_dialog.page_window({1: "Inbox - Edge"}, now) == arrived


@pytest.fixture
def unseen(dialog, monkeypatch):
    """The login begun, with its link printed, and the page never seen in a
    browser: the code dialog records its instruction instead of opening."""
    dialog._on_continue(None)
    monkeypatch.setattr(dialog.login, "url", "https://claude.com/sign-in")
    asked = []
    monkeypatch.setattr(dialog, "_ask_for_code", asked.append)
    dialog.asked = asked
    return dialog


def test_an_unseen_page_is_opened_and_continue_asks_for_the_code(unseen,
                                                                 monkeypatch):
    opened = []
    monkeypatch.setattr(sign_in_dialog, "open_in_browser",
                        lambda url: opened.append(url) or True)
    unseen._open_page_ourselves()
    assert opened == ["https://claude.com/sign-in"]
    assert "press here to paste it" in unseen.continue_btn.GetLabel()
    unseen._on_continue(None)
    [instruction] = unseen.asked
    assert "code" in instruction.lower()


def test_no_browser_at_all_makes_continue_copy_the_link(unseen, monkeypatch):
    copied = []
    monkeypatch.setattr(sign_in_dialog, "open_in_browser", lambda _url: False)
    monkeypatch.setattr(sign_in_dialog, "copy_to_clipboard",
                        lambda url: copied.append(url) or True)
    unseen._open_page_ourselves()
    assert "copy the sign-in link" in unseen.continue_btn.GetLabel()
    unseen._on_continue(None)
    assert copied == ["https://claude.com/sign-in"]
    [instruction] = unseen.asked
    assert "clipboard" in instruction


def test_the_page_is_not_opened_over_a_code_dialog(unseen, monkeypatch):
    opened = []
    monkeypatch.setattr(sign_in_dialog, "open_in_browser", opened.append)
    unseen._code_dialog = _OpenCodeDialog()
    unseen._open_page_ourselves()
    unseen._code_dialog = None
    assert opened == []
    assert unseen.continue_btn.GetLabel() == sign_in_dialog._WAITING


def test_the_paid_plan_is_said_before_continue(dialog):
    assert "free Claude account cannot sign in" in _text(dialog)


@pytest.fixture
def watch(dialog, monkeypatch):
    """The real watcher, run in line with no waits, nothing ever in front,
    and what it does at the end recorded instead of done."""
    monkeypatch.setattr(sign_in_dialog, "_ARRIVAL_GRACE", 0)
    monkeypatch.setattr(sign_in_dialog, "_BROWSER_POLL", 0)
    monkeypatch.setattr(sign_in_dialog.foreground, "front_window",
                        lambda: None)
    monkeypatch.setattr(sign_in_dialog.foreground, "window_title",
                        lambda _handle: "")
    done = []
    monkeypatch.setattr(dialog, "_bring_page_forward",
                        lambda handle: done.append(("forward", handle)))
    monkeypatch.setattr(sign_in_dialog.wx, "CallAfter",
                        lambda work, *args: done.append(("open", work)))

    def run(before, now, waits=0):
        monkeypatch.setattr(sign_in_dialog, "_RUNNING_WAIT", waits)
        monkeypatch.setattr(sign_in_dialog, "_COLD_WAIT", waits)
        monkeypatch.setattr(sign_in_dialog.foreground, "windows_of",
                            lambda _exe: now)
        type(dialog)._watch_for_browser(dialog, "msedge.exe", before)
        return done

    return run


def test_a_page_behind_is_brought_forward(dialog, watch):
    assert watch({1: "Inbox"}, {1: "Sign in"}) == [("forward", 1)]


def test_a_page_that_never_arrives_is_opened_by_claudio(dialog, watch):
    assert watch({1: "Inbox"}, {1: "Inbox"}) == [
        ("open", dialog._open_page_ourselves)]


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


def test_how_the_window_ended_is_logged_without_any_login(app, monkeypatch):
    """A log with no login output in it still says Continue was never
    pressed."""
    logged = []
    monkeypatch.setattr(sign_in_dialog.login, "log", logged.append)

    def show(waiting):
        waiting.outcome = sign_in_dialog.CANCELLED
        return wx.ID_CANCEL

    monkeypatch.setattr(sign_in_dialog._WaitingDialog, "ShowModal", show)
    assert sign_in_dialog.sign_in(None, opening=_KEEPING) == (
        sign_in_dialog.CANCELLED, None)
    assert logged == ["sign-in window opened (Keep this account)",
                      "outcome: cancelled"]


@pytest.mark.parametrize("offer_terminal", [True, False])
def test_the_result_dialog_builds(app, offer_terminal):
    dialog = sign_in_dialog._ResultDialog(
        None, "Signed in", "You are signed in.", offer_terminal)
    dialog.Destroy()


def test_the_command_given_twice_opens_one_window(monkeypatch):
    """The account check takes seconds, and the second answer would arrive
    inside the first window's modal loop."""
    probes, opened, said = [], [], []
    monkeypatch.setattr(sign_in.claude_health, "check",
                        lambda _parent, _when, then: probes.append(then))
    command = sign_in.SignIn(SimpleNamespace(
        set_status=lambda _text: None, show_state=lambda: None, cwd=None,
        engine=None, conversation_in_progress=lambda: False,
        transcript=SimpleNamespace(announce=said.append,
                                   focus_input=lambda: None)))

    def window(*_args, **_options):
        opened.append(True)
        # Again from inside the window's modal loop.
        command.on_login_account()
        return sign_in_dialog.CANCELLED, None, ""

    monkeypatch.setattr(sign_in, "sign_in", window)
    command.on_login_account()
    command.on_login_account()
    assert len(probes) == len(said) == 1
    probes[0](None)
    assert opened == [True] and len(probes) == 1
    command.on_login_account()
    assert len(probes) == 2
