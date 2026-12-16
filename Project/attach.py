"""Attach file: the `@` mentions that hand Claude a file.

Claude Code expands a mention in a prompt into an attachment itself, an image
as an image and any other file as its text, with no tool call and no
permission prompt, wherever the file is (DevTools/attach_image_check.py). So
an attachment is only text in the message box, which the user can read, edit
or delete before sending, and the queue, voice and resume need nothing extra.
"""

import os

from spoken import count_of


def mention(path, cwd):
    """`@path` for one file. Relative when it is inside the project folder, as
    the terminal writes it; quoted when it holds a space, which would
    otherwise end the mention."""
    path = os.path.abspath(path)
    root = os.path.abspath(cwd)
    try:
        inside = (os.path.normcase(os.path.commonpath([path, root]))
                  == os.path.normcase(root))
    except ValueError:  # another drive
        inside = False
    if inside and path != root:
        path = os.path.relpath(path, root)
    if any(ch.isspace() for ch in path):
        path = f'"{path}"'
    return "@" + path


def appended(draft, paths, cwd):
    """The draft with a mention of each path added at its end, then a space
    so typing carries on after it."""
    mentions = " ".join(mention(p, cwd) for p in paths)
    gap = "" if not draft or draft[-1].isspace() else " "
    return f"{draft}{gap}{mentions} "


def is_folder(suggestion):
    """A project search result is a folder when it ends in a separator."""
    return suggestion.endswith(("/", "\\"))


def native(suggestion):
    """A project search result with the system's separators, a folder keeping
    its trailing one. The CLI answers with forward slashes."""
    return suggestion.replace("/", os.sep)


def row(suggestion):
    """How a project search result is listed: the name first, since that is
    what is listened for, then the folder it is in."""
    folder, name = os.path.split(native(suggestion).rstrip(os.sep))
    if is_folder(suggestion):
        name += " folder"
    return f"{name}, in {folder}" if folder else name


def counted(matches):
    if not matches:
        return "No matches."
    return f"{count_of(matches, 'match', 'matches')}."


def spoken(paths):
    names = [os.path.basename(p) for p in paths]
    if len(names) == 1:
        return f"Inserted {names[0]}."
    return f"Inserted {len(names)} files: {', '.join(names)}."
