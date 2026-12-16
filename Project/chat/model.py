"""The conversation as a list of messages, and where each message, link, code
item and list item is in the transcript.

The transcript is drawn from this list, never edited in place, so a filter
change redraws it from here and the caret can be put back on the same message
rather than the same character. Positions are rich edit positions (see
`chat.markdown.units`).
"""

import bisect
import re
from dataclasses import dataclass

from chat.detail import FULL, TOOL_LINES
from chat.markdown import PLAIN, Rendered, render, render_plain, speaker_line, units
from chat.speech import result_summary


# An internal speaker label as (level, kind, display name). The level drives
# the letter keys: H any message, 2 Claude's replies and thinking, 3 the
# user's messages, 4 tools and system. Every speaker passed to `add` that
# is not a notice needs an entry: an unmapped one falls to level 4 System.
SPEAKERS = {
    "Claude": (2, "claude", "Claude"),
    "You": (3, "you", "You"),
    # A prompt typed on the phone under Remote Control. Unmapped, it would be
    # a level 4 System notice rather than one of the user's messages.
    "You, remotely": (3, "you", "You, remotely"),
    "Claude (thinking)": (2, "thinking", "Claude is thinking"),
    "Claude (tool)": (4, "tool", "Claude, tool request"),
    "Tool result": (4, "toolresult", "Tool result"),
    "System": (4, "system", "System"),
    "Error": (4, "error", "Error"),
    # Claudio's OWN version, which is a different thing from the Claude Code
    # update messages beside it in the conversation. Those two read almost
    # alike, so they get speaker lines that do not: this one, and plain System
    # for Claude Code's. Level 3 like "You", so it is never mistaken for one of
    # Claude's level 2 replies.
    "Claudio update": (3, "update", "Claudio update"),
    # Output from a background task with no user turn waiting on it. Level 2
    # like any reply, never 4: a message misjudged as background (see engine.py
    # _adopt_continuation) must still be findable as a reply. The speaker line
    # and the spoken "Background update:" prefix carry the difference.
    "Claude (background)": (2, "claude-bg", "Claude, background update"),
    "Claude (background thinking)": (2, "thinking", "Claude is thinking (background)"),
    "Claude (background tool)": (4, "tool", "Claude, background tool request"),
    "Tool result (background)": (4, "toolresult", "Tool result (background)"),
}

THINKING = "thinking"

# Kinds whose text is Claude's markdown: its replies and its thinking.
# Everything else is shown as written.
MARKDOWN_KINDS = {"claude", "claude-bg", THINKING}

# What responses-only hides: Claude's working, and never Claudio's own voice.
# An unmapped speaker is a notice (`MainFrame.alert` passes a title), so it
# falls to the system kind and stays visible.
WORKING_KINDS = {"tool", "toolresult"}


# The colour a speaker line is drawn in, by kind: Claude's replies, the user's
# messages and Claudio's own updates, errors, and "meta" for the rest.
_TONES = {"claude": "claude", "claude-bg": "claude", "you": "you",
          "update": "you", "error": "error"}

SEPARATOR = "\n\n"


def speaker_info(speaker):
    """(level, kind, display name) for an internal speaker label."""
    return SPEAKERS.get(speaker, (4, "system", speaker))


def line_style(kind):
    return speaker_line(_TONES.get(kind, "meta"))


@dataclass
class Message:
    speaker: str
    text: str
    level: int
    kind: str
    display: str
    rendered: Rendered
    # A tool result as one line, shown at TOOL_LINES; None for anything else.
    brief: Rendered | None = None

    @classmethod
    def make(cls, speaker, text):
        level, kind, display = speaker_info(speaker)
        rendered = render(text) if kind in MARKDOWN_KINDS else render_plain(text)
        brief = (render_plain(result_summary(text)) if kind == "toolresult"
                 else None)
        return cls(speaker, text, level, kind, display, rendered, brief)

    @property
    def spoken(self):
        """The body as it is heard, which is the body as it is shown."""
        return self.rendered.text


@dataclass(frozen=True)
class Placed:
    """A message on screen: its index in the list, where its speaker line
    starts, and where its body ends."""
    index: int
    start: int
    end: int


@dataclass(frozen=True)
class Anchor:
    """A link or code item at its transcript position, with its message."""
    start: int
    end: int
    message: int
    item: object


