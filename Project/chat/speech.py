"""A reply cut into the pieces a screen reader is sent, one notification each.

Measured in NVDA, JAWS and Narrator. JAWS cuts one long notification short, at
no fixed length (about 4,100 and 5,000 characters heard). NVDA drops some of a
burst raised together: 20 paragraphs at once came out 1, 2, 4, 6 and so on. So
a reply goes as whole paragraphs packed into pieces of up to CHUNK_LIMIT
characters, CHUNK_GAP_MS apart. Fewer pieces is better too: Ctrl clears only
what is already queued, so a piece raised after it leaks through.

VoiceOver reads one announcement to the end at every length measured, up to
20,000 characters (DevTools/announce_length_probe.py), and each piece after
the first waits for VoiceOver's audio to stop (`mac.announce`). So on a Mac a
reply is one piece unless it is longer than that.
"""

import re
import sys


CHUNK_LIMIT = 20000 if sys.platform == "darwin" else 2000
CHUNK_GAP_MS = 200

# A tool result is heard as its first line and how many lines it has: whole
# file reads and command output would hold up every reply behind them. A
# first line this long (minified JSON, one long log entry) is cut at a word.
RESULT_LINE_LIMIT = 200

# How a piece too long to send whole is cut, coarsest first, and what joins the
# parts again when they are packed back together.
_CUTS = ((r"\n\s*\n", "\n\n"), (r"\n", "\n"), (r"(?<=[.!?])\s+", " "), (r"\s+", " "))


def chunks(text, limit=CHUNK_LIMIT):
    """`text` as pieces no longer than `limit`: whole paragraphs where they
    fit, then lines, then sentences, then words."""
    text = text.strip()
    return _pack(text, limit, 0) if text else []


def result_summary(text):
    """A tool result as it is spoken: its first line that has any words, and
    the line count when there is more than one."""
    lines = text.strip().splitlines()
    first = next((line.strip() for line in lines if line.strip()), "")
    if len(first) > RESULT_LINE_LIMIT:
        cut = first.rfind(" ", 0, RESULT_LINE_LIMIT)
        first = first[:cut if cut > 0 else RESULT_LINE_LIMIT]
    if len(lines) < 2:
        return first
    first = first.rstrip(" :;,")
    end = "" if first.endswith((".", "!", "?")) or not first else "."
    return f"{first}{end} {len(lines)} lines.".strip()


def _pack(text, limit, level):
    if len(text) <= limit:
        return [text]
    if level == len(_CUTS):
        return [text[i:i + limit] for i in range(0, len(text), limit)]
    pattern, joiner = _CUTS[level]
    out = []
    for part in re.split(pattern, text):
        if not part:
            continue
        for piece in _pack(part, limit, level + 1):
            if out and len(out[-1]) + len(joiner) + len(piece) <= limit:
                out[-1] += joiner + piece
            else:
                out.append(piece)
    return out
