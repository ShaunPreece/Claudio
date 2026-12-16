"""A bare web view conversation on a Mac, outside the app, for hearing with
VoiceOver how heading focus and streamed replies behave: a window with the
conversation, a message box and Send, a sample conversation, and replies that
stream in. Nothing here talks to Claude.

Each message is a heading (level 2 for Claude, 3 for you) followed by its
text, so VoiceOver's own heading navigation and rotor work on it. From Send,
H and Shift+H move to the first or the latest message, and 2 and 3 by
speaker, as Claudio's letter keys do: focus goes to that heading in
the page, which is where VoiceOver's cursor lands.

Run: .venv/bin/python DevTools/webview_trial.py
"""

import html
import json
import os
import sys

import wx
import wx.html2


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Project"))
from ui import announce


SAMPLE = [
    ("Claude", "You are working on the ClaudeSandbox project.\n\n"
               "Model: Opus 5.5. Permission mode: Auto."),
    ("You", "What is an AI agent? Keep it short."),
    ("Claude", "An AI agent is a program that can take actions, not just "
               "answer questions.\n\nIt works in a loop:\n\n"
               "- It reads what you asked.\n- It decides on a step, such as "
               "running a command.\n- It looks at the result and decides the "
               "next step.\n\nIt stops when the task is done or it needs you."),
    ("You", "Show me a command that lists files."),
    ("Claude", "This lists the files in the current folder, newest first:\n\n"
               "```\nls -lt\n```\n\nAdd `-a` to include hidden files."),
    ("You", "Thanks. One more question about the notes."),
    ("Claude", "Of course. What would you like to know about them?"),
]

REPLY = ("Here is a longer reply, so you can hear it arrive.\n\n"
         "The first paragraph is short.\n\n"
         "The second one has a list:\n\n- One item.\n- Another item.\n\n"
         "And the last paragraph ends the reply.")

PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Conversation</title>
<style>
body { font: 15px -apple-system, sans-serif; margin: 12px; }
h2, h3 { font-size: 15px; margin: 16px 0 4px; }
pre { background: #f0f0f0; padding: 8px; }
</style></head>
<body><div id="chat">%s</div>
<script>
function add(speaker, body) {
  const level = speaker === "Claude" ? "h2" : "h3";
  const section = document.createElement("div");
  section.className = "message";
  const head = document.createElement(level);
  head.textContent = speaker;
  head.tabIndex = -1;
  const content = document.createElement("div");
  content.innerHTML = body;
  section.append(head, content);
  document.getElementById("chat").append(section);
  return section;
}
function extend(body) {
  const last = document.querySelector("#chat .message:last-child div");
  last.insertAdjacentHTML("beforeend", body);
}
function go(which, level) {
  const heads = [...document.querySelectorAll(level ? level : "h2, h3")];
  if (!heads.length) return;
  const head = which === "last" ? heads[heads.length - 1] : heads[0];
  head.focus();
  head.scrollIntoView({block: "start"});
}
</script></body></html>"""


def to_html(text):
    """Enough markdown for the trial: paragraphs, bullet lists, fenced code
    and inline code."""
    out, para, items, code = [], [], [], None

    def inline(line):
        parts = html.escape(line).split("`")
        return "".join(f"<code>{p}</code>" if i % 2 else p
                       for i, p in enumerate(parts))

    def flush():
        if para:
            out.append("<p>" + " ".join(inline(p) for p in para) + "</p>")
            para.clear()
        if items:
            out.append("<ul>" + "".join(f"<li>{inline(i)}</li>" for i in items)
                       + "</ul>")
            items.clear()

    for line in text.split("\n"):
        if line.startswith("```"):
            if code is None:
                flush()
                code = []
            else:
                out.append("<pre><code>" + html.escape("\n".join(code))
                           + "</code></pre>")
                code = None
        elif code is not None:
            code.append(line)
        elif line.startswith("- "):
            if para:
                flush()
            items.append(line[2:])
        elif not line.strip():
            flush()
        else:
            if items:
                flush()
            para.append(line)
    flush()
    return "".join(out)


def _message(speaker, text):
    level = "h2" if speaker == "Claude" else "h3"
    return (f'<div class="message"><{level} tabindex="-1">{speaker}</{level}>'
            f"<div>{to_html(text)}</div></div>")


class Trial(wx.Frame):
    def __init__(self):
        super().__init__(None, title="Web view trial", size=(800, 700))
        panel = wx.Panel(self)
        self.view = wx.html2.WebView.New(panel)
        self.view.SetName("Conversation")
        self.msg = wx.TextCtrl(panel, style=wx.TE_MULTILINE)
        self.msg.SetName("Message")
        self.send = wx.Button(panel, label="Send")
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.view, 1, wx.EXPAND)
        sizer.Add(self.msg, 0, wx.EXPAND | wx.TOP, 6)
        sizer.Add(self.send, 0, wx.TOP | wx.BOTTOM, 6)
        panel.SetSizer(sizer)
        self.say = announce.sink(panel, sizer, "announcements", None)
        self.view.Bind(wx.html2.EVT_WEBVIEW_LOADED, self._loaded)
        self.send.Bind(wx.EVT_BUTTON, self._on_send)
        self.msg.Bind(wx.EVT_KEY_DOWN, self._on_msg_key)
        panel.Bind(wx.EVT_CHAR_HOOK, self._on_key)
        self.view.SetPage(PAGE % "".join(_message(*m) for m in SAMPLE), "")
        self._pieces = []
        self._ready = False

    def _loaded(self, _event):
        # Raised for the blank page before this one as well.
        if not self._ready:
            self._ready = True
            self.msg.SetFocus()

    def _add(self, speaker, text):
        self.view.RunScript(f"add({json.dumps(speaker)}, "
                            f"{json.dumps(to_html(text))})")

    def _on_msg_key(self, event):
        """Return sends, as in Claudio; Shift+Return is a new line."""
        if event.GetKeyCode() in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER) \
                and not event.ShiftDown():
            self._on_send(None)
        else:
            event.Skip()

    def _on_send(self, _event):
        text = self.msg.GetValue().strip()
        if not text:
            return
        self.msg.SetValue("")
        self._add("You", text)
        self._add("Claude", "")
        self._pieces = REPLY.split("\n\n")
        wx.CallLater(800, self._next_piece)

    def _next_piece(self):
        if not self._pieces:
            return
        piece = self._pieces.pop(0)
        self.view.RunScript(f"extend({json.dumps(to_html(piece))})")
        self.say.say(piece.replace("\n- ", ". "), announce.ALL, "reply")
        wx.CallLater(1500, self._next_piece)

    def _go(self, which, level):
        """Focus the page, then the heading once the web view has become the
        focused view, so VoiceOver's cursor ends on the heading, not on the
        web area around it."""
        self.view.SetFocus()
        wx.CallLater(150, self.view.RunScript,
                     f"go({json.dumps(which)}, {json.dumps(level)})")

    def _on_key(self, event):
        key = event.GetKeyCode()
        focus = wx.Window.FindFocus()
        plain = not (event.CmdDown() or event.RawControlDown() or event.AltDown())
        command = event.CmdDown() and not (event.RawControlDown() or event.AltDown()
                                           or event.ShiftDown())
        if command and key == ord("R"):
            # Claudio's "latest reply" key, from anywhere in the window.
            self._go("last", "h2")
        elif plain and focus is self.send \
                and key in (ord("H"), ord("2"), ord("3")):
            which = "first" if not event.ShiftDown() else "last"
            level = {ord("2"): "h2", ord("3"): "h3"}.get(key)
            self._go(which, level)
        else:
            event.Skip()


if __name__ == "__main__":
    app = wx.App()
    Trial().Show()
    app.MainLoop()
