"""Switching on a server that was added a moment ago waits for the session
to see it.

A running session reads a server `claude mcp add` has just written only after
a second or two, and until then switching it on fails with "Server not found"
(DevTools/mcp_add_probe.py --timing).
"""

import asyncio
import threading

import pytest

import engine as engine_module


class Client:
    def __init__(self, misses):
        self.misses = misses
        self.calls = 0

    async def toggle_mcp_server(self, name, enabled):
        self.calls += 1
        if self.calls <= self.misses:
            raise Exception(f"Server not found: {name}")


@pytest.fixture
def run(monkeypatch):
    monkeypatch.setattr(engine_module, "MCP_ADDED_RETRY_S", 0.01)
    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()

    def toggle(misses, just_added):
        """The switch-on's error, or None, and how often it was tried."""
        eng = engine_module.Engine.__new__(engine_module.Engine)
        eng.loop, eng.client = loop, Client(misses)
        eng._requests = set()
        eng._log_event = lambda *a, **k: None
        answer = eng.toggle_mcp_server("probe", True, just_added=just_added)
        error = answer.exception(5)
        return (str(error) if error else None), eng.client.calls
    yield toggle
    loop.call_soon_threadsafe(loop.stop)
    thread.join(5)


def test_a_just_added_server_is_switched_on_once_the_session_sees_it(run):
    error, calls = run(misses=2, just_added=True)
    assert error is None and calls == 3


def test_an_ordinary_switch_on_does_not_retry(run):
    # A server not found then really is gone, such as one already removed.
    error, calls = run(misses=2, just_added=False)
    assert error == "Server not found: probe" and calls == 1
