"""The conversation on a Mac: a web view (Safari's engine) holding the
messages as HTML, the message box, Send and Stop (`ui.transcript_base`).

Its public methods are `NativeTranscript`'s (`tests/test_conversation_parity.py`),
and `ui.conversation` picks between the two. A web view rather than the text
view, because VoiceOver gives a page its own heading, list, table and code
navigation, and reads a text view from the top whenever focus enters it.

Messages are `chat.html`'s, added by script and never redrawn. The detail
level, Show thinking and the theme are classes on the page's body, so a
change hides or recolours without a reload and VoiceOver keeps its place.

Nothing from the page navigates: every navigation is cancelled, and a link
is opened in the user's browser. The page says it is ready through the
"claudio" message handler; scripts asked for before that wait for it, since
the load event fires for the blank page first as well.

Keys. Inside the page VoiceOver's own keys move about, and the page's
selection follows VoiceOver's cursor, so it says which message the Links
and Code lists take. From Send and Stop, H, 2, 3 and 4 move into the page
(Quick Nav off). Command+E goes to the message box and Command+R to the
latest reply. Find marks and focuses the match, from where VoiceOver is
reading.
"""

import json

import wx
import wx.html2

from chat import html as chat_html
from ui import announce, chat_control
from ui import window_chrome as chrome
from ui.find_dialog import FindDialog
from ui.transcript_base import LETTERS, PALETTES, TranscriptBase


# VoiceOver stops on the web area if the heading is focused in the same turn
# as the web view, so the heading follows this long after (webview_trial.py).
_HEADING_DELAY_MS = 150
# How long after a Tab the focus log notes where AppKit has the keyboard:
# the web view can give it up 0.7 s after taking it.
_RESPONDER_AFTER_MS = 1000

_HANDLER = "claudio"

# The letters that move from Send and Stop into the page: the message
# headings. List items have no stop of their own in the page, and inside it
# VoiceOver's own list keys do that work.
_LETTERS = {key: LETTERS[key] for key in "H234"}


def _css_colour(rgb):
    return "#%02x%02x%02x" % rgb


def _theme_css():
    """Each palette as CSS variables on `body.<theme>`."""
    rules = []
    for theme, palette in PALETTES.items():
        values = "; ".join(f"--{name}: {_css_colour(rgb)}"
                           for name, rgb in palette.items())
        rules.append(f"body.{theme} {{ {values}; }}")
    return "\n".join(rules)


_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Conversation</title>
<style>
%(themes)s
body { font: -apple-system-body; margin: 12px;
       background: var(--bg); color: var(--text); }
h2, h3, h4 { font-size: 1em; margin: 1.2em 0 0.3em; }
.t-claude { color: var(--claude); }
.t-you { color: var(--you); }
.t-meta { color: var(--meta); }
.t-error { color: var(--error); }
.plain, pre { white-space: pre-wrap; }
pre { background: var(--field); padding: 8px; }
a { color: var(--you); }
mark { background: var(--you); color: var(--bg); }
table { border-collapse: collapse; }
th, td { border: 1px solid var(--meta); padding: 2px 6px; text-align: left; }
%(visibility)s
</style></head>
<body class="%(classes)s"><div id="chat">%(messages)s</div>
<script>
const chat = document.getElementById("chat");
function add(html, follow) {
  chat.insertAdjacentHTML("beforeend", html);
  if (follow) chat.lastElementChild.scrollIntoView({block: "end"});
}
function clearAll() { found = null; chat.replaceChildren(); }
function setBody(classes) { document.body.className = classes; }
function toEnd() {
  if (chat.lastElementChild) chat.lastElementChild.scrollIntoView({block: "end"});
}
function go(index) {
  const message = document.getElementById("m" + index);
  if (!message) return;
  const heading = message.querySelector("h2, h3, h4");
  heading.focus();
  heading.scrollIntoView({block: "start"});
}
function post(text) { window.%(handler)s.postMessage(text); }
function messageOf(node) {
  const el = node && (node.nodeType === 1 ? node : node.parentElement);
  const message = el && el.closest(".message");
  return message ? message.id.slice(1) : "";
}

// The app copies, from its own copy of the message: a SetPage document is
// not a secure origin, so the page has no dependable clipboard.
chat.addEventListener("click", event => {
  const button = event.target.closest("button.copy");
  if (!button) return;
  post("copy " + messageOf(button) + " " + button.dataset.code);
});