class Transcript:
    def __init__(self):
        self.messages = []
        self.detail = FULL
        self.show_thinking = False
        self._forget_layout()

    def _forget_layout(self):
        self.placed = []
        self._starts = []
        self.links = []
        self.code = []
        self.items = []
        self.length = 0

    # ---- building ------------------------------------------------------

    def add(self, speaker, text):
        """Add a message. Returns the runs to append to the transcript, or
        None when the filter hides it."""
        self.messages.append(Message.make(speaker, text))
        index = len(self.messages) - 1
        return self._place(index) if self.visible(index) else None

    def extend(self, pairs):
        """Add `(speaker, text)` pairs without placing them, for a resume,
        which draws the whole transcript once with `layout`."""
        self.messages += [Message.make(speaker, text) for speaker, text in pairs]

    def clear(self):
        self.messages = []
        self._forget_layout()

    def layout(self):
        """The whole transcript as runs, every register rebuilt to match."""
        self._forget_layout()
        runs = []
        for index in range(len(self.messages)):
            if self.visible(index):
                runs += self._place(index)
        return runs

    def _place(self, index):
        """Place message `index` after everything on screen. Returns its runs,
        led by the separator unless it is the first."""
        message = self.messages[index]
        rendered = self.shown(message)
        runs = []
        pos = self.length
        if self.placed:
            runs.append((SEPARATOR, PLAIN))
            pos += units(SEPARATOR)
        start = pos
        runs += [(message.display, line_style(message.kind)), ("\n", PLAIN)]
        body = start + units(message.display) + 1
        runs += rendered.runs
        self.length = body + rendered.length
        self.placed.append(Placed(index, start, self.length))
        self._starts.append(start)
        self.links += [Anchor(body + item.start, body + item.end, index, item)
                       for item in rendered.links]
        self.code += [Anchor(body + item.start, body + item.end, index, item)
                      for item in rendered.code]
        self.items += [Anchor(body + item.start, body + item.end, index, item)
                       for item in rendered.items]
        return runs

    # ---- filters -------------------------------------------------------

    def shown(self, message):
        """The rendering of `message` the current detail level draws."""
        if self.detail == TOOL_LINES and message.brief is not None:
            return message.brief
        return message.rendered

    def visible(self, index):
        if self.detail == FULL:
            return True
        kind = self.messages[index].kind
        if kind == THINKING:
            return self.show_thinking
        return self.detail == TOOL_LINES or kind not in WORKING_KINDS

    def newest_shown(self):
        """Whether the newest message is on screen rather than filtered out."""
        return bool(self.placed) and self.placed[-1].index == len(self.messages) - 1

    # ---- where things are ----------------------------------------------

    def message_at(self, pos):
        """The index of the message holding `pos`, or None before the first."""
        n = bisect.bisect_right(self._starts, pos)
        return self.placed[n - 1].index if n else None

    def message_stops(self, level=None):
        """Where the letter keys stop for messages, as (position, line to
        say): every message, or those at `level`."""
        return [(p.start, self.messages[p.index].display) for p in self.placed
                if level is None or self.messages[p.index].level == level]

    def item_stops(self, firsts=False):
        """Where the letter keys stop for list items: every item, or with
        `firsts` the first item of each list."""
        return [(a.start, a.item.text) for a in self.items
                if not firsts or a.item.first]

    def matches(self, needle):
        """Every place `needle` is shown, ignoring case, as (start, end). A
        match never spans a speaker line and its body."""
        pattern = re.compile(re.escape(needle), re.IGNORECASE)
        found = []
        for placed in self.placed:
            message = self.messages[placed.index]
            body = placed.start + units(message.display) + 1
            for offset, text in ((placed.start, message.display),
                                 (body, self.shown(message).text)):
                for m in pattern.finditer(text):
                    start = offset + units(text[:m.start()])
                    found.append((start, start + units(m.group())))
        return found

    @staticmethod
    def next_stop(stops, pos):
        """The first of `stops` after `pos`, or None."""
        n = bisect.bisect_right([start for start, _line in stops], pos)
        return stops[n] if n < len(stops) else None

    @staticmethod
    def previous_stop(stops, pos):
        """The last of `stops` before `pos`, or None."""
        n = bisect.bisect_left([start for start, _line in stops], pos)
        return stops[n - 1] if n else None

    def start_of(self, index):
        """Where message `index` starts, for putting the caret back after a
        redraw. A hidden message gives the next one shown, or the last."""
        for placed in self.placed:
            if placed.index >= index:
                return placed.start
        return self._starts[-1] if self._starts else 0

    def response_start(self):
        """Where the reply to read starts: the latest reply, unless thinking
        after it is shown, since Claude sometimes answers there. None when
        nothing is on screen."""
        reply = thinking = None
        for placed in self.placed:
            kind = self.messages[placed.index].kind
            if kind == "claude":
                reply = placed
            elif kind == THINKING:
                thinking = placed
        if thinking and (reply is None or thinking.start > reply.start):
            return thinking.start
        if reply:
            return reply.start
        return self._starts[-1] if self._starts else None

    @staticmethod
    def _at(anchors, pos):
        """The anchor holding `pos`, or failing that the one ending at it.
        The caret just after an item counts as on it: Down from a longer line
        keeps its column, so it lands at the end of a command on a line of
        its own."""
        after = None
        for anchor in anchors:
            if anchor.start <= pos < anchor.end:
                return anchor
            if anchor.end == pos and after is None:
                after = anchor
        return after

    def link_at(self, pos):
        return self._at(self.links, pos)

    def code_at(self, pos):
        return self._at(self.code, pos)

    @staticmethod
    def scoped(anchors, message=None):
        """The anchors in `message`, or with None the latest message that has
        any. Returns them and whether they came from `message`."""
        if message is not None:
            return [a for a in anchors if a.message == message], True
        if not anchors:
            return [], False
        latest = anchors[-1].message
        return [a for a in anchors if a.message == latest], False
