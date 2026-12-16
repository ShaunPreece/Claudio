"""Does VoiceOver queue a polite live region in a web view, where it does not
queue accessibility announcements? On the Mac every announcement cuts off the
one being spoken, at any priority, so a reply sent in pieces is heard as its
last piece only.

A window with a web view and a Start button. Start drops three long
paragraphs into a hidden polite live region 0.2 seconds apart, as Claudio
sends a reply's pieces, then a short status line 3 seconds later, while the
first paragraph should still be being read. Heard in full and in order means
the live region queues.

Run: .venv/bin/python DevTools/live_region_probe.py
Pair it with DevTools/voiceover_listen.py for a record of what was spoken.
"""

import json

import wx
import wx.html2


PARAGRAPHS = [
    "Paragraph one. " + "This is the first of three paragraphs, and it is "
    "long enough that VoiceOver is still reading it when the next two "
    "arrive. " * 4 + "End of paragraph one.",
    "Paragraph two. " + "If you hear this from its start, the live region "
    "waited for paragraph one to finish rather than cutting it off. " * 4
    + "End of paragraph two.",
    "Paragraph three. " + "This is the last of the three, sent only a "
    "fifth of a second after the others. " * 4 + "End of paragraph three.",
]
STATUS = "Status line. Claude is still working. Your message will be sent when it finishes."

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Live region probe</title>
<style>
.hidden {position:absolute; width:1px; height:1px; overflow:hidden;
         clip:rect(0 0 0 0); white-space:nowrap;}
</style></head>
<body>
<h1>Live region probe</h1>
<button id="start">Start</button>
<div id="live" class="hidden" aria-live="polite" aria-relevant="additions"></div>
<script>
const PARAGRAPHS = %s;
const STATUS = %s;
function add(text) {
  const p = document.createElement("p");
  p.textContent = text;
  document.getElementById("live").appendChild(p);
}
document.getElementById("start").addEventListener("click", () => {
  document.getElementById("live").textContent = "";
  PARAGRAPHS.forEach((text, i) => setTimeout(() => add(text), 200 * i));
  setTimeout(() => add(STATUS), 3000);
});
document.getElementById("start").focus();
</script></body></html>
"""


def main():
    app = wx.App()
    frame = wx.Frame(None, title="Live region probe", size=(700, 500))
    view = wx.html2.WebView.New(frame)
    view.SetPage(PAGE % (json.dumps(PARAGRAPHS), json.dumps(STATUS)), "")
    frame.Show()
    frame.Raise()
    from AppKit import NSApplication
    NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
    view.SetFocus()
    app.MainLoop()


if __name__ == "__main__":
    main()
