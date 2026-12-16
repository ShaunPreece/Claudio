"""A true modal dialog shown whenever Claude wants to use a tool (run a command,
edit or write a file, etc). This is the safety gate.

The summary (for example, the exact command) is the first line of the details,
so it is what the screen reader announces on open. Deny is the Escape action,
so Escape is always the safe refusal.

A third button, when the caller gives its label, approves for the rest of the
conversation and ends the dialog with ID_ALWAYS.
"""

import difflib
import json

import wx

from ui.text_dialog import TextDialog


ID_ALWAYS = wx.ID_YESTOALL


def _summarise(tool_name, tool_input, plan_text=None):
    """Return (one_line_summary, full_detail_text) for a tool request.

    The one line summary is what the user most needs to hear first. The full
    detail is everything, for arrowing through."""
    ti = tool_input or {}

    if tool_name == "ExitPlanMode":
        # The plan itself is the detail, so it can be read before approving.
        # Without it the approval arrives with nothing to read but a button.
        # The tool input's plan wins; the caller's captured text is the fallback.
        plan = (ti.get("plan") or plan_text or "").strip()
        if not plan:
            plan = ("(No plan text was captured. Approve to let Claude start, or "
                    "Deny to keep planning.)")
        summary = ("Claude has finished planning and is ready to start. Read the "
                   "plan below, then Approve and start to let it proceed, or Keep "
                   "planning to send it back.")
        return summary, plan

    if tool_name in ("Bash", "PowerShell"):
        cmd = ti.get("command", "")
        summary = f"Run command: {cmd}"
        detail = cmd
        desc = ti.get("description")
        if desc:
            detail = f"{cmd}\n\nPurpose: {desc}"
        return summary, detail

    if tool_name == "Write":
        path = ti.get("file_path", "")
        content = ti.get("content", "")
        summary = f"Write file: {path}"
        detail = f"File: {path}\n\nNew contents:\n{content}"
        return summary, detail

    if tool_name == "Edit":
        path = ti.get("file_path", "")
        summary = f"Edit file: {path}"
        old = ti.get("old_string", "")
        new = ti.get("new_string", "")
        old_lines = old.splitlines()
        new_lines = new.splitlines()
        diff = list(difflib.unified_diff(
            old_lines, new_lines,
            fromfile="before", tofile="after",
            lineterm="",
        ))
        if diff:
            diff_text = "\n".join(diff)
        else:
            diff_text = "(no textual difference)"
        detail = f"File: {path}\n\n{diff_text}"
        return summary, detail

    if tool_name in ("Read", "Glob", "Grep"):
        target = ti.get("file_path") or ti.get("path") or ti.get("pattern") or ""
        summary = f"{tool_name}: {target}"
        return summary, json.dumps(ti, indent=2)

    # Generic fallback for any other tool.
    try:
        pretty = json.dumps(ti, indent=2)
    except (TypeError, ValueError):
        pretty = str(ti)
    return f"Use tool: {tool_name}", pretty


class ApprovalDialog(TextDialog):
    def __init__(self, parent, tool_name, tool_input, plan_text=None,
                 always_label=None):
        summary, detail = _summarise(tool_name, tool_input, plan_text)
        text = f"{summary}\n\n{detail}"
        if tool_name == "ExitPlanMode":
            # Denying a plan cancels nothing, it sends Claude back to planning,
            # so the buttons say that.
            super().__init__(
                parent, "Plan ready for approval",
                "Claude has a plan ready for your approval.", "&Plan:",
                text, (640, 440),
                buttons=((wx.ID_OK, "&Approve and start"),
                         (wx.ID_CANCEL, "&Keep planning")),
                wrap=False,
            )
        else:
            buttons = [(wx.ID_OK, "&Approve")]
            if always_label:
                buttons.append((ID_ALWAYS, always_label))
            buttons.append((wx.ID_CANCEL, "&Deny"))
            super().__init__(
                parent, "Approval required",
                # De&tails, not &Details: Alt+D is Deny.
                f"Claude wants to use the {tool_name} tool.", "De&tails:",
                text, (640, 440),
                buttons=tuple(buttons), wrap=False,
            )
