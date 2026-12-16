"""Checks for dark dialogs (`ui/dark_mode.py`): a dialog of every kind of control
for a screen reader to try, and photographs of it. The app's own windows are
photographed in both themes, and their layout measured, by `layout_check.py`.

    .venv\\Scripts\\python.exe DevTools\\dark_controls_check.py
        The sample dialog, dark, for a screen reader. Tab through, change
        things with Space and the arrow keys, then close. Each control's style
        and final state is printed, so what was heard can be checked against
        what was set.
    ... dark_controls_check.py --plain
        The same dialog left light, to compare what the reader says.
    ... dark_controls_check.py --snapshot [--plain]
        Photographs the sample dialog on a hidden desktop, as it opens and
        with every control changed. Takes no focus.
    ... dark_controls_check.py settings [--plain]
        App settings with sample values, dark, for a screen reader. Nothing
        it does is saved.
    ... dark_controls_check.py frame [--plain]
        A window with a menu bar and the main window's five status fields,
        dark, for a screen reader: the menus, NVDA+End and Alt+Space.
    ... dark_controls_check.py --snapshot frame
        Photographs that window, then again after switching it to light while
        it is open. A maximised window photographs black on the hidden desktop.
"""

import os
import sys
import tempfile


HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "Project"), os.path.join(HERE, "..", "tests")]

# After the path is set, through which ui and the tests' helpers are found.
import wx  # noqa: E402

import _window_photo  # noqa: E402
from ui import dark_mode  # noqa: E402
from win import dark_mode as win_dark_mode  # noqa: E402


FOLDER = os.path.join(tempfile.gettempdir(), "claudio-dark-check")
BS_TYPES = {0: "BS_PUSHBUTTON", 1: "BS_DEFPUSHBUTTON", 2: "BS_CHECKBOX",
            3: "BS_AUTOCHECKBOX", 4: "BS_RADIOBUTTON", 5: "BS_3STATE",
            6: "BS_AUTO3STATE", 7: "BS_GROUPBOX", 9: "BS_AUTORADIOBUTTON",
            11: "BS_OWNERDRAW"}


class SampleDialog(dark_mode.ThemedDialog):
    def __init__(self):
        super().__init__(None, title="Dark controls test" if dark_mode.is_dark()
                         else "Light controls test")
        # On a panel, as every Claudio dialog is: wx 3.3.3 asserts when a
        # dialog with a checkbox placed directly on it is destroyed.
        panel = wx.Panel(self)
        intro = wx.StaticText(panel, label=(
            "Tab through these controls, change them with Space and the arrow "
            "keys, then press Close."))
        self.speak = wx.CheckBox(panel, label="&Speak responses")
        self.speak.SetValue(True)
        self.cues = wx.CheckBox(panel, label="Play sound &cues")
        self.unavailable = wx.CheckBox(panel, label="&Unavailable option")
        self.unavailable.Disable()

        theme_box = wx.StaticBox(panel, label="Colour theme")
        self.radios = [
            wx.RadioButton(theme_box, label="Follow &Windows", style=wx.RB_GROUP),
            wx.RadioButton(theme_box, label="&Light"),
            wx.RadioButton(theme_box, label="&Dark"),
        ]
        theme_sizer = wx.StaticBoxSizer(theme_box, wx.VERTICAL)
        for radio in self.radios:
            theme_sizer.Add(radio, 0, wx.ALL, self.FromDIP(4))

        name_label = wx.StaticText(panel, label="&Name:")
        self.name = wx.TextCtrl(panel, value="Claudio")
        voice_label = wx.StaticText(panel, label="&Voice:")
        self.voice = wx.Choice(panel, choices=["Heart", "Bella", "Michael"])
        self.voice.SetSelection(0)

        close = wx.Button(panel, wx.ID_OK, "Close")
        cancel = wx.Button(panel, wx.ID_CANCEL, "Cancel")
        close.SetDefault()

        gap = self.FromDIP(8)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(intro, 0, wx.ALL, gap)
        for check in (self.speak, self.cues, self.unavailable):
            sizer.Add(check, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, gap)
        sizer.Add(theme_sizer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, gap)
        fields = wx.FlexGridSizer(2, gap, gap)
        fields.AddMany([(name_label, 0, wx.ALIGN_CENTER_VERTICAL), (self.name, 1, wx.EXPAND),
                        (voice_label, 0, wx.ALIGN_CENTER_VERTICAL), (self.voice, 1, wx.EXPAND)])
        fields.AddGrowableCol(1)
        sizer.Add(fields, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, gap)
        buttons = wx.StdDialogButtonSizer()
        buttons.AddButton(close)
        buttons.AddButton(cancel)
        buttons.Realize()
        sizer.Add(buttons, 0, wx.EXPAND | wx.ALL, gap)
        panel.SetSizer(sizer)
        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(panel, 1, wx.EXPAND)
        self.SetSizerAndFit(outer)
        self.checks = [self.speak, self.cues, self.unavailable, *self.radios]
        self.CentreOnScreen()

    def report(self, heading):
        print(heading)
        for control in self.checks:
            kind = win_dark_mode.window_style(control.GetHandle()) & win_dark_mode.BS_TYPEMASK
            print(f"  {control.GetLabel().replace('&', '')}: {BS_TYPES.get(kind, hex(kind))}, "
                  f"{'checked' if control.GetValue() else 'not checked'}"
                  f"{'' if control.IsEnabled() else ', disabled'}")
        print(f"  Name: {self.name.GetValue()!r}, Voice: {self.voice.GetStringSelection()}")