// VoiceOver moving into the page gives the web view the keyboard without wx
// hearing of it, so the page says when it has it.
window.addEventListener("focus", () => post("inside 1"));
window.addEventListener("blur", () => post("inside 0"));
// Tab from where the user is reading. WebKit starts Tab from the top of the
// page unless focus is on something in the tab order, so Tab from the latest
// reply goes to the first Copy buttons in the conversation. That happens
// with focus on a message heading or a Find
// match, and with focus on nothing, once VoiceOver has moved on, when the
// selection, which follows VoiceOver's cursor, says where. From there, Tab
// goes to the next button or link after it, or leaves the page when there is
// none; from a button or link, WebKit's own order is already right.
document.addEventListener("keydown", event => {
  if (event.key !== "Tab" || event.altKey || event.ctrlKey || event.metaKey)
    return;
  let here = document.activeElement;
  if (!here || here === document.body || !chat.contains(here))
    here = getSelection().anchorNode;
  if (!here || !chat.contains(here)) return;
  const stops = [...chat.querySelectorAll("button, a[href]")]
    .filter(el => el.checkVisibility());
  if (stops.includes(here)) return;
  const back = event.shiftKey;
  const side = back ? Node.DOCUMENT_POSITION_PRECEDING
                    : Node.DOCUMENT_POSITION_FOLLOWING;
  const after = stops.filter(el => here.compareDocumentPosition(el) & side);
  event.preventDefault();
  const next = back ? after[after.length - 1] : after[0];
  if (next) next.focus();
  else post(back ? "tabout back" : "tabout");
});
// Each focus move inside the page, for the focus log: wx sees none of them.
document.addEventListener("focusin", event => {
  const el = event.target;
  const code = el.dataset && el.dataset.code !== undefined
    ? " code " + el.dataset.code : "";
  post("focus " + (messageOf(el) || "-") + " " + el.tagName.toLowerCase() + code);
});

// VoiceOver moves the selection with its cursor, not document.activeElement
// (webview_measure.py), so the selection says which message is being read.
let here = "";
document.addEventListener("selectionchange", () => {
  const sel = getSelection();
  // A lost selection (none at all) is not VoiceOver moving off the match.
  if (found && sel.anchorNode && !found.contains(sel.anchorNode)) unmark();
  const now = messageOf(sel.anchorNode);
  if (now !== here) { here = now; post("here " + now); }
});

// Find. The text shown, in order, with "\\n" between blocks and lines, so a
// match never runs from one into the next. Hidden messages and the Copy
// buttons are left out.
const BLOCKS = new Set(["P", "LI", "PRE", "TD", "TH", "H2", "H3", "H4", "BR",
                        "DIV", "TABLE", "UL", "OL"]);
