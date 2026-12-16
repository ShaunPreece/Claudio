"""The points a rewind can go back to, which are the user's own prompts, and
the words for what a rewind would do and did. No wx.

A rewind goes back to before one of those prompts, for the conversation,
Claude's file changes, or both.

The CLI backs up a file before Claude's file tools change it, and the
rewind_files control request puts every file back as it was when a given
prompt was sent, keyed by that prompt's uuid. Its dry run lists the files
and counts the lines without touching anything. Changes made any other way,
by a shell command for example, are not tracked and not undone. Checkpoints
survive a resume: a resumed conversation can go back past the resume.

The conversation goes back by resuming it cut just before the prompt (see
`Engine(resume_at=...)`). The CLI writes nothing for the cut itself, so a
rewind followed by no new prompt leaves the saved conversation whole.
"""

import os

from spoken import count_of
from voice import prompt as voice_prompt


# What a rewind puts back.
FILES = "files"
CONVERSATION = "conversation"
BOTH = "both"

# The tools that run shell commands. What they change is not checkpointed.
COMMAND_TOOLS = frozenset({"Bash", "PowerShell"})

# How much of a prompt names it in the list.
ROW_CHARS = 100
# Files named in a confirmation before the rest are counted instead.
FILES_NAMED = 10


def prompt_text(text):
    """The user's own words from a prompt's text, or "" for a user message
    the CLI wrote itself: a task notification, a slash command's output, an
    interruption marker."""
    text = voice_prompt.strip((text or "").strip()).strip()
    if text.startswith("<") or text.startswith("[Request interrupted"):
        return ""
    return text


class Checkpoints:
    """The conversation's prompts, oldest first, as (uuid, text), and which
    of them Claude ran a shell command after."""

    def __init__(self):
        self.clear()

    def clear(self):
        self._points = []
        self._seen = set()
        self._commands = set()     # indexes into _points

    def add(self, uuid, text, commands=False):
        """`commands`: a command ran after this prompt and before the next.
        A prompt that is not kept passes it to the one before, after which
        those commands also ran."""
        if uuid in self._seen:
            return
        text = prompt_text(text)
        if not uuid or not text:
            if commands:
                self._note_command()
            return
        self._seen.add(uuid)
        self._points.append((uuid, text))
        if commands:
            self._note_command()

    def note_tool(self, name):
        """A tool Claude has just used, live."""
        if name in COMMAND_TOOLS:
            self._note_command()

    def _note_command(self):
        if self._points:
            self._commands.add(len(self._points) - 1)

    def commands_since(self, uuid):
        """Whether Claude ran a command after the prompt `uuid` was sent, for
        the confirmation to warn that a rewind does not undo it. Fed live from
        `MainFrame._on_tool_use` and, for a resumed history, by
        `history.prompt_points`; both are needed. Claude's choice of tool is
        deliberately not steered."""
        index = next((i for i, (u, _t) in enumerate(self._points) if u == uuid),
                     None)
        return index is not None and any(i >= index for i in self._commands)

    def newest_first(self):
        return list(reversed(self._points))

    def text_of(self, uuid):
        return next((text for u, text in self._points if u == uuid), "")

    def __len__(self):
        return len(self._points)


def row(text):
    """One list row: the prompt on one line, cut short."""
    line = " ".join(text.split())
    return line if len(line) <= ROW_CHARS else line[:ROW_CHARS].rstrip() + "..."


def _shown(path, cwd):
    """A path inside the project as the user knows it, relative."""
    try:
        rel = os.path.relpath(path, cwd)
    except ValueError:
        return path
    return path if rel.startswith("..") else rel


def confirmation(prompt, answer, cwd, error=None, commands=False):
    """The confirmation's text for going back to before `prompt`, from the
    file dry run's `answer`, and whether there are file changes to undo. The
    first line is the one read as the dialog opens. `commands`: Claude ran a
    shell command since then, whose changes no rewind undoes."""
    files = (answer.get("filesChanged") or []) if answer.get("canRewind") else []
    lines = [
        f"Rewind to before your message: {row(prompt)}",
        "",
        "Rewinding the conversation takes Claude back to before this message: "
        "it forgets the message and everything after it, and the message goes "
        "back in the message box for you to change and send again. Once you "
        "send, the part you went back over cannot be got back.",
        "",
    ]
    if not files:
        if error or not answer.get("canRewind"):
            reason = error or answer.get("error") or ""
            lines.append(f"Claude's file changes cannot be undone from there. {reason}".strip())
        elif commands:
            lines.append("Claude has not changed any files with its file tools "
                         "since then.")
        else:
            lines.append("Claude has not changed any files since then.")
        if commands:
            lines += ["", "Claude ran commands since then, and a rewind does not "
                          "undo anything they changed."]
        return "\n".join(lines), False
    # Counted from the rewind's side: undoing a one-line file Claude created
    # reports 0 insertions and 1 deletion.
    restored = answer.get("insertions") or 0
    removed = answer.get("deletions") or 0
    lines += [
        f"Claude changed {count_of(len(files), 'file')} since then. Undoing "
        f"{'it' if len(files) == 1 else 'them'} removes {count_of(removed, 'line')} and restores "
        f"{count_of(restored, 'line')}, and deletes any file Claude created.",
        "",
    ]
    shown = [_shown(f, cwd) for f in files[:FILES_NAMED]]
    lines += ["Files:"] + shown
    if len(files) > FILES_NAMED:
        lines.append(f"and {len(files) - FILES_NAMED} more.")
    lines += [
        "",
        ("Claude also ran commands since then, and undoing does not reach "
         "anything they changed. " if commands else
         "Only changes made with Claude's file tools are undone, not ones made "
         "by commands it ran. ")
        + "Undoing the files alone leaves the conversation as it is, so Claude "
        "is not told: say so in your next message if it matters.",
    ]
    return "\n".join(lines), True


def done(prompt, answer):
    """The line written to the conversation once a rewind has run."""
    skipped = answer.get("skippedLinks") or 0
    text = f"Claude's file changes since your message \"{row(prompt)}\" are undone."
    if skipped:
        text += (f" {count_of(skipped, 'file')} could not be put back safely "
                 "and were left as they are.")
    return text


def rewound(prompt, fresh=False):
    """The line closing the conversation once it has been rewound. `fresh`:
    it went back to the first message, so this is a new conversation."""
    text = (f"Rewound to before your message \"{row(prompt)}\". It is in the "
            "message box to change and send.")
    if fresh:
        text += (" This is a new conversation; the earlier one is still under "
                 "Resume a conversation.")
    return text