class SampleFrame(wx.Frame):
    """A menu bar and status bar shaped like the main window's."""

    def __init__(self):
        super().__init__(None, title="Dark menus test" if dark_mode.is_dark()
                         else "Light menus test")
        self.SetSize(self.FromDIP(wx.Size(1100, 300)))
        menubar = wx.MenuBar()
        for title, items in (("&Projects", ("&Open project...", "&Recent")),
                             ("&Sessions", ("&New session", "&Resume...")),
                             ("&Claude", ("&Model...", "&Stop")),
                             ("&Help", ("&User guide", "&About"))):
            menu = wx.Menu()
            for label in items:
                menu.Append(wx.ID_ANY, label)
            menu.AppendSeparator()
            menu.AppendCheckItem(wx.ID_ANY, "Speak &responses").Check(True)
            menu.Append(wx.ID_ANY, "&Unavailable").Enable(False)
            menubar.Append(menu, title)
        self.SetMenuBar(menubar)
        wx.Panel(self).SetBackgroundColour(
            wx.Colour(*win_dark_mode.BG) if dark_mode.is_dark() else wx.WHITE)
        sb = self.CreateStatusBar(5)
        sb.SetStatusWidths([-1, self.FromDIP(170), self.FromDIP(190),
                            self.FromDIP(330), self.FromDIP(200)])
        for index, text in enumerate(("Ready", "Accept edits", "2 minutes",
                                      "Plan 41 percent, context 12 percent",
                                      "Opus 5.5")):
            sb.SetStatusText(text, index)
        from ui import window_chrome
        window_chrome.apply_dark_titlebar(self, dark_mode.is_dark())
        dark_mode.theme_frame(self)
        self.CentreOnScreen()


def snapshot_frame():
    frame = SampleFrame()
    frame.Show()

    def first():
        photograph(frame, "frame_" + ("dark" if dark_mode.is_dark() else "light"))
        dark_mode.set_theme("dark" if not dark_mode.is_dark() else "light")
        dark_mode.theme_frame(frame)
        wx.CallLater(500, second)

    def second():
        photograph(frame, "frame_switched_to_" + ("dark" if dark_mode.is_dark() else "light"))
        frame.Destroy()

    wx.CallLater(600, first)


# ---- snapshots --------------------------------------------------------------

def photograph(window, name):
    ok = _window_photo.photograph(window, os.path.join(FOLDER, name + ".png"))
    print(f"{name}: {'photographed' if ok else 'PrintWindow failed'}")


def snapshot_sample():
    dialog = SampleDialog()
    dialog.Show()
    name = "dark" if dark_mode.is_dark() else "light"

    def first():
        photograph(dialog, f"{name}_1")
        dialog.cues.SetValue(True)
        dialog.speak.SetValue(False)
        dialog.radios[2].SetValue(True)
        dialog.cues.SetFocus()
        wx.CallLater(400, second)

    def second():
        photograph(dialog, f"{name}_2")
        dialog.report("Snapshot states:")
        dialog.Destroy()

    wx.CallLater(600, first)


def settings():
    """App settings with sample values. Nothing is saved: the dialog only
    reports what was chosen to whoever opened it."""
    from helpers import settings_arguments
    from ui import settings_dialog

    arguments = settings_arguments()
    arguments.update(
        cue_states=[("reply", "Reply arrives", True),
                    ("thinking", "Thinking tick", False)],
        thinking_styles=[("soft", "Soft")])
    return settings_dialog.SettingsDialog(None, **arguments)


def snapshot(args):
    sys.path.insert(0, HERE)
    from run_silent_tests import PYTHON, run_hidden

    os.makedirs(FOLDER, exist_ok=True)
    rest = [a for a in args if a != "--snapshot"]
    code, output = run_hidden([PYTHON, os.path.abspath(__file__), "--inside", *rest])
    sys.stdout.write(output)
    print("Pictures in", FOLDER)
    return code


def main():
    args = sys.argv[1:]
    if "--snapshot" in args:
        return snapshot(args)

    import display_scaling
    from ui import window_chrome

    display_scaling.declare()
    app = wx.App()
    window_chrome.use_light_native_controls(app)
    dark_mode.set_theme("light" if "--plain" in args else "dark")
    if "--inside" in args:
        if "frame" in args:
            snapshot_frame()
        else:
            snapshot_sample()
        app.MainLoop()
        return 0
    if "settings" in args:
        dialog = settings()
        dialog.ShowModal()
        dialog.Destroy()
        return 0
    if "frame" in args:
        SampleFrame().Show()
        app.MainLoop()
        return 0
    dialog = SampleDialog()
    dialog.report("Opened with:")
    result = dialog.ShowModal()
    dialog.report("Closed with " + ("Close:" if result == wx.ID_OK else "Cancel:"))
    dialog.Destroy()
    return 0


if __name__ == "__main__":
    sys.exit(main())
