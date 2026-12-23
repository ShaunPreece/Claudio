"""The MCP servers dialog: the CLI's status report as rows and details, and
the dialog built hidden, so nothing is shown and focus does not move.

The report shapes are the CLI's own.
"""

import concurrent.futures

import pytest

import mcp_servers


def server(name, status="connected", tools=(), scope="user", source="user",
           kind="stdio", error=None):
    raw = {"name": name, "status": status, "scope": scope, "source": source,
           "config": {"type": kind},
           "tools": [{"name": t, "description": f"Does {t}."} for t in tools]}
    if error:
        raw["error"] = error
    return raw


REPORT = {"mcpServers": [
    server("claude.ai Gmail", "needs-auth", scope="claudeai", source="claudeai",
           kind="claudeai-proxy"),
    server("hydra", tools=("read_message", "send_message")),
    server("plugin:claude-for-nonprofits:kindora", "failed", scope="dynamic",
           source="plugin", kind="http", error="Connection refused"),
    server("selfdrive", tools=("click",), scope="local", kind="sdk"),
    server("plugin:claude-for-nonprofits:notion", "needs-auth", scope="dynamic",
           source="plugin", kind="http"),
    server("old", "disabled"),
]}


def test_usable_servers_lead_and_those_needing_a_sign_in_share_one_row():
    rows = mcp_servers.rows(mcp_servers.parse(REPORT))
    assert rows.texts == (
        "hydra: connected, 2 tools, from your settings",
        "selfdrive: connected, 1 tool, from Claudio",
        "kindora: failed, from the claude-for-nonprofits plugin",
        "old: off, from your settings",
        "2 more need signing in",
    )
    assert rows.sign_in_index == 4 and rows.server_at(4) is None


def test_details_say_why_and_list_the_tools():
    servers = {s.name: s for s in mcp_servers.parse(REPORT)}
    failed = mcp_servers.details(servers["plugin:claude-for-nonprofits:kindora"])
    assert "Error: Connection refused" in failed
    hydra = mcp_servers.details(servers["hydra"])
    assert hydra.endswith("Tools:\nread_message: Does read_message.\n"
                          "send_message: Does send_message.")
    waiting = mcp_servers.rows(list(servers.values())).waiting
    assert mcp_servers.sign_in_details(waiting).endswith(
        "Gmail, a claude.ai connector\nnotion, the claude-for-nonprofits plugin")


def test_claudios_own_servers_and_unsigned_ones_cannot_be_switched():
    servers = {s.name: s for s in mcp_servers.parse(REPORT)}
    assert servers["hydra"].switchable
    assert not servers["selfdrive"].switchable
    assert not servers["claude.ai Gmail"].switchable
    assert not servers["old"].is_on


def test_only_servers_from_the_users_own_config_can_be_removed():
    servers = {s.name: s for s in mcp_servers.parse(REPORT)}
    assert servers["hydra"].removable and servers["old"].removable
    assert not servers["selfdrive"].removable
    assert not servers["claude.ai Gmail"].removable
    assert not servers["plugin:claude-for-nonprofits:kindora"].removable


def test_a_removed_server_says_it_lasts_until_the_conversation_ends():
    servers = mcp_servers.parse(REPORT)
    rows = mcp_servers.rows(servers, {"hydra", "not listed"})
    assert rows.removed == {"hydra"}
    assert rows.texts[0] == (
        "hydra: removed, usable until this conversation ends")
    hydra = rows.server_at(0)
    assert "a new conversation will not have it" in mcp_servers.details(
        hydra, removed=True)
    assert mcp_servers.remove_question(hydra) == (
        "Remove hydra from your settings, for all your projects? Every "
        "project loses it, not only this one. This conversation can still "
        "use it until it ends.")


def test_outcomes():
    assert mcp_servers.outcome("toggle", "hydra", enabled=False) == (
        "hydra is off for this project, until you switch it on again.")
    assert mcp_servers.outcome("toggle", "hydra", enabled=True,
                               error="Timed out.") == (
        "Could not switch hydra on. Timed out.")


# ---- the dialog -------------------------------------------------------------

wx = pytest.importorskip("wx")


