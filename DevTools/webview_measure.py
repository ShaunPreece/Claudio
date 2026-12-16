"""The four measurements the Mac's web view conversation keys rest on, by ear
with VoiceOver, on the real `WebTranscript` with a sample conversation.
Nothing talks to Claude.

The Measure menu:
  Command+Shift+W  Where am I: says which message holds the page's focus and
                   which holds its selection. Move VoiceOver's cursor to a
                   message, press it, and compare with where you are.
  Command+Shift+H  Headings inside replies: switches "Steps" and "Notes" in
                   Claude's first reply between bold text and level 5 headings.
  Command+F        The conversation's own Find, and Command+G and
                   Command+Shift+G for the next and previous match. Try
                   "squirrel": listen for how the match is read, and whether
                   the line reads whole once VoiceOver moves on.
  Command+Shift+A  Adds a message 3 seconds later, with nothing spoken by
                   the app. Be reading in the page and listen for whether
                   VoiceOver reads it by itself.

Each result is said and printed. Run it with `DevTools/voiceover_listen.py`
beside it for a record of what VoiceOver said.

Run: .venv/bin/python DevTools/webview_measure.py
"""

import os
import sys

import wx


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Project"))
import saved_windows
from ui.web_transcript import WebTranscript


SAMPLE = [
    ("System", "You are working on the ClaudeSandbox project."),
    ("You", "How do I set up the project?"),
    ("Claude", "## Steps\n\n1. Clone the repository.\n2. Make a virtual "
               "environment.\n3. Install what it needs:\n\n```\npip install "
               "-r requirements.txt\n```\n\n## Notes\n\nThe guide is at "
               "[the project page](https://example.com/guide)."),
    ("You", "Thanks. Tell me something about squirrels too."),
    ("Claude", "A red squirrel buries far more nuts than it ever finds again, "
               "and the ones it forgets grow into trees.\n\nThat is all I "
               "know about the squirrel."),
    ("Claude (tool)", "Read README.md"),
    ("Claude", "That is the end of the sample conversation."),
]

WHERE = """(() => {
  const at = node => {
    const el = node && (node.nodeType === 1 ? node : node.parentElement);
    const message = el && el.closest(".message");
    return message ? "message " + (+message.id.slice(1) + 1) : "no message";
  };
  return "Focus in " + at(document.activeElement) + ", selection in "
         + at(getSelection().anchorNode) + ".";
})()"""

HEADINGS = """(() => {
  const bold = [...document.querySelectorAll("p.heading")];
  if (bold.length) {
    bold.forEach(p => {
      const h = document.createElement("h5");
      h.className = "heading";
      h.textContent = p.textContent;
      p.replaceWith(h);
    });
    return "Reply headings are level 5 headings.";
  }
  document.querySelectorAll("h5.heading").forEach(h => {
    const p = document.createElement("p");
    p.className = "heading";
    p.innerHTML = "<strong></strong>";
    p.firstChild.textContent = h.textContent;
    h.replaceWith(p);
  });
  return "Reply headings are bold text.";
})()"""

class Measure(wx.Frame):
    def __init__(self):
        super().__init__(None, title="Web view measurements", size=(900, 750))
        panel = wx.Panel(self)
        self.chat = WebTranscript(panel, on_send=self._sent,
                                  on_stop=lambda: None,
                                  on_copy_code=self._copied)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.chat.widget, 1, wx.EXPAND)
        panel.SetSizer(sizer)
        self.chat.append_many(SAMPLE, then=self.chat.focus_input)

        menu = wx.Menu()
        for label, handler in (
                ("&Where am I\tCtrl+Shift+W", self._where),
                ("&Headings inside replies\tCtrl+Shift+H", self._headings),
                ("&Find\tCtrl+F", lambda _e: self.chat.find()),
                ("Find &next\tCtrl+G", lambda _e: self.chat.find_again(1)),
                ("Find &previous\tCtrl+Shift+G",
                 lambda _e: self.chat.find_again(-1)),
                ("&Add a message in 3 seconds\tCtrl+Shift+A", self._add_later)):
            item = menu.Append(wx.ID_ANY, label)
            self.Bind(wx.EVT_MENU, handler, item)
        bar = wx.MenuBar()
        bar.Append(menu, "&Measure")
        self.SetMenuBar(bar)

    def _say(self, text):
        print(text, flush=True)
        self.chat.announce(text)

    def _script(self, script):
        ok, result = self.chat.view.RunScript(script)
        return result if ok else "The script failed."

    def _where(self, _event):
        self._say(self._script(WHERE))

    def _headings(self, _event):
        self._say(self._script(HEADINGS))

    def _add_later(self, _event):
        print("A message will be added in 3 seconds.", flush=True)
        wx.CallLater(3000, self.chat.append, "Claude",
                     "This message arrived while you were reading.")

    def _sent(self, text):
        self.chat.append("You", text)

    def _copied(self, text, _block):
        self._say(f"Copy pressed: {text}")


if __name__ == "__main__":
    saved_windows.ignore()
    app = wx.App()
    Measure().Show()
    app.MainLoop()
