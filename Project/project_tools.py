"""The tools that let Claude open a project in a window of its own, which is how a
project is started from the phone: the phone talks to the launcher, and the
launcher opens the project with Remote Control on, so it appears in the phone's
Code list beside it.

A window of its own rather than moving the session: a project's settings, MCP
servers and hooks load only for the folder a session starts in, its history
belongs in that project's Resume list, and each project gets its own
conversation and folder lock.
"""

import asyncio
import os
from typing import Annotated

from claude_agent_sdk import create_sdk_mcp_server, tool

import peers
import remote_names
import settings
from launcher import launch_new_instance
from locks import FolderLock
from system_names import COMPUTER
from tool_result import tool_result


SERVER_NAME = "claudio"

# Sent by the launcher itself once Remote Control is on, so a conversation
# opened on the phone starts with the list. See `RemoteControl.on_answer`.
LAUNCHER_OPENING = "Show me my projects."

# Appended to the launcher's system prompt. The session has only the two tools
# below: no built-in tools and none of the user's MCP servers (see
# `MainFrame.build_engine`), because its folder is the projects ROOT, so every
# project is inside its working directory, and work done here loads none of a
# project's settings, MCP servers or hooks and is filed under the root rather
# than in that project's Resume list.
LAUNCHER_PROMPT = (
    "\n\nPROJECT LAUNCHER\n"
    "This window is Claudio's Project Launcher, reached from the Claude phone "
    "app. Its one job is opening projects, each in a window of its own. It "
    "does nothing else, and its only tools are list_projects and "
    "open_project.\n"
    "- When a message names a project to open, call open_project, then tell "
    "the user to switch to the name it gives in the Code list. A project "
    f"already open on the {COMPUTER} is not opened again: open_project switches "
    "Remote Control on in that window instead, and the user carries on its "
    "conversation there.\n"
    "- Every other message, whatever it asks, is answered by calling "
    "list_projects and replying with the projects as a bulleted list, one "
    "per line, then: \"Say open and a project name, such as open Hydra.\" "
    "Add nothing else: no answers, no chat, no explanation of why.\n"
    "- Keep replies short: they are read on a phone."
)


def project_names(root):
    """The projects under `root`: its subfolders, hidden ones left out, as the
    Projects menu lists them."""
    try:
        return sorted(
            (n for n in os.listdir(root)
             if os.path.isdir(os.path.join(root, n)) and not n.startswith(".")),
            key=str.lower,
        )
    except OSError:
        return []


def find_project(name, names):
    """The one project `name` means, or None with the candidates it could mean.

    Exact first, ignoring case; then a unique name that starts with it; then a
    unique name that contains it. A spoken request rarely matches a folder name
    exactly ("open hydra" for "Hydra", "open caster" for "Access Caster")."""
    wanted = name.strip().lower()
    if not wanted:
        return None, []
    for candidate in names:
        if candidate.lower() == wanted:
            return candidate, []
    for test in (str.startswith, str.__contains__):
        hits = [c for c in names if test(c.lower(), wanted)]
        if len(hits) == 1:
            return hits[0], []
        if hits:
            return None, hits
    return None, []


def projects_root():
    """The projects folder, or None if it is unset or gone."""
    root = settings.PROJECTS_ROOT.get()
    return root if root and os.path.isdir(root) else None


_NO_ROOT = ("No projects folder is set in Claudio, so there is nothing to "
            f"list. It is set from the Projects menu on the {COMPUTER}.")


