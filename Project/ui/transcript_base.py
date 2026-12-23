"""What both conversations share: the message box, Send and Stop, the reply
queue, the listen lock's state, and the Links and Code lists.

`ui.native_transcript` (a rich edit, on Windows) and `ui.web_transcript` (a
web view, on a Mac) each extend `TranscriptBase` with their view, how they
draw messages into it, how focus reaches it, their keys and Find.
"""

import enum

import wx

from chat.model import Transcript
from chat.speech import CHUNK_GAP_MS, chunks
from system_names import RETURN_KEY
from ui import announce, chat_control, choice_dialog, control_names, dark_mode
from ui import window_chrome as chrome
from ui.browser import is_web_address, open_in_browser


class Away(enum.Enum):
    """What the window says for the listen lock (`TranscriptBase._say`).
    In front, a window speaks through its announcements whatever this is."""
    # The lock is not talking here: nothing is said while not in front.
    NONE = "none"
    # The lock talks to this window: its replies and `announce_away` lines are
    # read through the lock's reader while it is not in front.
    READ = "read"
    # The lock talks to something else: only what the user asks for here
    # (moving through the chat, copying) is spoken.
    QUIET = "quiet"


# The transcript's own quick navigation, which no reader offers in a text
# field: each key's stops, and what is said when there are no more. The
# levels are `chat.model.SPEAKERS`'.
LETTERS = {
    "H": (lambda model: model.message_stops(), "No more messages"),
    "2": (lambda model: model.message_stops(2),
          "No more replies or thinking from Claude"),
    "3": (lambda model: model.message_stops(3), "No more of your messages"),
    "4": (lambda model: model.message_stops(4),
          "No more tool or system messages"),
    "I": (lambda model: model.item_stops(), "No more list items"),
    "L": (lambda model: model.item_stops(firsts=True), "No more lists"),
}

# Measured contrast against "bg": text 18.9:1 light and 14.6:1 dark, and every
# speaker line colour at least 5.1:1.
# "listening" is the message box while the listen lock talks to the window:
# text on it measures 15.3:1 light and 12.3:1 dark.
PALETTES = {
    "light": {"bg": chrome.PANEL_BG["light"], "field": (0xFF, 0xFF, 0xFF),
              "listening": (0xFF, 0xE0, 0xE0),
              "text": (0x11, 0x11, 0x11), "claude": (0x0A, 0x7D, 0x63),
              "you": (0x05, 0x50, 0xB3), "meta": (0x55, 0x55, 0x55),
              "error": (0xB0, 0x00, 0x00)},
    "dark": {"bg": chrome.PANEL_BG["dark"], "field": (0x0F, 0x12, 0x16),
             "listening": (0x4A, 0x14, 0x18),
             "text": (0xE6, 0xE9, 0xEE), "claude": (0x4F, 0xD1, 0xB5),
             "you": (0x8E, 0xC5, 0xFF), "meta": (0x9F, 0xA9, 0xB7),
             "error": (0xFF, 0x9B, 0x9B)},
}

# The Stop button's only two labels. The busy one says what pressing it does,
# because a screen reader on the button is the only place it will be heard.
STOP_IDLE = "Stop"
STOP_BUSY = f"Claude is working. Press {RETURN_KEY} to stop."


def _known_theme(theme):
    return theme if theme in PALETTES else "light"


def _code_item(item):
    """A code item as the Copy code list (`copy_code_dialog`) takes it."""
    return {"text": item.text, "block": item.block}


