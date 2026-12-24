"""The conversation on Windows: a read-only rich edit transcript, the message
box, Send and Stop (`ui.transcript_base`).

The transcript is drawn from a `chat.model.Transcript` as RTF, never edited in
place, so a filter or theme change redraws it and the caret goes back to the
same message. Speech is UIA notifications (`ui.announce`), raised only
while the window is active: a Claudio in the background is silent apart from
its audio cues.

Keys. In the transcript, Enter opens the link at the caret or copies the code
there, and Ctrl+C with nothing selected copies the code or the link's address.
The letter keys (`LETTERS`) move to the next stop and with Shift the previous
one, from the transcript or from Send and Stop, which moves focus in; the
message box types the letter.
Ctrl+E goes to the message box and Ctrl+R to the latest reply, from anywhere
in the window. Every other shortcut is an ordinary menu accelerator.
"""

import wx

import settings
import sounds
from chat.model import Transcript
from ui import announce, chat_control, dark_mode
from ui import window_chrome as chrome
from ui.find_dialog import FindDialog
from ui.transcript_base import LETTERS, PALETTES, TranscriptBase


# While Narrator runs, a caret move made here raises no notification, because
# Narrator reads the move itself and a notification on top is heard twice. No
# processing value or timing stops that. NVDA and JAWS read nothing for a
# caret move made by code. On by default; the setting exists so a change in
# Narrator can be answered by the user without waiting for an update:
# `settings.NARRATOR_QUIET_CARET`.

# Entering the transcript, NVDA reads the line at the caret with its focus
# announcement, while JAWS reads only "edit, read only, contains text" and
# Narrator only the control's name. So while either runs, the line is raised
# after focus moves. On by default, and a setting for the same reason:
# `settings.ENTRY_LINE`.

# Both switches as App settings offers them, (setting, label).
READER_SWITCHES = [
    (settings.NARRATOR_QUIET_CARET,
     "When &Narrator is running, let it read caret moves in the conversation "
     "by itself"),
    (settings.ENTRY_LINE,
     "When &JAWS or Narrator is running, read the line at the caret on "
     "moving into the conversation"),
]


def reader_rules():
    """(the reader reads caret moves made by code in a rich edit, it needs
    the line raised on moving in), checked at each move: readers are often
    started and stopped mid-session."""
    running = chat_control.running_readers()
    return ("narrator" in running and settings.NARRATOR_QUIET_CARET.get(),
            bool(running) and settings.ENTRY_LINE.get())