def build_tools(remote_active, on_open=None):
    """`remote_active` answers whether the calling window has Remote Control
    on. A project opened from such a window gets it too, so a request from the
    phone produces a window the phone can reach. `on_open(sentence)`, on the
    engine's thread, hears what became of each request to open a project, for
    the launcher's status dialog."""

    def outcome(result, sentence):
        if on_open is not None:
            on_open(sentence)
        return result

    @tool(
        "list_projects",
        "List the projects Claudio can open: the folders in the user's "
        "projects folder.",
        {},
    )
    async def list_projects(_args):
        root = projects_root()
        if not root:
            return tool_result(_NO_ROOT, is_error=True)
        names = project_names(root)
        if not names:
            return tool_result(f"The projects folder, {root}, has no projects in it.")
        return tool_result("Projects:\n" + "\n".join(f"- {n}" for n in names))

    @tool(
        "open_project",
        f"Open one of the user's projects in its own Claudio window on this {COMPUTER}, "
        "with its own conversation. Use it when the user asks to open, start "
        "or work on a project. If this window has Remote Control on, the new "
        "one does too and appears in the Claude app's Code list under the "
        "name this tool gives, where the user carries on with it.",
        {
            "name": Annotated[
                str,
                "The project's folder name, as list_projects gives it. Close "
                "is fine: a unique partial match is accepted.",
            ],
        },
    )
    async def open_project(args):
        asked = (args.get("name") or "").strip()
        root = projects_root()
        if not root:
            return outcome(tool_result(_NO_ROOT, is_error=True),
                           f"{asked}: not opened, no projects folder is set.")
        names = project_names(root)
        match, candidates = find_project(asked, names)
        if match is None:
            if candidates:
                return outcome(
                    tool_result("That could mean " + ", ".join(candidates)
                                + ". Ask the user which one.", is_error=True),
                    f"{asked}: not opened, it could mean "
                    + ", ".join(candidates) + ".")
            return outcome(
                tool_result("There is no project by that name. The projects "
                            "are: " + (", ".join(names) or "none") + ".",
                            is_error=True),
                f"{asked}: not opened, there is no project by that name.")
        path = os.path.join(root, match)
        remote = bool(remote_active())
        # A window already on the folder would meet the new one with a "Folder
        # already open" dialog on the PC, where nobody may be to answer it.
        probe = FolderLock(path)
        if not probe.acquire():
            if remote:
                result, sentence = await asyncio.to_thread(
                    _reach_open_window, match, path, probe.holder_pid())
                return outcome(result, sentence)
            return outcome(
                tool_result(f"{match} is already open in a Claudio window on "
                            f"this {COMPUTER}.", is_error=True),
                f"{match}: not opened, it is already open on this {COMPUTER}.")
        probe.release()
        await asyncio.to_thread(launch_new_instance, path, remote)
        if remote:
            return outcome(tool_result(
                f"Opening {match} in its own window with Remote Control on. "
                "It takes a few seconds to start, then appears in the Code "
                f"list as {remote_names.project_name(match)}. Tell the user "
                "to switch to it there; this conversation is only the "
                "launcher."), f"{match}: opened, with Remote Control on.")
        return outcome(tool_result(f"Opening {match} in its own window."),
                       f"{match}: opened.")

    return [list_projects, open_project]


def _reach_open_window(match, path, holder):
    """The tool's answer for a project already open on the PC, asked for from
    the phone, with its sentence for the launcher's log: that window switches
    Remote Control on, so its conversation carries on there."""
    answer = (peers.turn_on_remote(int(holder), path)
              if holder and holder.isdigit() else None)
    if answer and answer.get("on"):
        return tool_result(
            f"{match} was already open in a Claudio window on this {COMPUTER}, so it "
            "was not opened again. Remote Control is now on in that window, "
            f"and it is in the Code list as {answer.get('name')}. Tell the "
            "user to switch to it there to carry on that conversation; this "
            "conversation is only the launcher."), (
            f"{match}: already open on this {COMPUTER}, so Remote Control was "
            "switched on in that window.")
    reason = (answer or {}).get("reason") or "That window did not answer."
    return tool_result(
        f"{match} is already open in a Claudio window on this {COMPUTER}, and Remote "
        f"Control could not be switched on there. {reason} It has to be done "
        f"at the {COMPUTER}.", is_error=True), (
        f"{match}: already open on this {COMPUTER}, and Remote Control could not be "
        f"switched on there. {reason}")


def build_server(remote_active, on_open=None):
    return create_sdk_mcp_server(name=SERVER_NAME,
                                 tools=build_tools(remote_active, on_open))
