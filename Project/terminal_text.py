"""Text a console program wrote for a terminal, made fit to read.

Claude Code writes terminal escapes even to a pipe: cursor moves and colours
("ESC[30G"), and hyperlinks, which are OSC sequences ending in BEL or ESC \\.
"""

import re


_ESCAPES = re.compile(
    r"\x1b\[[0-9;?]*[ -/]*[@-~]"           # CSI: cursor moves, colours
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"  # OSC: hyperlinks, titles
    r"|\x1b[@-_]")                         # any other two-character escape


def without_escapes(text):
    """`text` with every terminal escape removed."""
    return _ESCAPES.sub("", text or "")