class Asked(list):
    """What the dialog asked for, in order, each handed a future: `settle`
    answers the oldest unanswered one of a kind and lets the answer
    arrive."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.futures = []

    def ask(self, *what):
        self.append(what)
        future = concurrent.futures.Future()
        self.futures.append((what, future))
        return future

    def settle(self, kind, result=None, error=None):
        future = next(f for what, f in self.futures
                      if what[0] == kind and not f.done())
        if error is not None:
            future.set_exception(Exception(error))
        else:
            future.set_result(result)
        self.app.ProcessPendingEvents()


class Choose:
    """A dialog stand-in answered at once: Yes, or the `index`th choice."""

    index = 0

    def __init__(self, *_args, **_kwargs):
        pass

    def SetYesNoLabels(self, *_labels):
        pass

    def ShowModal(self):
        return wx.ID_YES if self.index is None else wx.ID_OK

    def GetSelection(self):
        return self.index

    def Destroy(self):
        pass


# `no_focus` is taken for its effect: a usefixtures mark on a fixture does
# nothing.
@pytest.fixture
def dialog(app, no_focus):
    from ui.mcp_dialog import McpDialog
    asked = Asked(app)
    removed = set()
    dlg = McpDialog(None, REPORT,
                    ask_status=lambda: asked.ask("status"),
                    toggle=lambda name, on: asked.ask("toggle", name, on),
                    reconnect=lambda name: asked.ask("reconnect", name),
                    add=lambda name, args: asked.ask("add", name),
                    remove=lambda name, scope: asked.ask("remove", name, scope),
                    removed=lambda: removed,
                    sign_in=lambda name: asked.ask("sign_in", name))
    dlg.asked = asked
    dlg.removed_names = removed
    yield dlg
    dlg.Destroy()


def select(dlg, index):
    dlg.list.SetSelection(index)
    dlg._show_selected()


def added(dialog, switched_error=None):
    """Answer the add in flight, then its switching on."""
    switching_on = concurrent.futures.Future()
    dialog.asked.settle("add", switching_on)
    if switched_error:
        switching_on.set_exception(Exception(switched_error))
    else:
        switching_on.set_result(None)
    dialog.asked.app.ProcessPendingEvents()


def test_the_buttons_follow_the_selected_server(dialog):
    select(dialog, 0)
    assert dialog._why_not("toggle") is None
    assert dialog.toggle_button.GetLabel() == "Switch &off"
    select(dialog, 1)
    assert dialog._why_not("toggle")
    assert dialog._why_not("reconnect")
    select(dialog, 3)
    assert dialog.toggle_button.GetLabel() == "Switch &on"
    select(dialog, 4)
    assert dialog._why_not("toggle")
    assert dialog.details.GetValue().startswith(mcp_servers.SIGN_IN_HELP)


def test_switching_off_waits_for_its_answer_then_asks_again(dialog):
    select(dialog, 0)
    dialog._on_toggle()
    assert dialog.asked == [("toggle", "hydra", False)]
    assert dialog._why_not("toggle")
    dialog._on_toggle()
    assert len(dialog.asked) == 1
    dialog.asked.settle("toggle")
    assert dialog.asked[-1] == ("status",)
    assert dialog._why_not("toggle") is None


def test_a_new_report_rewrites_rows_and_keeps_the_selection(dialog):
    select(dialog, 0)
    switched = {"mcpServers": [
        dict(s, status="disabled", tools=[]) if s["name"] == "hydra" else s
        for s in REPORT["mcpServers"]]}
    dialog._ask_status()
    dialog.asked.settle("status", switched)
    assert dialog.selected().name == "hydra"
    assert dialog.list.GetString(dialog.list.GetSelection()) == (
        "hydra: off, from your settings")
    assert dialog.toggle_button.GetLabel() == "Switch &on"


def test_a_removed_server_can_no_longer_be_changed(dialog, monkeypatch):
    monkeypatch.setattr(Choose, "index", None)
    monkeypatch.setattr(wx, "MessageDialog", Choose)
    select(dialog, 0)
    assert dialog._why_not("remove") is None
    dialog._on_remove()
    assert dialog.asked[-1] == ("remove", "hydra", "user")
    dialog.removed_names.add("hydra")
    dialog.asked.settle("remove")
    assert dialog.list.GetString(0) == (
        "hydra: removed, usable until this conversation ends")
    for action in ("toggle", "reconnect", "remove"):
        assert "is removed" in dialog._why_not(action)
    assert dialog._why_not("add") is None


def test_claudios_own_servers_cannot_be_removed(dialog):
    select(dialog, 1)
    assert "part of Claudio" in dialog._why_not("remove")


def test_a_button_that_cannot_act_stays_enabled_and_says_why(dialog,
                                                             monkeypatch):
    said = []
    monkeypatch.setattr(dialog, "_say", lambda text, hold=False:
                        said.append(text))
    select(dialog, 1)
    assert dialog.remove_button.IsEnabled()
    dialog._on_remove()
    assert dialog.asked == [] or dialog.asked[-1][0] != "remove"
    assert "part of Claudio" in said[-1]


def test_a_reconnect_is_said_once_the_report_shows_how_it_ended(dialog):
    select(dialog, 0)
    dialog._on_reconnect()
    dialog.asked.settle("reconnect")
    assert dialog._report_on == "hydra" and dialog.asked[-1] == ("status",)
    dialog.asked.settle("status", REPORT)
    assert dialog._report_on is None


def test_an_added_server_is_selected_once_it_has_been_switched_on(dialog):
    dialog._add_in_turn([("probe", ["add", "probe"])])
    switching_on = concurrent.futures.Future()
    dialog.asked.settle("add", switching_on)
    assert dialog._adding == "probe" and dialog._changing is None
    switching_on.set_result(None)
    dialog.asked.app.ProcessPendingEvents()
    assert dialog._adding is None and dialog.asked[-1] == ("status",)
    with_probe = {"mcpServers": REPORT["mcpServers"] + [
        server("probe", tools=("ping",), scope="local")]}
    dialog.asked.settle("status", with_probe)
    assert dialog.selected().name == "probe"
    assert dialog._report_on is None


def test_an_add_that_cannot_switch_on_says_so(dialog, monkeypatch):
    said = []
    monkeypatch.setattr(dialog, "_say", lambda text, hold=False: said.append(text))
    dialog._add_in_turn([("probe", ["add", "probe"])])
    added(dialog, switched_error="Server not found")
    assert said[-1] == "Added probe, but could not switch it on. Server not found"
    assert dialog._report_on is None and dialog.asked[-1] == ("status",)


def test_a_failed_add_leaves_nothing_waiting(dialog):
    dialog._add_in_turn([("probe", ["add", "probe"])])
    dialog.asked.settle(
        "add", error="MCP server probe already exists in local config")
    assert dialog._adding is None and dialog._report_on is None
    assert dialog._why_not("add") is None


def test_pasted_servers_are_added_one_after_another(dialog):
    dialog._add_in_turn([("a", ["add", "a"]), ("b", ["add", "b"])])
    assert dialog.asked[-1] == ("add", "a")
    assert dialog._why_not("add")
    switching_on = concurrent.futures.Future()
    dialog.asked.settle("add", switching_on)
    assert dialog._why_not("add")
    switching_on.set_result(None)
    dialog.asked.app.ProcessPendingEvents()
    assert dialog.asked[-1] == ("add", "b") and dialog._report_on is None
    added(dialog)
    assert dialog.asked[-1] == ("status",) and dialog._report_on == "b"
    assert dialog._why_not("add") is None


def test_a_failed_add_goes_on_to_the_next_then_refreshes_the_list(dialog):
    dialog._add_in_turn([("a", ["add", "a"]), ("b", ["add", "b"])])
    dialog.asked.settle("add", error="exists")
    assert dialog.asked[-1] == ("add", "b")
    dialog.asked.settle("add", error="exists")
    assert dialog.asked[-1] == ("status",) and dialog._why_not("add") is None


@pytest.mark.usefixtures("no_focus")
def test_an_answer_after_the_dialog_closes_is_dropped(app):
    from ui.mcp_dialog import McpDialog
    asked = Asked(app)
    dlg = McpDialog(None, REPORT, ask_status=lambda: asked.ask("status"),
                    toggle=None, reconnect=None, add=None, remove=None,
                    removed=set, sign_in=None)
    applied = []
    dlg._apply_report = applied.append
    dlg._ask_status()
    dlg.Destroy()
    # The window is deleted at idle time: until then the answer would still
    # find it, and the owner check would go untested.
    app.Yield(True)
    asked.settle("status", REPORT)
    assert applied == []


NOTION = "plugin:claude-for-nonprofits:notion"


def test_sign_in_opens_the_page_and_says_so_once_the_server_connects(
        dialog, monkeypatch):
    opened = []
    monkeypatch.setattr("ui.browser.webbrowser.open",
                        lambda url: opened.append(url) or True)
    monkeypatch.setattr(dialog, "IsActive", lambda: False)
    # The second of the two waiting, Gmail then notion, is chosen.
    monkeypatch.setattr("ui.mcp_dialog.choice_dialog.choose",
                        lambda *args: 1)
    assert dialog._why_not("sign_in") is None
    dialog._on_sign_in()
    assert dialog.asked[-1] == ("sign_in", NOTION)
    dialog.asked.settle("sign_in", {"authUrl": "https://n/authorize",
                                    "requiresUserAction": True})
    assert opened == ["https://n/authorize"]
    assert dialog._signing == NOTION and dialog.asked[-1] == ("status",)
    dialog.asked.settle("status", REPORT)
    assert dialog._signing == NOTION and dialog._poll is not None
    signed = {"mcpServers": [s for s in REPORT["mcpServers"]
                             if s["name"] != NOTION] + [
        server(NOTION, tools=("search",), scope="dynamic", source="plugin",
               kind="http")]}
    dialog._ask_status()
    dialog.asked.settle("status", signed)
    assert dialog._signing is None
    # Said when the dialog is in front again, not into the browser.
    assert dialog._held == ("Signed in. notion: connected, 1 tool, from the "
                            "claude-for-nonprofits plugin")


def test_a_failed_report_is_said_once_and_asked_for_again(dialog, monkeypatch):
    monkeypatch.setattr(dialog, "IsActive", lambda: False)
    dialog._signing, dialog._signing_until = NOTION, float("inf")
    for _ in range(2):
        dialog._stop_polling()
        dialog._ask_status()
        dialog.asked.settle("status", error="No answer.")
        # Asked again, or a finished sign-in would never be said.
        assert dialog._poll is not None
    # Held while the browser is in front.
    assert dialog._held == "Could not get the servers. No answer."
    dialog._held = ""
    dialog._ask_status()
    dialog.asked.settle("status", error="No answer.")
    assert dialog._held == ""


def test_a_sign_in_given_up_on_stops_the_asking(dialog, monkeypatch):
    dialog._signing, dialog._signing_until = NOTION, 0.0
    dialog._stop_polling()
    dialog._status_failed("No answer.")
    assert dialog._signing is None


def test_with_no_browser_the_sign_in_address_goes_on_the_clipboard(
        dialog, monkeypatch):
    said, copied = [], []
    monkeypatch.setattr("ui.browser.webbrowser.open", lambda url: False)
    monkeypatch.setattr("ui.mcp_dialog.copy_to_clipboard",
                        lambda text: copied.append(text) or True)
    monkeypatch.setattr(dialog, "_say", lambda text, hold=False: said.append(text))
    dialog._signing_in(NOTION, {"authUrl": "https://n/authorize",
                                "requiresUserAction": True})
    assert copied == ["https://n/authorize"]
    assert said == [("Could not open a browser. The sign-in address is on the "
                     "clipboard: paste it into your browser.")]


def test_a_refused_sign_in_says_where_to_go_instead(dialog, monkeypatch):
    said = []
    monkeypatch.setattr(dialog, "_say", lambda text, hold=False: said.append(text))
    # The second of the two waiting is chosen.
    monkeypatch.setattr("ui.mcp_dialog.choice_dialog.choose",
                        lambda *args: 1)
    dialog._on_sign_in()
    dialog.asked.settle("sign_in", error=(
        "It is Anthropic-hosted. Connect it via Settings → Connectors "
        "on claude.ai (requires `claude login`)."))
    assert dialog._signing is None
    assert said[-1] == ("Could not sign in to notion. It is Anthropic-hosted. "
                        "Connect it via Settings, Connectors on claude.ai "
                        "(requires claude login).")


@pytest.mark.parametrize("name, scope, status, action, said", [
    ("claude.ai Gmail", "", "connected", "remove", "removed at claude.ai"),
    ("plugin:pack:granola", "", "connected", "remove", "comes with a plugin"),
    ("notion", "user", "needs-auth", "toggle", "Press Sign in"),
    ("notion", "user", "pending", "reconnect",
     "notion is connecting. Only a connected or failed"),
    ("notion", "user", "disabled", "reconnect", "notion is off."),
    ("notion", "user", "needs-auth", "reconnect",
     "notion needs signing in."),
])
def test_each_refusal_says_what_to_do_instead(name, scope, status, action,
                                              said):
    server = mcp_servers.Server(name=name, status=status, source="",
                                builtin=False, scope=scope)
    assert said in mcp_servers.why_not(action, server)


def test_nothing_is_refused_while_it_can_be_done():
    server = mcp_servers.Server(name="hydra", status="connected", source="",
                                builtin=False, scope="user")
    for action in ("toggle", "reconnect", "remove", "add"):
        assert mcp_servers.why_not(action, server) is None
    assert mcp_servers.why_not("sign_in", None, waiting=1) is None
    assert mcp_servers.why_not("remove", None) == (
        "Choose a server in the list first.")