class TranscriptBase:
    def __init__(self, parent, on_send, on_stop, theme="light",
                 on_copy_code=None, on_code_list=None):
        self._on_send = on_send
        self._on_stop = on_stop
        self._on_copy_code = on_copy_code or (lambda text, block: None)
        self._on_code_list = on_code_list or (lambda items, here: None)
        self._theme = _known_theme(theme)
        # The listen lock is talking to this window (`set_listening`).
        self._listening = False
        self._model = Transcript()
        self._busy = False
        # Reply pieces waiting to be raised, and the timer that raises the next.
        self._pieces = []
        self._pump = None
        # While the listen lock hears the user, a reply waits (`hold_replies`).
        self._held = False
        # The focus log's writer while it is on, else None.
        self._report = None
        # The last text searched for, which F3 and Shift+F3 look for again.
        self._needle = ""
        # Changed only through `read_away`, `go_quiet`, `end_quiet` and
        # `end_away`. `_read_away` speaks a line while `_away` is READ.
        self._away = Away.NONE
        self._read_away = None

        self.widget = panel = wx.Panel(parent)
        chat_label = wx.StaticText(panel, label="Chat:")
        view = self._make_view(panel)
        view.SetName("Chat")
        msg_label = wx.StaticText(panel, label="Message:")
        self.msg = self._new_msg(panel)
        self.send = wx.Button(panel, label="Send")
        self.stop = wx.Button(panel, label=STOP_IDLE)
        self.stop.Disable()
        self._labels = (chat_label, msg_label)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(chat_label, 0, wx.LEFT | wx.RIGHT | wx.TOP, 6)
        sizer.Add(view, 1, wx.EXPAND | wx.ALL, 6)
        sizer.Add(msg_label, 0, wx.LEFT | wx.RIGHT, 6)
        sizer.Add(self.msg, 0, wx.EXPAND | wx.ALL, 6)
        buttons = wx.BoxSizer(wx.HORIZONTAL)
        buttons.Add(self.send, 0, wx.RIGHT, 8)
        buttons.Add(self.stop)
        sizer.Add(buttons, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)
        self._notifier = announce.sink(panel, sizer, "Conversation",
                                       on_destroy=self.hush)
        panel.SetSizer(sizer)
        control_names.name_from_labels(panel)

        panel.Bind(wx.EVT_CHAR_HOOK, self._on_char_hook)
        self.send.Bind(wx.EVT_BUTTON, lambda _e: self._send_draft())
        self.stop.Bind(wx.EVT_BUTTON, lambda _e: self._on_stop())
        self.stop.Bind(wx.EVT_KILL_FOCUS, self._on_stop_blur)
        for ctrl in (view, self.send, self.stop):
            ctrl.Bind(wx.EVT_SET_FOCUS, self._log_focus)
        parent.GetTopLevelParent().Bind(wx.EVT_ACTIVATE, self._on_activate)

    # ---- what each conversation supplies ----------------------------------

    def _make_view(self, panel):
        """The control the messages are shown in, made in `panel`."""
        raise NotImplementedError

    def _paint_view(self, palette):
        """The palette onto the view, after the rest of the panel has it.
        Nothing by default: a view that draws its own colours takes them
        as it redraws."""

    def _refresh_view(self):
        """Show the model again after a theme, detail or Show thinking
        change."""
        raise NotImplementedError

    def _empty_view(self):
        """Take every message out of the view."""
        raise NotImplementedError

    def _reading(self):
        """Whether the keyboard is in the view."""
        raise NotImplementedError

    def _focus(self, ctrl):
        """Focus `ctrl` now, True, or when the window is next active, False."""
        raise NotImplementedError

    def _message_being_read(self):
        """The index of the message the user is reading in the view, or None
        when focus is elsewhere: the lists then take the latest message with
        any."""
        raise NotImplementedError

    def _on_char_hook(self, event):
        raise NotImplementedError

    def _on_activate(self, event):
        raise NotImplementedError

    # ---- the palette and focus ---------------------------------------------

    def _paint(self):
        """The palette onto every control. The buttons and the fields' scroll
        bars and borders take dark_mode's theme, so it has to be set first."""
        palette = PALETTES[self._theme]
        dark_mode.theme_live_controls((self.msg, self.send, self.stop))
        self.widget.SetBackgroundColour(wx.Colour(*palette["bg"]))
        # Each label by hand: a colour set on the panel reaches only the
        # children created after it.
        for label in self._labels:
            label.SetForegroundColour(wx.Colour(*palette["text"]))
        self.msg.SetBackgroundColour(wx.Colour(
            *palette["listening" if self._listening else "field"]))
        self.msg.SetForegroundColour(wx.Colour(*palette["text"]))
        self._paint_view(palette)
        self.widget.Refresh()

    def _keep_focus_inside(self):
        """Put focus on the message box if the window is active and focus is
        on none of these controls: wx restores it to the last one focused,
        and if that has since been disabled it lands on the frame itself,
        where Tab goes nowhere and every reader is lost until something
        moves it."""
        focus = wx.Window.FindFocus()
        top = self.widget.GetTopLevelParent()
        if top.IsActive() and (focus is None or not self.widget.IsDescendant(focus)):
            self.msg.SetFocus()

    # ---- speech ----------------------------------------------------------

    def _say(self, text, processing, activity):
        if self._report is not None:
            self._report("chat", {"what": "live", "region": activity,
                                  "text": text[:300]})
        if not text:
            return
        if self._away is Away.QUIET and activity not in ("navigation", "copy"):
            return
        if self.widget.GetTopLevelParent().IsActive():
            self._notifier.say(text, processing, activity)
        elif (self._away is Away.READ and self._read_away is not None
              and activity in ("reply", "away")):
            # An announcement from a window that is not in front is not read,
            # so the reply goes to the screen reader directly.
            self._read_away(text)

    def _next_piece(self):
        self._pump = None
        if self._pieces and not self._held:
            self._say(self._pieces.pop(0), announce.ALL, "reply")
            self._pump = wx.CallLater(CHUNK_GAP_MS, self._next_piece)

    def _not_found(self):
        self._say(f"Not found: {self._needle}", announce.MOST_RECENT, "navigation")

    def hush(self):
        """Drop the paragraphs of the reply still to be read. They stay in
        the chat."""
        self._pieces = []
        if self._pump is not None:
            self._pump.Stop()
            self._pump = None
        self._notifier.hush()

    def hold_replies(self):
        """The listen lock hears the user talking: a reply that arrives now
        waits until `release_replies`, rather than being read over them."""
        self._held = True

    def release_replies(self):
        """The user has stopped talking: read what waited."""
        self._held = False
        if self._pieces and self._pump is None:
            self._next_piece()

    def announce(self, text):
        """Speak a line without writing it. Not gated on the speech toggle,
        so switching speech off is still confirmed aloud.

        Never raise this just before a focus move: a screen reader drops
        what it has queued when focus moves, so the line is never heard.
        Announce once focus has settled, or not at all."""
        self._say(text, announce.ALL, "status")

    def announce_away(self, text):
        """`announce`, and also heard with the window not in front while the
        lock talks here (`Away.READ`): for news the listen lock's user needs
        from across the room."""
        self._say(text, announce.ALL, "away")

    def announce_reply(self, text):
        """Speak one reply, in whole paragraphs, after any still being read."""
        self._pieces += chunks(text)
        if self._pump is None:
            self._next_piece()

    # ---- the listen lock (see `Away`) -------------------------------------

    def read_away(self, speak):
        """The lock talks to this window: read through `speak(text)` while
        not in front."""
        self._away, self._read_away = Away.READ, speak

    def go_quiet(self):
        """The lock has moved to something else. What is still to be read is
        dropped, and so is reading away: back in this window for a moment,
        the user has not brought the lock with them."""
        self._away, self._read_away = Away.QUIET, None
        self.hush()

    def end_quiet(self):
        """Speak again after `go_quiet`: the window is active, sends a
        prompt, or the lock has ended. Reading away is left as it is."""
        if self._away is Away.QUIET:
            self._away = Away.NONE

    @property
    def reading_away(self):
        """Replies are read while another app is in front (`read_away`)."""
        return self._away is Away.READ

    def end_away(self):
        """Something was typed here, so replies are for this window in front
        only."""
        self._away, self._read_away = Away.NONE, None

    # ---- the focus log -----------------------------------------------------

    def _report_app(self, what):
        if self._report is not None:
            self._report("app", {"what": what})

    def _log_focus(self, event):
        if self._report is not None:
            self._report("chat", {"what": "focusin",
                                  "to": event.GetEventObject().GetName()})
        event.Skip()

    def set_focus_reporter(self, report):
        """Send focus, key and speech events to `report(source, fields)`, or
        stop with None. See focus_log.py."""
        self._report = report

    # ---- the message box, Send and Stop ----------------------------------

    def _on_msg_key(self, event):
        if (event.GetKeyCode() in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER)
                and not event.ShiftDown()):
            self._send_draft()
            return
        event.Skip()

    def _on_msg_focus(self, event):
        # After the default handling, which can put the caret back at 0.
        wx.CallAfter(self._caret_to_end)
        event.Skip()

    def _caret_to_end(self):
        # Queued by a focus event, so the window can be destroyed before it
        # runs.
        if self.msg:
            self.msg.SetInsertionPointEnd()

    def _on_stop_blur(self, event):
        # Disabling a focused button strands focus on a disabled window, so
        # going idle on Stop leaves it enabled until focus moves off it, to
        # another control here. Focus leaving for a dialog comes back to
        # Stop when it closes, and a disabled Stop would leave it on no
        # control at all.
        gaining = event.GetWindow()
        if not self._busy and gaining is not None and self.widget.IsDescendant(gaining):
            wx.CallAfter(self.stop.Disable)
        event.Skip()

    def _new_msg(self, panel):
        """The message box, bound. Made again for each message sent on a
        Mac (`chat_control.empty_sent`)."""
        msg = wx.TextCtrl(panel, style=wx.TE_MULTILINE)
        msg.SetName("Message")
        msg.SetMinSize(wx.Size(-1, msg.GetCharHeight() * 4))
        msg.Bind(wx.EVT_KEY_DOWN, self._on_msg_key)
        msg.Bind(wx.EVT_SET_FOCUS, self._on_msg_focus)
        msg.Bind(wx.EVT_SET_FOCUS, self._log_focus)
        return msg

    def _fresh_msg(self):
        """A new, empty message box in the old one's place."""
        old = self.msg
        new = self._new_msg(old.GetParent())
        old.GetContainingSizer().Replace(old, new)
        new.MoveAfterInTabOrder(old)
        self.msg = new
        self._paint()
        self.widget.Layout()
        return new

    def _send_draft(self):
        text = self.msg.GetValue()
        if not text.strip():
            return
        self.msg = chat_control.empty_sent(self.msg, self._fresh_msg)
        self._on_send(text)

    def draft(self):
        return self.msg.GetValue()

    def set_draft(self, text):
        self.msg.ChangeValue(text)

    def focus_input(self):
        self._report_app("focus_input")
        if self._focus(self.msg):
            self.msg.SetInsertionPointEnd()

    def set_busy(self, busy):
        self._busy = busy
        label = STOP_BUSY if busy else STOP_IDLE
        # An unchanged label is left alone so no name change event is raised.
        if self.stop.GetLabel() != label:
            self.stop.SetLabel(label)
            self.widget.Layout()
        if busy:
            self.stop.Enable()
        elif wx.Window.FindFocus() is not self.stop:
            self.stop.Disable()

    # ---- links and code --------------------------------------------------

    def _open(self, url):
        """Send a link to the user's own browser, and say so: the window does
        not change, so without the line an opened link sounds like a dead
        one."""
        if not is_web_address(url):
            return
        self.announce("Opening the link in your browser." if open_in_browser(url)
                      else "Could not open that link.")

    def choose_link(self):
        """List the links in the message being read, or in the latest reply
        with any, and open the one chosen."""
        anchors, here = Transcript.scoped(self._model.links,
                                          self._message_being_read())
        if not anchors:
            self.announce("No links in this message." if here
                          else "No links in Claude's replies.")
            return
        chosen = choice_dialog.choose(
            self.widget.GetTopLevelParent(),
            "&Links in this message:" if here else "&Links in the latest reply:",
            "Links", [f"{a.item.text}, {a.item.url}" if a.item.text != a.item.url
                      else a.item.url for a in anchors])
        if chosen is not None:
            self._open(anchors[chosen].item.url)

    def request_code_list(self):
        """The code in the message being read, or in the latest reply with
        any, to `on_code_list(items, here)`."""
        anchors, here = Transcript.scoped(self._model.code,
                                          self._message_being_read())
        self._on_code_list([_code_item(a.item) for a in anchors], here)

    # ---- the model -------------------------------------------------------

    def clear(self):
        # Focus leaves before the text does, or it is on a control with
        # nothing in it.
        if self._reading():
            self.focus_input()
        self._model.clear()
        self._empty_view()
        self._pieces = []

    def set_theme(self, theme):
        self._theme = _known_theme(theme)
        self._paint()
        self._refresh_view()

    def set_listening(self, on):
        """Tint the message box while the listen lock talks to this window.
        The tint is never the only sign: the status bar says it too."""
        if on != self._listening:
            self._listening = on
            self._paint()

    def set_detail(self, detail):
        """How much of Claude's working to show: one of `chat.model`'s
        DETAIL_LEVELS."""
        self._model.detail = detail
        self._refresh_view()

    def set_show_thinking(self, on):
        """Keep thinking visible below the full level. Claude sometimes puts
        its answer to the user in thinking, which would otherwise be hidden."""
        self._model.show_thinking = on
        self._refresh_view()

    def newest_shown(self):
        """Whether the message appended last is on screen. The detail level
        can hide Claude's working, and what is hidden is never spoken."""
        return self._model.newest_shown()

    def messages(self):
        """Every message in the conversation, shown or not."""
        return list(self._model.messages)

    def replies(self):
        """Claude's replies in this conversation, as spoken, oldest first."""
        return [m.spoken for m in self._model.messages if m.kind == "claude"]
