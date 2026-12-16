"""The conversation as a plain text file. No wx.

Every message is written in full, whatever the detail level hides on screen,
and as it was written: Claude's markdown keeps its link addresses and code
fences, which the rendered conversation drops. The file is a record, not a
view.
"""

import os
from datetime import datetime

from spoken import spoken_date


def conversation_text(messages):
    """Each message as its speaker line, then its text, with a blank line
    between messages."""
    return "\n\n".join(f"{m.display}\n{m.text.strip()}"
                       for m in messages) + "\n"


def suggested_name(folder, when=None):
    """"<project> conversation, 10th November 2026.txt"."""
    day = datetime.fromtimestamp(when) if when is not None else datetime.now()
    project = (os.path.basename(os.path.normpath(folder)) if folder else ""
               ) or "Claudio"
    return f"{project} conversation, {spoken_date(day)}.txt"
