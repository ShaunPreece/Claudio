"""What the engine makes of the CLI's answers about its permission mode, its
model and an interrupt. The CLI reports its mode after every change, Claudio's
requests included, and only a change it made for a reason of its own (the
phone, or leaving plan mode) reaches the window. A refusal is reported."""

import asyncio
from collections import deque
from types import SimpleNamespace

import engine as engine_mod
import engine_events as ev
from engine import Engine


def engine_reporting():
    seen = []
    eng = Engine(lambda event: seen.append(event.mode)
                 if isinstance(event, ev.PermissionMode) else None,
                 permission_handler=None)
    return eng, seen


def requested(eng, *modes):
    # What set_permission_mode records with a live client, with nothing sent.
    for mode in modes:
        eng._permission_mode = mode
        eng._mode_requests.append(mode)


def test_echoes_of_a_quick_run_of_changes_are_silent():
    eng, seen = engine_reporting()
    requested(eng, "acceptEdits", "plan", "auto")
    for mode in ("acceptEdits", "plan", "auto"):
        eng._note_cli_mode(mode)
    assert seen == []
    assert eng._mode_requests == deque()


def test_change_from_elsewhere_is_reported_once():
    eng, seen = engine_reporting()
    eng._note_cli_mode("plan")
    eng._note_cli_mode("plan")
    assert seen == ["plan"]
    assert eng._permission_mode == "plan"


def test_a_refused_request_does_not_swallow_a_later_change():
    # The CLI answers a request for auto with manual (auto unavailable): that
    # is reported, and the stale request is dropped rather than left to eat
    # a genuine switch to auto later.
    eng, seen = engine_reporting()
    requested(eng, "auto")
    eng._note_cli_mode("default")
    eng._note_cli_mode("auto")
    assert seen == ["default", "auto"]


def test_a_refusal_puts_the_mode_back_and_is_reported():
    # The CLI refuses bypassPermissions unless the process was launched
    # allowing it. Unread, the window would show a mode the session is not in.
    seen = []
    eng = Engine(seen.append,
                 permission_handler=None)

    class RefusingClient:
        async def set_permission_mode(self, mode):
            raise Exception("Cannot set permission mode to bypassPermissions "
                            "because it is disabled by settings or configuration")

    eng.client = RefusingClient()
    eng._cli_mode = "auto"
    eng._permission_mode = "bypassPermissions"
    eng._mode_requests.append("bypassPermissions")
    asyncio.run(eng._apply_permission_mode("bypassPermissions"))

    assert eng._permission_mode == "auto"
    assert eng._mode_requests == deque()
    refused = seen[0]
    assert isinstance(refused, ev.PermissionModeRefused)
    assert refused.mode == "bypassPermissions"
    assert refused.now == "auto"
    assert "disabled by settings" in refused.reason


def test_a_refusal_overtaken_by_a_later_change_keeps_the_later_one():
    # Two quick Ctrl+P presses from plan: auto is refused, default is taken.
    # The refusal must not put plan back over default.
    seen = []
    eng = Engine(seen.append,
                 permission_handler=None)

    class RefusesAuto:
        async def set_permission_mode(self, mode):
            if mode == "auto":
                raise Exception("Auto mode is disabled by policy")

    eng.client = RefusesAuto()
    eng._cli_mode = "plan"
    requested(eng, "auto", "default")

    async def both():
        await asyncio.gather(eng._apply_permission_mode("auto"),
                             eng._apply_permission_mode("default"))

    asyncio.run(both())
    eng._note_cli_mode("default")

    assert eng._permission_mode == "default"
    assert seen == [ev.PermissionModeRefused(
        "auto", None, "Auto mode is disabled by policy")]


def test_a_second_refusal_goes_back_to_the_last_confirmed_mode():
    seen = []
    eng = Engine(seen.append,
                 permission_handler=None)

    class RefusesAll:
        async def set_permission_mode(self, mode):
            raise Exception("Refused")

    eng.client = RefusesAll()
    eng._cli_mode = "plan"
    requested(eng, "auto", "bypassPermissions")

    async def both():
        await eng._apply_permission_mode("auto")
        await eng._apply_permission_mode("bypassPermissions")

    asyncio.run(both())
    assert eng._permission_mode == "plan"
    assert [e.now for e in seen] == [None, "plan"]


class RefusesModels:
    async def set_model(self, model):
        raise Exception("Unknown model")


def test_a_refused_model_is_put_back():
    seen = []
    eng = Engine(seen.append, permission_handler=None, model="sonnet")
    eng.client = RefusesModels()
    eng._model = "opus"
    asyncio.run(eng._apply_model("opus"))
    assert seen == [ev.ModelRefused("opus", "sonnet", False, "Unknown model")]
    assert eng._model == "sonnet"