function shownText() {
  const nodes = [];
  let text = "";
  const walk = document.createTreeWalker(chat,
    NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {acceptNode: node => {
      if (node.nodeType === 3) return NodeFilter.FILTER_ACCEPT;
      if (node.matches("button") || !node.checkVisibility())
        return NodeFilter.FILTER_REJECT;
      return BLOCKS.has(node.tagName) ? NodeFilter.FILTER_ACCEPT
                                      : NodeFilter.FILTER_SKIP;
    }});
  for (let node; (node = walk.nextNode());) {
    if (node.nodeType === 1) { text += "\\n"; continue; }
    nodes.push({node, start: text.length});
    text += node.data;
  }
  return {nodes, text};
}
// Where to search from, as an offset into shownText, or null for the top:
// the match still marked, or else the selection, which follows VoiceOver.
function selectionOffset(shown) {
  const sel = getSelection();
  let node = sel.anchorNode, offset = sel.anchorOffset;
  if (found) [node, offset] = [found, 0];
  if (!node || !chat.contains(node)) return null;
  const point = document.createRange();
  point.setStart(node, offset);
  for (const entry of shown.nodes) {
    if (entry.node === node) return entry.start + offset;
    if (point.comparePoint(entry.node, 0) >= 0) return entry.start;
  }
  return shown.text.length;
}
function pointAt(shown, offset, end) {
  let n = shown.nodes.length - 1;
  while (n > 0 && (end ? shown.nodes[n].start >= offset
                       : shown.nodes[n].start > offset)) n--;
  return [shown.nodes[n].node, offset - shown.nodes[n].start];
}
// The match is marked and focused, which VoiceOver reads. The mark goes
// when VoiceOver's cursor leaves it: while focus is on it, VoiceOver treats
// the page as text, the arrows moving by character and line and Quick Nav's
// heading keys doing nothing.
let found = null;
function unmark() {
  if (!found) return;
  const mark = found, parent = mark.parentNode;
  found = null;
  if (!parent) return;
  mark.replaceWith(...mark.childNodes);
  parent.normalize();
}
function find(needle, forward) {
  let shown = shownText();
  const from = selectionOffset(shown);
  unmark();
  shown = shownText();
  const text = shown.text.toLowerCase(), want = needle.toLowerCase();
  let at;
  if (forward) {
    at = text.indexOf(want, from === null ? 0 : from + 1);
    if (at < 0) at = text.indexOf(want);
  } else {
    at = from === null || from === 0 ? -1 : text.lastIndexOf(want, from - 1);
    if (at < 0) at = text.lastIndexOf(want);
  }
  if (!want || at < 0) { post("notfound"); return; }
  const range = document.createRange();
  range.setStart(...pointAt(shown, at, false));
  range.setEnd(...pointAt(shown, at + want.length, true));
  const mark = document.createElement("mark");
  mark.tabIndex = -1;
  mark.append(range.extractContents());
  range.insertNode(mark);
  found = mark;
  mark.addEventListener("blur", unmark);
  mark.focus();
  mark.scrollIntoView({block: "center"});
}
window.%(handler)s.postMessage("ready");
</script></body></html>"""


class WebTranscript(TranscriptBase):
    def __init__(self, parent, on_send, on_stop, theme="light",
                 on_copy_code=None, on_code_list=None):
        # A focus move asked for while the window was hidden, made when it is
        # next activated (see `_focus`), and the message whose heading then
        # takes focus in the page.
        self._wanted = None
        self._wanted_message = None
        # Scripts waiting for the page, and what runs once it is ready.
        self._ready = False
        self._queued = []
        self._then = None
        # The message holding the page's selection, which follows
        # VoiceOver's cursor, or None.
        self._here = None
        # Whether the page has the keyboard (`_reading`).
        self._inside = False
        super().__init__(parent, on_send, on_stop, theme, on_copy_code,
                         on_code_list)

        self.view.AddScriptMessageHandler(_HANDLER)
        self.view.Bind(wx.html2.EVT_WEBVIEW_SCRIPT_MESSAGE_RECEIVED,
                       self._on_page_message)
        self.view.Bind(wx.EVT_WINDOW_DESTROY, self._on_view_destroy)
        self.view.Bind(wx.html2.EVT_WEBVIEW_NAVIGATING, self._on_navigating)
        self.view.Bind(wx.html2.EVT_WEBVIEW_NEWWINDOW, self._on_new_window)

        self._paint()
        self._load()

    def _make_view(self, panel):
        self.view = wx.html2.WebView.New(panel)
        return self.view

    # ---- the page --------------------------------------------------------

    def _classes(self):
        return (f"{self._theme} "
                + chat_html.body_classes(self._model.detail,
                                         self._model.show_thinking))

    def _message_html(self, index):
        return chat_html.message(self._model.messages[index], index)[0]

    def _page(self):
        """The whole page, every message in it, shown or not."""
        return _PAGE % {
            "themes": _theme_css(),
            "visibility": chat_html.visibility_css(),
            "classes": self._classes(),
            "messages": "".join(self._message_html(n)
                                for n in range(len(self._model.messages))),
            "handler": _HANDLER,
        }

    def _load(self):
        """Draw the page whole. Scripts wait until it says it is ready."""
        self._ready = False
        self._queued = []
        self._here = None
        self._inside = False
        self.view.SetPage(self._page(), "")

    def _run(self, script):
        if self._ready:
            self.view.RunScriptAsync(script)
        else:
            self._queued.append(script)

    def _call(self, function, *args):
        self._run(f"{function}({', '.join(json.dumps(a) for a in args)})")

    def _on_page_message(self, event):
        """From the page: "ready" once it has loaded, "here <message>" as
        the selection moves, "inside 1" or "inside 0" as the page gains and
        loses the keyboard, "focus <message> <element>" for the focus
        log, "tabout" or "tabout back" when Tab leaves the page,
        "copy <message> <block>" from a Copy button, and "notfound" from
        Find."""
        kind, _, rest = event.GetString().partition(" ")
        words = rest.split()
        if kind == "copy" and len(words) == 2 and all(w.isdigit() for w in words):
            wx.CallAfter(self._copy_block, int(words[0]), int(words[1]))
        elif kind == "here":
            self._here = int(rest) if rest.isdigit() else None
            if self._report is not None:
                self._report("chat", {"what": "here", "message": self._here})
        elif kind == "inside":
            self._inside = rest == "1"
        elif kind == "tabout":
            # Tab past the page's last stop, or Shift+Tab past its first.
            flags = (wx.NavigationKeyEvent.IsBackward if rest == "back"
                     else wx.NavigationKeyEvent.IsForward)
            wx.CallAfter(self.view.Navigate, flags)
        elif kind == "focus":
            if self._report is not None and len(words) >= 2:
                self._report("chat", {"what": "pagefocus",
                                      "message": words[0],
                                      "element": " ".join(words[1:])})
        elif kind == "notfound":
            wx.CallAfter(self._not_found)
        elif kind == "ready":
            self._ready_now()

    def _copy_block(self, message, block):
        """Copy code block `block` of message `message`, taken from the
        model, never from the page."""
        try:
            msg = self._model.messages[message]
            text = chat_html.message(msg, message)[1][block]
        except IndexError:
            return
        self._on_copy_code(text, True)

    def _ready_now(self):
        self._ready = True
        queued, self._queued = self._queued, []
        for script in queued:
            self.view.RunScriptAsync(script)
        then, self._then = self._then, None
        if then:
            # Out of the page's callback: a script run from inside it comes
            # back undefined.
            wx.CallAfter(then)

    def _on_view_destroy(self, event):
        # wx (3.3.3) leaves the handler registered with WebKit when the view
        # is destroyed, and a message the page posts afterwards, such as
        # "ready" from a page still loading, reaches the freed view and
        # crashes the process.
        if event.GetEventObject() is self.view:
            self.view.RemoveScriptMessageHandler(_HANDLER)
        event.Skip()

    def _on_navigating(self, event):
        url = event.GetURL()
        if url.startswith("about:"):
            # The page itself, from SetPage.
            return
        event.Veto()
        self._open(url)

    def _on_new_window(self, event):
        self._open(event.GetURL())

    def _empty_view(self):
        self._call("clearAll")

    def _refresh_view(self):
        """The body classes after a theme or filter change. The model is
        placed again, so the lists and `newest_shown` follow the filter."""
        self._model.layout()
        self._call("setBody", self._classes())

    # ---- focus -----------------------------------------------------------

    def _focus(self, ctrl, message=None):
        """Focus `ctrl`, and in the page the heading of message `message`,
        or if the window is hidden or behind one of its own dialogs, when it
        is next active. SetFocus activates a hidden window, and behind a
        dialog it takes the keyboard away from the dialog."""
        top = self.widget.GetTopLevelParent()
        if top.IsShown() and not chrome.behind_a_modal(top):
            self._land(ctrl, message)
            return True
        self._wanted, self._wanted_message = ctrl, message
        return False

    def _land(self, ctrl, message):
        ctrl.SetFocus()
        if message is not None:
            wx.CallLater(_HEADING_DELAY_MS, self._call, "go", message)

    def _on_activate(self, event):
        if event.GetActive():
            self.end_quiet()
            wanted = (self._wanted, self._wanted_message)
            self._wanted = self._wanted_message = None
            wx.CallAfter(self._settle_focus, *wanted)
        event.Skip()

    def _settle_focus(self, ctrl, message=None):
        """Focus `ctrl` if one was asked for while hidden, otherwise keep
        focus inside the panel (`_keep_focus_inside`)."""
        # Queued by activation, so the window can be destroyed before it runs.
        if not self.widget:
            return
        if chrome.behind_a_modal(self.widget.GetTopLevelParent()):
            if ctrl is not None:
                self._wanted, self._wanted_message = ctrl, message
            return
        if ctrl is not None:
            self._land(ctrl, message)
            return
        self._keep_focus_inside()

    def _go_to(self, pos):
        """Focus the heading of the message placed at `pos`, or the page
        when there is none."""
        index = self._model.message_at(pos) if pos is not None else None
        self._focus(self.view, index)

    # ---- keys ------------------------------------------------------------

    def _on_char_hook(self, event):
        # ControlDown is Command on a Mac.
        key = event.GetKeyCode()
        command = event.ControlDown() and not (event.AltDown() or event.ShiftDown())
        if self._report is not None:
            focus = wx.Window.FindFocus()
            self._report("chat", {"what": "key",
                                  "active": focus.GetName() if focus else None,
                                  "key": ("cmd+" if command else "")
                                  + ("char" if 32 < key < 256 and not command
                                     else str(key))})
            if key == wx.WXK_TAB:
                wx.CallLater(_RESPONDER_AFTER_MS, self._report_responder)
        # The two moves wait until the key is handled: focus moved from
        # inside the message box's own key handling stays in the box.
        if key == wx.WXK_TAB and not command and self._stranded():
            self.msg.SetFocus()
        elif command and key == ord("E"):
            wx.CallAfter(self.focus_input)
        elif command and key == ord("R"):
            wx.CallAfter(self.focus_response)
        elif (key < 128 and chr(key) in _LETTERS
              and not (event.ControlDown() or event.AltDown())
              and wx.Window.FindFocus() in (self.send, self.stop)):
            self._enter(chr(key), event.ShiftDown())
        else:
            event.Skip()

    def _report_responder(self):
        """Where the keyboard really is after a Tab: AppKit can take it from
        the web view after wx has given it there."""
        if self._report is None or not self.widget:
            return
        focus = wx.Window.FindFocus()
        self._report("chat", {
            "what": "responder",
            "active": focus.GetName() if focus else None,
            "system": chat_control.first_responder(self.widget)})

    def _stranded(self):
        """Focus is on a panel or the window itself, where Tab goes nowhere:
        macOS leaves it there when the web view gives up first responder,
        as it can just after Tab from Stop puts focus on it."""
        focus = wx.Window.FindFocus()
        return (focus is None or isinstance(focus, wx.Panel)
                or focus is self.widget.GetTopLevelParent())

    def _enter(self, letter, latest):
        """A letter from Send or Stop: the first of its messages, or the
        latest with Shift, as Windows' letters move in from outside the
        transcript. Inside the page VoiceOver's own keys move on."""
        find_stops, none_left = _LETTERS[letter]
        stops = find_stops(self._model)
        if not stops:
            self._say(none_left, announce.MOST_RECENT, "navigation")
            return
        self._go_to(stops[-1 if latest else 0][0])

    # ---- the message being read ------------------------------------------

    def _reading(self):
        """Whether the keyboard is in the page."""
        return self._inside or wx.Window.FindFocus() is self.view

    def _message_being_read(self):
        """The message VoiceOver is reading in the page, or None when focus
        is elsewhere: the lists then take the latest message with any."""
        return self._here if self._reading() else None

    # ---- find ------------------------------------------------------------

    def find(self):
        """Ask what to find, and move to its next match from where VoiceOver
        is reading, or from the top."""
        asked = []

        def on_find(needle):
            self._needle = needle
            asked.append(needle)

        dlg = FindDialog(self.widget.GetTopLevelParent(), self._needle, on_find)
        try:
            dlg.ShowModal()
        finally:
            dlg.Destroy()
        if asked:
            # Once focus is back from the dialog.
            wx.CallAfter(self._find_in_page, 1)

    def find_again(self, direction):
        """The next or previous match for the last search, or the Find
        dialog if there has been none."""
        if not self._needle:
            self.find()
        else:
            self._find_in_page(direction)

    def _find_in_page(self, direction):
        """The page first, then the match, as with the headings: VoiceOver
        stops on the web area if both are focused in the same turn."""
        if self._focus(self.view):
            wx.CallLater(_HEADING_DELAY_MS, self._call, "find", self._needle,
                         direction > 0)

    # ---- public API ------------------------------------------------------

    def append(self, speaker, text):
        """Add a message. Returns its body as it is to be spoken, which is
        the body as it is shown."""
        self._model.add(speaker, text)
        index = len(self._model.messages) - 1
        # Kept in view unless the user is reading in the page.
        self._call("add", self._message_html(index), not self._reading())
        return self._model.messages[-1].spoken

    def append_many(self, messages, done_text="", then=None):
        """Draw `(speaker, text)` pairs, for a resumed conversation, as one
        page, shown from its end. `then` runs once the page is ready."""
        self._model.extend(messages)
        self._model.layout()

        def loaded():
            # Scrolled, not focused: focus moving now would silence what is
            # said about the load (`history_load`).
            self._call("toEnd")
            if done_text:
                self.announce(done_text)
            if then:
                then()

        self._then = loaded
        self._load()

    def focus_response(self):
        self._report_app("focus_response")
        self._go_to(self._model.response_start())

    def focus_last(self):
        """Move focus to the most recent message of any kind."""
        self._report_app("focus_last")
        placed = self._model.placed
        self._go_to(placed[-1].start if placed else None)