class NativeTranscript(TranscriptBase):
    def __init__(self, parent, on_send, on_stop, theme="light",
                 on_copy_code=None, on_code_list=None):
        # A focus move asked for while the window was hidden, made when it is
        # next activated (see `_focus`).
        self._wanted = None
        super().__init__(parent, on_send, on_stop, theme, on_copy_code,
                         on_code_list)
        chat_control.prepare(self.chat)
        self.chat.Bind(wx.EVT_TEXT_URL, self._on_link_mouse)
        self.chat.Bind(wx.EVT_KEY_DOWN, self._on_chat_key)
        self._paint()

    def _make_view(self, panel):
        self.chat = wx.TextCtrl(
            panel, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2)
        return self.chat

    # ---- drawing ---------------------------------------------------------

    def _style(self):
        """The face, size and colours `chat_control` draws runs in."""
        font = self.chat.GetFont()
        return (font.GetFaceName(), font.GetFractionalPointSize(),
                PALETTES[self._theme])

    def _append_runs(self, runs, links):
        """Add `runs` at the end without moving the caret, which would drag
        a reader partway through the transcript down to the new message."""
        chat = self.chat
        chat.Freeze()
        try:
            chat_control.append(chat, runs, *self._style(), links)
        finally:
            chat.Thaw()
        if wx.Window.FindFocus() is not chat:
            chat.ShowPosition(self._model.placed[-1].start)

    def _refresh_view(self, index=None):
        """Draw the whole transcript from the model, the caret at the start of
        message `index`, or of the message it was in."""
        if index is None:
            index = self._model.message_at(self._caret())
        runs = self._model.layout()
        chat = self.chat
        chat.Freeze()
        try:
            chat_control.replace(chat, runs, *self._style(), self._model.links)
            caret = self._model.start_of(index) if index is not None else 0
            chat.SetInsertionPoint(caret)
            chat.ShowPosition(caret)
        finally:
            chat.Thaw()

    def _paint_view(self, palette):
        dark_mode.theme_live_controls((self.chat,))
        self.chat.SetBackgroundColour(wx.Colour(*palette["bg"]))

    def _empty_view(self):
        self.chat.SetValue("")

    def _say_line(self, line):
        self._say(line, announce.MOST_RECENT, "navigation")

    # ---- focus and the caret ---------------------------------------------

    def _reading(self):
        return wx.Window.FindFocus() is self.chat

    def _caret(self):
        # The start, as a selection leaves the caret at its end.
        return self.chat.GetSelection()[0]

    def _message_being_read(self):
        """The message at the transcript's caret, or None when focus is
        elsewhere: the lists then take the latest message with any."""
        if not self._reading():
            return None
        return self._model.message_at(self._caret())

    def _focus(self, ctrl):
        """Focus `ctrl`, or if the window is hidden or behind one of its own
        dialogs, when it is next active. SetFocus activates a hidden window,
        and the user lands somewhere nobody can see, where every key goes
        nowhere; behind a dialog it takes the keyboard away from the dialog,
        which is left open and unannounced."""
        top = self.widget.GetTopLevelParent()
        if top.IsShown() and not chrome.behind_a_modal(top):
            ctrl.SetFocus()
            return True
        self._wanted = ctrl
        return False

    def _on_activate(self, event):
        if event.GetActive():
            self.end_quiet()
            ctrl, self._wanted = self._wanted, None
            wx.CallAfter(self._settle_focus, ctrl)
        event.Skip()

    def _settle_focus(self, ctrl):
        """Focus `ctrl` if one was asked for while hidden, otherwise keep
        focus inside the panel (`_keep_focus_inside`)."""
        # Queued by activation, so the window can be destroyed before it runs.
        if not self.widget:
            return
        if chrome.behind_a_modal(self.widget.GetTopLevelParent()):
            # Activated while a dialog of its own is open: the frame passes
            # the activation on (`MainFrame._on_activate_app`), and the focus
            # waits for the dialog to close.
            if ctrl is not None:
                self._wanted = ctrl
            return
        if ctrl is not None:
            ctrl.SetFocus()
            return
        self._keep_focus_inside()

    def _line_at(self, pos):
        """The transcript's line holding `pos`, as a reader reads it."""
        _ok, _column, line = self.chat.PositionToXY(pos)
        return self.chat.GetLineText(line)

    def _move_caret(self, pos, line=None, entering=None):
        """Put the caret at `pos`, focusing the transcript, and have `line`
        read once: by default the speaker line of the message there.
        `entering` says focus has just come in, as it has from a dialog
        even when it lands back on the transcript.

        From outside the transcript the caret always moves before focus.
        NVDA reads the line at the caret when focus arrives, so nothing is
        raised; JAWS and Narrator read no line on focus, so the line is raised
        after focus moves. Focus first and the caret after does not do for
        Narrator: a caret move landing while it handles the focus event is
        dropped, and "Chat" then comes alone about half the time. Inside the
        transcript Narrator reads the move itself and the others need a
        notification."""
        if line is None:
            line = self._model.messages[self._model.message_at(pos)].display
        if entering is None:
            entering = not self._reading()
        narrator, line_on_entry = reader_rules()
        self.chat.SetInsertionPoint(pos)
        self.chat.ShowPosition(pos)
        if entering:
            if self._focus(self.chat) and line_on_entry:
                # After the reader has had the focus event, so the line
                # follows its description of the control rather than racing it.
                wx.CallAfter(self._say_line, line)
        elif not narrator:
            self._say_line(line)

    def _jump(self, letter, direction):
        """From inside the transcript, the next or previous of `letter`'s
        stops from the caret. From outside it, the first or with Shift the
        latest, as browse mode wraps from the message box: counted from a
        caret left behind, Shift could find nothing before it."""
        find_stops, none_left = LETTERS[letter]
        stops = find_stops(self._model)
        if not self._reading():
            stop = (stops[0] if direction > 0 else stops[-1]) if stops else None
        else:
            here = self._caret()
            stop = (Transcript.next_stop(stops, here) if direction > 0
                    else Transcript.previous_stop(stops, here))
        if stop is None:
            self._say(none_left, announce.MOST_RECENT, "navigation")
        else:
            self._move_caret(*stop)

    # ---- keys ------------------------------------------------------------

    def _on_char_hook(self, event):
        key = event.GetKeyCode()
        ctrl, alt, shift = event.ControlDown(), event.AltDown(), event.ShiftDown()
        focus = wx.Window.FindFocus()
        if self._report is not None:
            # A printable key without Ctrl or Alt is typing, logged as "char"
            # so no message text reaches the file.
            name = "char" if 32 < key < 256 and not (ctrl or alt) else str(key)
            self._report("chat", {"what": "key", "active": focus.GetName() if focus else None,
                                  "key": ("ctrl+" if ctrl else "") + ("alt+" if alt else "")
                                  + ("shift+" if shift else "") + name})
        if ctrl and not (alt or shift) and key == ord("E"):
            self.focus_input()
        elif ctrl and not (alt or shift) and key == ord("R"):
            self.focus_response()
        elif (key < 128 and chr(key) in LETTERS and not (ctrl or alt)
              and focus in (self.chat, self.send, self.stop)):
            self._jump(chr(key), -1 if shift else 1)
        elif focus is self.chat and self._is_stray_key(key, ctrl or alt):
            sounds.play("not_here")
        else:
            event.Skip()

    @staticmethod
    def _is_stray_key(key, modified):
        """Whether `key`, pressed in the transcript, is typing that does
        nothing there: a character the read-only transcript ignores, usually
        a message typed after reading with the keyboard still in the
        conversation. The screen reader echoes it as if it had been typed,
        so the cue is the only sign it went nowhere. The quick navigation
        letters (`LETTERS`) answer for themselves and are never stray."""
        return (not modified and 32 <= key < 127
                and chr(key).upper() not in LETTERS)

    def _on_chat_key(self, event):
        key = event.GetKeyCode()
        bare = not (event.ControlDown() or event.AltDown() or event.ShiftDown())
        if key in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER) and bare:
            self._activate()
        elif (key == ord("C") and event.ControlDown()
              and not (event.AltDown() or event.ShiftDown())
              and self.chat.GetSelection()[0] == self.chat.GetSelection()[1]):
            self._copy_at_caret()
        else:
            event.Skip()

    # ---- links and code --------------------------------------------------

    def _activate(self):
        """Enter in the transcript: open the link at the caret, or copy the
        code there."""
        here = self._caret()
        link = self._model.link_at(here)
        if link:
            self._open(link.item.url)
        elif self._model.code_at(here):
            self._copy_at_caret()
        else:
            self._say("Nothing to open or copy here", announce.MOST_RECENT, "navigation")

    def _copy_at_caret(self):
        here = self._caret()
        code = self._model.code_at(here)
        link = self._model.link_at(here)
        if code:
            self._on_copy_code(code.item.text, code.item.block)
        elif link:
            self._on_copy_code(link.item.url, False)
        else:
            self._say("Nothing selected, and no code or link here",
                      announce.MOST_RECENT, "copy")

    def _on_link_mouse(self, event):
        if event.GetMouseEvent().LeftUp():
            link = self._model.link_at(event.GetURLStart())
            if link:
                self._open(link.item.url)
        event.Skip()

    # ---- find ------------------------------------------------------------

    def _match(self, direction):
        """Where the next or previous match for the last search starts,
        counted from the caret and wrapping round, or None if there is none."""
        found = self._model.matches(self._needle)
        if not found:
            return None
        here = self._caret()
        if direction > 0:
            match = Transcript.next_stop(found, here) or found[0]
        else:
            match = Transcript.previous_stop(found, here) or found[-1]
        return match[0]

    def find(self):
        """Ask what to find, and move to its next match from the caret.

        The caret moves while the dialog is still open, so focus coming back
        lands on the match: NVDA reads the line at the caret as focus
        arrives, and a caret move made after that would be read as well."""
        landed = []

        def on_find(needle):
            self._needle = needle
            pos = self._match(1)
            if pos is not None:
                self.chat.SetInsertionPoint(pos)
                self.chat.ShowPosition(pos)
            landed.append(pos)

        dlg = FindDialog(self.widget.GetTopLevelParent(), self._needle, on_find)
        try:
            dlg.ShowModal()
        finally:
            dlg.Destroy()
        if not landed:
            return
        if landed[0] is None:
            # After focus is back, as the window is silent while not active.
            wx.CallAfter(self._not_found)
        else:
            self._move_caret(landed[0], self._line_at(landed[0]), entering=True)

    def find_again(self, direction):
        """F3 and Shift+F3: the next or previous match for the last search,
        or the Find dialog if there has been none."""
        if not self._needle:
            self.find()
            return
        pos = self._match(direction)
        if pos is None:
            self._not_found()
        else:
            self._move_caret(pos, self._line_at(pos))

    # ---- public API ------------------------------------------------------

    def append(self, speaker, text):
        """Add a message. Returns its body as it is to be spoken, which is
        the body as it is shown."""
        before = len(self._model.links)
        runs = self._model.add(speaker, text)
        if runs:
            self._append_runs(runs, self._model.links[before:])
        return self._model.messages[-1].spoken

    def append_many(self, messages, done_text="", then=None):
        """Draw `(speaker, text)` pairs, for a resumed conversation, with the
        caret on the last message. `then` is called once the window has had
        a turn of its loop, and is where anything that must follow the load
        hangs. Drawn whole, never in part: 1039 messages draw in 0.4 s."""
        self._model.extend(messages)
        self._refresh_view(len(self._model.messages) - 1)
        if done_text:
            self.announce(done_text)
        if then:
            wx.CallAfter(then)

    def focus_response(self):
        self._report_app("focus_response")
        pos = self._model.response_start()
        if pos is None:
            self._focus(self.chat)
        else:
            self._move_caret(pos)

    def focus_last(self):
        """Move focus to the most recent message of any kind."""
        self._report_app("focus_last")
        if self._model.placed:
            self._move_caret(self._model.placed[-1].start)
        else:
            self._focus(self.chat)
