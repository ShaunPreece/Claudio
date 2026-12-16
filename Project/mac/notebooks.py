"""macOS's tabbed page control (`ui.notebooks`). An NSTabView has no key of
its own for changing tab, so the dialog's key hook gives it Command+Shift+]
and Command+Shift+[, as in most Mac apps, which also work without Shift.
Control+Tab never reaches it: macOS takes it to move to the next control.
Focus goes to the tab row, so VoiceOver says which tab is now showing."""

import objc
import wx


_NEXT = (ord("]"), ord("}"))
_PREVIOUS = (ord("["), ord("{"))


class Notebook(wx.Notebook):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.GetTopLevelParent().Bind(wx.EVT_CHAR_HOOK, self._on_char_hook)

    def _on_char_hook(self, event):
        # On a Mac wx reports Command as Control; RawControlDown is the
        # Control key itself.
        key = event.GetKeyCode()
        command = event.CmdDown() and not event.RawControlDown()
        if event.AltDown() or not command or not self.GetPageCount():
            event.Skip()
        elif key in _NEXT:
            self._advance(True)
        elif key in _PREVIOUS:
            self._advance(False)
        else:
            event.Skip()

    def _advance(self, forward):
        # wx's Mac notebook focuses the new page whenever the tab changes
        # (wxNotebook::ChangePage calls its SetFocus, and a Python override
        # of SetFocus is never called from there), so VoiceOver reads the
        # page's first control before the tab. A disabled page has no
        # control that can take focus, so the new page is disabled for the
        # change, and focus stays on the tab row. Enabling it again restores
        # each control's own state.
        count = self.GetPageCount()
        new = (self.GetSelection() + (1 if forward else -1)) % count
        page = self.GetPage(new)
        if wx.Window.FindFocus() is not self:
            self.SetFocus()
        page.Disable()
        try:
            self.AdvanceSelection(forward)
        finally:
            page.Enable()
        self._keep_first_responder()

    def _keep_first_responder(self):
        """THE DISABLED PAGE REFUSES wx's FOCUS, AND AppKit THEN MAKES THE
        WINDOW ITSELF FIRST RESPONDER. VoiceOver stays on the tab row, but
        no control has the keyboard, so the next Command+] reaches no key
        hook and does nothing until the user moves into the page. The tab
        row is put back as first responder."""
        view = objc.objc_object(c_void_p=self.GetHandle())
        window = view.window()
        if window is not None and window.firstResponder() is not view:
            window.makeFirstResponder_(view)
