"""The Project Launcher opens projects and does nothing else to them.

Saying so in the launcher's prompt is advice a user can talk Claude out of,
and the launcher's folder is the projects root, so every project sits inside
its working directory. The tools for project work are kept out of the session
itself, where the CLI enforces it.
"""

from types import SimpleNamespace

import pytest

from engine import Engine


pytest.importorskip("wx")

from ui.main_frame import MainFrame


class Models:
    model = "opus"
    effort = None

    def opening_mode(self):
        return "default"


class Remote:
    active = False


class Drive:
    def borrow_engine(self, engine):
        pass


class Usage:
    def engine_replaced(self):
        pass


class Frame:
    """Enough of a MainFrame for its build_engine to run unbound."""

    def __init__(self, launcher):
        self.launcher = launcher
        self.cwd = r"C:\Projects"
        self.models = Models()
        self.remote = Remote()
        self.drive = Drive()
        self.usage = Usage()
        self.voice = None
        self.listen_lock = SimpleNamespace(reset=lambda: None)
        self.engine = None
        self._stream_log = None

    def _on_engine_event(self, event):
        pass

    def _permission_handler(self, name, tool_input, context):
        pass

    def _elicitation_handler(self, request):
        pass

    def _drive_tools(self):
        return {}

    def _log_open(self, sentence):
        pass


def engine_of(launcher, monkeypatch):
    """The Engine a window of that kind builds, started no further than its
    constructor."""
    monkeypatch.setattr(Engine, "start", lambda self: None)
    frame = Frame(launcher)
    MainFrame.build_engine(frame)
    return frame.engine


def test_the_launcher_has_no_built_in_tool_and_only_its_own_mcp(monkeypatch):
    # open_project and list_projects are MCP tools, so they stay; the user's
    # own MCP servers are kept out by strict_mcp_config.
    options = engine_of(True, monkeypatch)._build_options()
    assert options.tools == []
    assert options.strict_mcp_config is True
    assert list(options.mcp_servers) == ["claudio"]


def test_an_ordinary_window_has_every_built_in_tool(monkeypatch):
    options = engine_of(False, monkeypatch)._build_options()
    assert options.tools is None
    assert options.strict_mcp_config is False
