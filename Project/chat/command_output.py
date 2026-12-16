"""What a Claude Code slash command prints, as plain text for a read-only text
box. No wx.

/context answers in markdown tables, and the conversation's rendering gives
every cell a line of its own, so its forty-row table of tools would be 120
lines to arrow through. Here each row is one line, led by its first cell:
"System prompt: Tokens 142, Percentage 0.0%".
"""

import re

from chat import markdown


# The terminal's compact symbols, as words a screen reader says. NVDA reads
# ">150k" as "greater 150k" and "~110" as "tilde 110".
_SPOKEN = (
    (re.compile(r" [·•—–] "), ", "),
    (re.compile(r"(?<![\w>])>(?=\d)"), "over "),
    (re.compile(r"(?<![\w<])<(?=\d)"), "under "),
    (re.compile(r"(?<!\w)~(?=\d)"), "about "),
)


def readable(text):
    """`text` with each table row on one line, the markdown rendered away and
    the symbols spoken as words. A heading on the first line is dropped: the
    dialog showing the text names it already."""
    lines = (text or "").replace("\r\n", "\n").strip().split("\n")
    if lines and markdown.heading(lines[0]):
        lines = lines[1:]
    kept = []
    i = 0
    while i < len(lines):
        line = lines[i]
        headers = markdown.table_header(line, lines[i + 1]) if i + 1 < len(lines) else None
        if headers is not None:
            rows, i = markdown.table_rows(lines, i + 2)
            if rows:
                kept.extend(_row(headers, row) for row in rows)
            else:
                kept.append(", ".join(filter(None, headers)))
            continue
        kept.append(line)
        i += 1
    plain = markdown.render("\n".join(kept)).text
    for pattern, words in _SPOKEN:
        plain = pattern.sub(words, plain)
    return plain


def _row(headers, cells):
    first, rest = cells[0], cells[1:]
    named = [f"{header} {cell}" if header else cell
             for header, cell in zip(headers[1:], rest) if cell]
    return f"{first}: {', '.join(named)}" if named else first
