"""Cuts a streaming reply into speakable sentences.

Each sentence is spoken as soon as it is complete, so the first one plays while
Claude is still writing the rest. That, rather than recognition, is most of the
difference between a reply that starts in a second and one that starts when
the whole answer is finished.
"""

import re

from markdown_speech import markdown_to_speech


FENCE = "```"
# Spoken in place of a fenced code block. Code read aloud is noise, and the
# full block is in the transcript.
CODE_NOTE = "The code is in the transcript."

# A sentence ends at . ! or ? (plus any closing quote or bracket) followed by
# whitespace, or at a line break. Whitespace is required so "1.5" and a
# sentence still arriving ("Done." with more to come) are never cut.
_BOUNDARY = re.compile(r"[.!?][\"')\]]*\s+|\n+")
# A full stop after one of these does not end the sentence.
_ABBREVIATIONS = {"e.g", "i.e", "etc", "vs", "mr", "mrs", "ms", "dr", "st",
                  "approx"}
_URL = re.compile(r"https?://\S+|www\.\S+")


def clean(text):
    """Markdown syntax dropped and links named rather than spelled out."""
    text = markdown_to_speech(text)
    text = _URL.sub("a link", text)
    return " ".join(text.split())


def _next_boundary(text):
    """Where the first sentence in `text` ends, or None if none does yet."""
    for match in _BOUNDARY.finditer(text):
        if match.group().startswith("."):
            words = text[:match.start()].split()
            if words and words[-1].lower().lstrip("(") in _ABBREVIATIONS:
                continue
        return match.end()
    return None


def split(text):
    """Text that is already speakable, cut into sentences. Nothing is cleaned."""
    out = []
    while text:
        cut = _next_boundary(text) or len(text)
        sentence = text[:cut].strip()
        if any(c.isalnum() for c in sentence):
            out.append(sentence)
        text = text[cut:]
    return out


class SentenceSplitter:
    """Feed text deltas in; complete, cleaned sentences come out."""

    def __init__(self):
        self._buffer = ""
        self._in_code = False

    def feed(self, delta):
        self._buffer += delta
        out = []
        while True:
            if self._in_code:
                end = self._buffer.find(FENCE)
                if end < 0:
                    # Keep a partial fence that may complete on the next delta.
                    self._buffer = self._buffer[-(len(FENCE) - 1):]
                    return out
                self._buffer = self._buffer[end + len(FENCE):]
                self._in_code = False
                out.append(CODE_NOTE)
                continue
            fence = self._buffer.find(FENCE)
            searchable = self._buffer if fence < 0 else self._buffer[:fence]
            cut = _next_boundary(searchable)
            if cut is not None:
                out.extend(self._emit(self._buffer[:cut]))
                self._buffer = self._buffer[cut:]
                continue
            if fence >= 0:
                out.extend(self._emit(self._buffer[:fence]))
                self._buffer = self._buffer[fence + len(FENCE):]
                self._in_code = True
                continue
            return out

    def flush(self):
        """Whatever is left at the end of the reply."""
        rest, self._buffer = self._buffer, ""
        if self._in_code:
            self._in_code = False
            return [CODE_NOTE]
        return self._emit(rest)

    @staticmethod
    def _emit(text):
        text = clean(text)
        return [text] if any(c.isalnum() for c in text) else []