def test_a_refused_model_does_not_undo_a_later_choice():
    seen = []
    eng = Engine(seen.append, permission_handler=None, model="sonnet")
    eng.client = RefusesModels()
    eng._model = "haiku"
    asyncio.run(eng._apply_model("opus"))
    assert seen == [ev.ModelRefused("opus", "haiku", True, "Unknown model")]
    assert eng._model == "haiku"


def test_what_is_chosen_while_connecting_is_sent_once_connected(monkeypatch):
    # The CLI has no process to take a change until connect returns.
    seen, sent = [], []
    eng = Engine(seen.append, permission_handler=None, model="sonnet",
                 permission_mode="default")

    class Connecting:
        async def connect(self):
            eng.set_permission_mode("plan")
            eng.set_model("opus")
            eng.set_effort("high")
            assert sent == []
            self._query = SimpleNamespace(
                receive_messages=self._silence, _handle_control_request=None,
                _send_control_request=self._control)

        async def _silence(self):
            await asyncio.sleep(60)
            yield

        async def _control(self, request, _timeout):
            if request["subtype"] == "apply_flag_settings":
                sent.append(request["settings"])
            return {}

        async def get_server_info(self):
            return {"current_permission_mode": "default"}

        async def set_permission_mode(self, mode):
            sent.append(mode)

        async def set_model(self, model):
            sent.append(model)

    monkeypatch.setattr(eng, "_build_options",
                        lambda: SimpleNamespace(cli_path=None))
    monkeypatch.setattr(engine_mod, "ClaudeSDKClient", lambda _o: Connecting())

    async def connect():
        eng.loop = asyncio.get_running_loop()
        await eng._connect()
        eng._reader_task.cancel()

    asyncio.run(connect())
    assert sent == ["plan", "opus", {"effortLevel": "high"}]
    # Before the welcome, which names them; and the mode launched in is not
    # reported as a change.
    assert isinstance(seen[-1], ev.Ready)
    assert not any(isinstance(e, (ev.PermissionMode, ev.Error)) for e in seen)
    assert eng._permission_mode == "plan"


def default_sent(settings_answer):
    """What the CLI is sent when Default is chosen, given its answer to
    get_settings, and what the window is told Default runs."""
    sent = []

    class Query:
        async def _send_control_request(self, request, timeout):
            assert request == {"subtype": "get_settings"}
            if isinstance(settings_answer, Exception):
                raise settings_answer
            return settings_answer

    class Client:
        _query = Query()

        async def set_model(self, model):
            sent.append(model)

    eng = Engine(lambda event: None, permission_handler=None)
    eng.client = Client()

    async def choose_default():
        eng._configured_model = await eng._read_configured_model()
        await eng._apply_model(None)
        await eng._apply_model("sonnet")

    asyncio.run(choose_default())
    assert sent[1] == "sonnet"
    assert sent[0] == eng._configured_model
    return sent[0]


def test_default_is_the_model_the_settings_name(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_MODEL", raising=False)
    assert default_sent({"effective": {"model": "opus[1m]"}}) == "opus[1m]"
    assert default_sent({"effective": {
        "model": "opus", "env": {"ANTHROPIC_MODEL": "haiku"}}}) == "haiku"
    monkeypatch.setenv("ANTHROPIC_MODEL", "fable")
    assert default_sent({"effective": {"model": "opus"}}) == "fable"


def test_default_is_the_accounts_when_the_settings_name_none(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_MODEL", raising=False)
    assert default_sent({"effective": {}}) is None
    assert default_sent({"effective": {"model": "default"}}) is None
    assert default_sent(Exception("Unknown subtype")) is None


def test_a_failed_interrupt_is_reported():
    seen = []
    eng = Engine(seen.append, permission_handler=None)

    class DeafClient:
        async def interrupt(self):
            raise Exception("Control request timeout: interrupt")

    eng.client = DeafClient()
    asyncio.run(eng._apply_interrupt())
    assert seen == [ev.Error(
        "Could not stop Claude: Control request timeout: interrupt")]


def test_the_mode_started_in_is_reported_before_ready(monkeypatch):
    # Settings that disable Auto make the CLI start in Manual. Its status
    # message saying so is read after Ready, so the initialize response's
    # current_permission_mode is what lets the welcome name the right mode.
    import engine as engine_module

    class Client:
        def __init__(self, options):
            pass

        async def connect(self):
            pass

        async def get_server_info(self):
            return {"current_permission_mode": "default", "models": []}

    monkeypatch.setattr(engine_module, "ClaudeSDKClient", Client)
    seen = []
    eng = Engine(seen.append,
                 permission_handler=None, permission_mode="auto")
    monkeypatch.setattr(eng, "_take_elicitations", lambda: None)
    eng._reader_task = object()
    asyncio.run(eng._connect())
    assert ev.PermissionMode("default") in seen
    assert seen.index(ev.PermissionMode("default")) < seen.index(ev.Ready())
