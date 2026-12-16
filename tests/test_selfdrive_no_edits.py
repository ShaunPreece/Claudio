"""No file edits while a drive is under way; everything read-only stays free.

  - THE DRIVER REFUSES AN EDIT ONLY WHILE A RUN EXISTS.
  - THE ENGINE ASKS THROUGH A PreToolUse HOOK, which auto mode cannot skip,
    and a borrowed engine is given the driver's guard.
  - A CLASSIC WIN32 BUTTON IS CLICKED, NOT INVOKED; anything else is left to
    Invoke.
"""

import asyncio

import win32gui

import engine as engines
from helpers import FakeRun
from selfdrive import driver as drivers
from win.selfdrive import uia


def test_an_edit_is_refused_only_during_a_drive():
    driver = drivers.Driver()
    assert driver.tool_refusal("Edit") is None
    driver._run = FakeRun()
    assert "after end_drive" in driver.tool_refusal("Edit")


def test_a_borrowed_engine_gets_the_guard():
    class Engine:
        tool_guard = None

    driver = drivers.Driver()
    borrowed = Engine()
    driver.borrow_engine(borrowed)
    assert borrowed.tool_guard == driver.tool_refusal


def hook(guard, tool):
    engine = engines.Engine.__new__(engines.Engine)
    engine.tool_guard = guard
    return asyncio.run(engine._pre_tool_use({"tool_name": tool}, None, None))


def test_the_hook_denies_with_the_guards_reason():
    out = hook(lambda tool: f"no {tool}", "Write")
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert out["hookSpecificOutput"]["permissionDecisionReason"] == "no Write"


def test_the_hook_says_nothing_when_the_guard_allows_or_is_absent():
    assert hook(lambda _tool: None, "Edit") == {}
    assert hook(None, "Edit") == {}


class Live:
    def __init__(self, hwnd):
        self._hwnd = hwnd

    def native_handle(self):
        return self._hwnd


def test_only_a_win32_button_is_clicked():
    assert uia._click_win32_button(Live(0)) is False
    # A real window that is not a button: the desktop.
    assert uia._click_win32_button(Live(win32gui.GetDesktopWindow())) is False
