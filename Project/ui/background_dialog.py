"""The Tools menu's way in to the Project Launcher and the assistant: a modal
that says what the feature is, what state it is in now, and offers the one
switch.

NOT A CHECK ITEM. A tick box on the menu says only that something is on,
never what. wx ticks a check item before the handler
runs, so a check item that opens a dialog has already told a screen reader
"checked" by the time the user reads what they are agreeing to, and the tick
has to be put back when they close it. An ordinary item ending in an ellipsis
is the Windows convention for "this opens a dialog", and the state is said in
words inside, which carries more than a tick anyway.

Both switches change what starts when the user signs in to the computer, which is
why they explain themselves before acting. Voice input is not here: it is on
by default and belongs to whichever window is in front, so its off switch is
a setting rather than a feature to be turned on. Remote Control, a
per-conversation switch that ends with the conversation, stays an instant
toggle.

ONE NAME PER THING, everywhere the user sees it: the window is "the
Assistant" (Projects menu, Ctrl+Shift+A, title "Claudio Assistant"), the
switch is "the Voice Assistant" (Tools menu, App settings). Two names for one
of them, or one name for both, makes one window sound like two things.
"""

import wx

import background
from ui.text_dialog import TextDialog


class BackgroundFeatureDialog(TextDialog):
    """`ShowModal() == wx.ID_OK` means the user asked for the switch to move."""

    def __init__(self, parent, title, state, about, action, can_act=True,
                 before=None):
        """`before(dialog)`: called as the switch is pressed, False to stay
        in the dialog."""
        super().__init__(
            parent, title, state, f"&About the {title.lower()}:", about,
            (520, 360),
            buttons=((wx.ID_OK, action), (wx.ID_CANCEL, "&Close")),
        )
        if not can_act:
            self.FindWindow(wx.ID_OK).Disable()
        self._before = before
        self.Bind(wx.EVT_BUTTON, self._on_switch, id=wx.ID_OK)

    def _on_switch(self, _event):
        if self._before is None or self._before(self):
            self.EndModal(wx.ID_OK)


def _asked(dialog):
    try:
        return dialog.ShowModal() == wx.ID_OK
    finally:
        dialog.Destroy()


def ask_launcher(parent, on, has_root):
    """Explain the Project Launcher. True if the user asked to switch it."""
    about = (background.LAUNCHER_ABOUT if has_root
             else background.LAUNCHER_NO_ROOT)
    return _asked(BackgroundFeatureDialog(
        parent, "Project Launcher", background.launcher_state(on, has_root),
        about,
        "Turn &off Project Launcher" if on else "Turn &on Project Launcher",
        # Without a projects folder there is nothing to open, so the switch is
        # unreachable rather than missing: the text says what to do first.
        can_act=has_root or on,
    ))


def ask_voice_assistant(parent, on, ask_voice=None):
    """Explain the Voice Assistant. (whether the user asked to switch it, the
    voice they chose for it or None). `ask_voice(parent)`: asked as it is
    switched on, and None from it, for Back, stays in the dialog."""
    from voice import keys

    chosen = []

    def choose_voice(dialog):
        chosen[:] = [ask_voice(dialog)]
        return chosen[0] is not None

    asked = _asked(BackgroundFeatureDialog(
        parent, "Voice Assistant",
        background.ASSISTANT_ON if on else background.ASSISTANT_OFF,
        background.assistant_about(keys.saved(),
                                   background.assistant_download_mb()),
        "Turn &off the Voice Assistant" if on
        else "Turn &on the Voice Assistant",
        before=choose_voice if ask_voice is not None and not on else None,
    ))
    return asked, chosen[0] if asked and chosen else None
