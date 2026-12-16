"""Renders every speaker style in one theme so the colours can be CHECKED, without
a Claude session, a token spend, or driving the live app.

This exists for the checks a screen reader cannot make: WCAG contrast (4.5:1
normal text, 3:1 large) across the whole palette, and whether a change to the
palette broke a style nobody looks at often, such as Error or Tool result. It
drives the real NativeTranscript rather than a copy of the palette, so it cannot
drift from what ships.

Run:  .venv\\Scripts\\python.exe DevTools\\theme_preview.py dark
      .venv\\Scripts\\python.exe DevTools\\theme_preview.py light
Add --hold to leave the window open until closed by hand; by default it closes
itself after a few seconds so it cannot be left behind in a script.
"""

import os
import sys


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Project"))

import wx

import display_scaling
from _transcript_frame import TranscriptFrame
from ui import window_chrome


# One message per speaker style, so every colour in the palette is on screen at
# once: reply, background reply, your own message, thinking, tool, tool result,
# system, error, plus code and a link inside a reply.
# The rich reply is LAST on purpose: the transcript scrolls to the newest
# message, so the one worth eyeballing (headings, code, link, list) is the one
# on screen.
_SAMPLES = [
    ("Claude (thinking)", "Weighing two options before answering."),
    ("Claude (tool)", "Requesting Read tool."),
    ("Tool result", "main_frame.py, 2600 lines."),
    ("Claude (background)", "A background task finished while you were reading."),
    ("System", "Claude Code updated to the latest version."),
    ("Error", "Could not reach the CLI: connection closed."),
    ("You", "can you give me a description of the interface?"),
    ("Claude", "## Heading\n\nA reply with **bold**, `inline code`, a link to "
               "https://example.com and a list:\n\n- first item\n- second item\n\n"
               "```\ndef hello():\n    return 'code block'\n```"),
]


class Preview(TranscriptFrame):
    def __init__(self, theme, hold):
        super().__init__(f"Theme preview: {theme}", theme, size=(900, 760))
        self.panel.SetBackgroundColour(wx.Colour(*window_chrome.PANEL_BG[theme]))
        for speaker, text in _SAMPLES:
            self.view.append(speaker, text)
        if not hold:
            wx.CallLater(6000, self.Close)


def main():
    theme = "dark"
    for arg in sys.argv[1:]:
        if arg in ("light", "dark"):
            theme = arg
    display_scaling.declare()
    app = wx.App()
    frame = Preview(theme, hold="--hold" in sys.argv)
    frame.Show()
    app.MainLoop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
