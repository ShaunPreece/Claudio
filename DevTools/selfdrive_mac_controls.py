"""A window of AppKit's own controls, for checking what Self Drive reads and
reports on a Mac: the counterpart of `selfdrive_controls.html`, which covers
a web page's. Every control is wx's native one, so each is the AppKit control
a Mac app would use: push and toggle buttons, a three-state checkbox, radio
buttons, a pop-up button, a combo box, plain, secure, multi-line and search
fields, a stepper with its field (wx's, and one of AppKit's own), a slider, a date picker, a list, a table
with columns, an outline, tabs, a link, a menu bar with a submenu and
checkable items, a sheet and a modal dialog.

THE STATUS LINE SAYS WHAT EACH CONTROL JUST DID, so a drive's `read` shows
whether an action reached the app, beside what Self Drive reported.

IT OPENS A WINDOW AND TAKES THE FRONT, so ask before running it. Nothing is
saved or sent anywhere.

For a drive from the installed Claudio, run it with Claudio Dev's own
Python, or VoiceOver announces the window as "Python":
  "$HOME/Applications/Claudio Dev.app/Contents/MacOS/python" \\
      DevTools/selfdrive_mac_controls.py
For a drive from Claudio Dev, run it with `.venv/bin/python` instead: Self
Drive leaves out every window of its own executable, so under Claudio Dev's
Python the window is never listed.
"""


import AppKit
import Foundation
import objc
import wx
import wx.adv
import wx.dataview as dv


TITLE = "Self Drive Mac controls test"


def _name(control, label):
    """The AppKit view's accessibility label, on a field's inner view too
    (a multi-line field's text view) and on each part of a composite control
    such as the stepper and its field."""
    for window in [control, *control.GetChildren()]:
        view = objc.objc_object(c_void_p=window.GetHandle())
        if view.respondsToSelector_("documentView") and view.documentView():
            view = view.documentView()
        view.setAccessibilityLabel_(label)


class _StepperSync(Foundation.NSObject):
    """Target of both halves of the AppKit stepper: each copies its value to
    the other and reports it on the status line."""

    def initWithField_stepper_say_(self, field, stepper, say):
        self = objc.super(_StepperSync, self).init()
        self.field, self.stepper, self.say = field, stepper, say
        for control in (field, stepper):
            control.setTarget_(self)
            control.setAction_("changed:")
        return self

    def changed_(self, sender):
        value = sender.integerValue()
        self.field.setIntegerValue_(value)
        self.stepper.setIntegerValue_(value)
        self.say(f"Boxes is {value}.")


class ControlsFrame(wx.Frame):

    def __init__(self):
        super().__init__(None, title=TITLE)
        panel = wx.Panel(self)
        outer = wx.BoxSizer(wx.VERTICAL)

        self.status = wx.TextCtrl(panel, value="Nothing has happened yet.",
                                  style=wx.TE_READONLY, name="Status")
        outer.Add(self._labelled(panel, "Status", self.status), 0,
                  wx.EXPAND | wx.ALL, 6)

        columns = wx.BoxSizer(wx.HORIZONTAL)
        columns.Add(self._buttons_and_choices(panel), 1, wx.EXPAND | wx.ALL, 6)
        columns.Add(self._fields(panel), 1, wx.EXPAND | wx.ALL, 6)
        columns.Add(self._lists(panel), 1, wx.EXPAND | wx.ALL, 6)
        outer.Add(columns, 1, wx.EXPAND)
        outer.Add(self._tabs(panel), 0, wx.EXPAND | wx.ALL, 6)

        panel.SetSizer(outer)
        self.SetMenuBar(self._menu_bar())
        outer.SetSizeHints(self)
        self.Centre()

    # ---- helpers ------------------------------------------------------------

    def say(self, text):
        self.status.ChangeValue(text)

    def _labelled(self, parent, label, control):
        """A label beside its control, and the control named by it as a Mac
        app names its fields: a label beside a field names nothing to the
        accessibility API by itself."""
        _name(control, label)
        row = wx.BoxSizer(wx.HORIZONTAL)
        row.Add(wx.StaticText(parent, label=label + ":"), 0,
                wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        row.Add(control, 1, wx.EXPAND)
        return row

    def _group(self, parent, title):
        box = wx.StaticBox(parent, label=title)
        return box, wx.StaticBoxSizer(box, wx.VERTICAL)

    def _appkit_stepper(self, parent):
        """A field and stepper made of AppKit's own NSTextField and NSStepper,
        kept in step the way an AppKit app keeps them. wx's SpinCtrl keeps its
        own count and does not keep its NSStepper's value in step with the
        field, so what Self Drive reads from it says nothing about a real
        app's stepper."""
        host = wx.Panel(parent, size=(120, 28))
        view = objc.objc_object(c_void_p=host.GetHandle())
        field = AppKit.NSTextField.alloc().initWithFrame_(
            Foundation.NSMakeRect(0, 2, 70, 22))
        stepper = AppKit.NSStepper.alloc().initWithFrame_(
            Foundation.NSMakeRect(74, 0, 19, 28))
        stepper.setMinValue_(0)
        stepper.setMaxValue_(20)
        stepper.setIntegerValue_(3)
        field.setIntegerValue_(3)
        for control in (field, stepper):
            control.setAccessibilityLabel_("Boxes")
            view.addSubview_(control)
        self._stepper_sync = _StepperSync.alloc().initWithField_stepper_say_(
            field, stepper, self.say)

        row = wx.BoxSizer(wx.HORIZONTAL)
        row.Add(wx.StaticText(parent, label="Boxes:"), 0,
                wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        row.Add(host, 1, wx.EXPAND)
        return row

    # ---- buttons and choices --------------------------------------------------

    def _buttons_and_choices(self, panel):
        box, sizer = self._group(panel, "Buttons and choices")

        press = wx.Button(box, label="Press me")
        press.Bind(wx.EVT_BUTTON, lambda _e: self.say("Press me was pressed."))
        sizer.Add(press, 0, wx.ALL, 3)

        bold = wx.ToggleButton(box, label="Bold")
        bold.Bind(wx.EVT_TOGGLEBUTTON, lambda e: self.say(
            f"Bold is {'on' if e.IsChecked() else 'off'}."))
        sizer.Add(bold, 0, wx.ALL, 3)

        flag = wx.CheckBox(box, label="Flag it")
        flag.Bind(wx.EVT_CHECKBOX, lambda e: self.say(
            f"Flag it is {'ticked' if e.IsChecked() else 'not ticked'}."))
        sizer.Add(flag, 0, wx.ALL, 3)

        toppings = wx.CheckBox(box, label="All toppings",
                               style=wx.CHK_3STATE | wx.CHK_ALLOW_3RD_STATE_FOR_USER)
        toppings.Set3StateValue(wx.CHK_UNDETERMINED)
        toppings.Bind(wx.EVT_CHECKBOX, lambda _e: self.say(
            "All toppings is " + {wx.CHK_CHECKED: "ticked",
                                  wx.CHK_UNCHECKED: "not ticked",
                                  wx.CHK_UNDETERMINED: "partly ticked"}[
                toppings.Get3StateValue()] + "."))
        sizer.Add(toppings, 0, wx.ALL, 3)

        speed = wx.RadioBox(box, label="Delivery speed",
                            choices=["Standard", "Express", "Overnight"],
                            style=wx.RA_SPECIFY_ROWS)
        speed.Bind(wx.EVT_RADIOBOX, lambda e: self.say(
            f"Delivery speed is {e.GetString()}."))
        sizer.Add(speed, 0, wx.EXPAND | wx.ALL, 3)

        country = wx.Choice(box, choices=["United Kingdom", "Ireland", "France"])
        country.SetSelection(0)
        country.Bind(wx.EVT_CHOICE, lambda e: self.say(
            f"Country is {e.GetString()}."))
        sizer.Add(self._labelled(box, "Country", country), 0,
                  wx.EXPAND | wx.ALL, 3)

        colour = wx.ComboBox(box, choices=["Red", "Green", "Blue"])
        colour.Bind(wx.EVT_COMBOBOX, lambda e: self.say(
            f"Colour is {e.GetString()}."))
        colour.Bind(wx.EVT_TEXT, lambda e: self.say(
            f"Colour reads {e.GetString()!r}."))
        sizer.Add(self._labelled(box, "Colour", colour), 0,
                  wx.EXPAND | wx.ALL, 3)

        link = wx.adv.HyperlinkCtrl(box, label="Example link",
                                    url="https://example.com")
        _name(link, "Example link")
        # Never followed: the status line says it was activated instead.
        link.Bind(wx.adv.EVT_HYPERLINK, lambda _e: self.say(
            "Example link was activated."))
        sizer.Add(link, 0, wx.ALL, 3)

        dialog = wx.Button(box, label="Open the rename dialog")
        dialog.Bind(wx.EVT_BUTTON, self._rename_dialog)
        sizer.Add(dialog, 0, wx.ALL, 3)

        sheet = wx.Button(box, label="Open the confirm sheet")
        sheet.Bind(wx.EVT_BUTTON, self._confirm_sheet)
        sizer.Add(sheet, 0, wx.ALL, 3)
        return sizer

    # ---- fields ---------------------------------------------------------------

    def _fields(self, panel):
        box, sizer = self._group(panel, "Fields")

        def field(label, control, reads):
            control.Bind(wx.EVT_TEXT, lambda e: self.say(
                f"{label} reads {reads(e.GetString())}."))
            sizer.Add(self._labelled(box, label, control), 0,
                      wx.EXPAND | wx.ALL, 3)
            return control

        field("Name", wx.TextCtrl(box, value="Ann"), repr)
        field("Password", wx.TextCtrl(box, style=wx.TE_PASSWORD),
              lambda text: f"{len(text)} characters")
        notes = field("Notes", wx.TextCtrl(
            box, value="First line\nSecond line\nThird line",
            style=wx.TE_MULTILINE, size=(-1, 70)), lambda t: repr(t))
        notes.SetName("Notes")

        search = wx.SearchCtrl(box)
        search.Bind(wx.EVT_SEARCH, lambda e: self.say(
            f"Searched for {e.GetString()!r}."))
        sizer.Add(self._labelled(box, "Search", search), 0,
                  wx.EXPAND | wx.ALL, 3)

        quantity = wx.SpinCtrl(box, min=0, max=20, initial=2)
        quantity.Bind(wx.EVT_SPINCTRL, lambda e: self.say(
            f"Quantity is {e.GetPosition()}."))
        sizer.Add(self._labelled(box, "Quantity", quantity), 0,
                  wx.EXPAND | wx.ALL, 3)
        sizer.Add(self._appkit_stepper(box), 0, wx.EXPAND | wx.ALL, 3)

        volume = wx.Slider(box, value=40, minValue=0, maxValue=100)
        volume.Bind(wx.EVT_SLIDER, lambda e: self.say(
            f"Volume is {e.GetInt()}."))
        sizer.Add(self._labelled(box, "Volume", volume), 0,
                  wx.EXPAND | wx.ALL, 3)

        when = wx.adv.DatePickerCtrl(box, dt=wx.DateTime.FromDMY(21, 9, 2026))
        when.Bind(wx.adv.EVT_DATE_CHANGED, lambda e: self.say(
            "Delivery date is " + e.GetDate().FormatISODate() + "."))
        sizer.Add(self._labelled(box, "Delivery date", when), 0,
                  wx.EXPAND | wx.ALL, 3)
        return sizer

    # ---- lists ----------------------------------------------------------------

    def _lists(self, panel):
        box, sizer = self._group(panel, "Lists")

        fruit = wx.ListBox(box, choices=["Apples", "Pears", "Plums"],
                           style=wx.LB_EXTENDED, size=(-1, 70))
        fruit.Bind(wx.EVT_LISTBOX, lambda _e: self.say(
            "Fruit chosen: " + (", ".join(fruit.GetString(i)
                                          for i in fruit.GetSelections())
                                or "none") + "."))
        sizer.Add(self._labelled(box, "Fruit", fruit), 0, wx.EXPAND | wx.ALL, 3)

        scores = dv.DataViewListCtrl(box, size=(-1, 90))
        for column in ("Player", "Round 1", "Round 2"):
            scores.AppendTextColumn(column)
        for row in (("Ann", "12", "9"), ("Ben", "7", "15"), ("Cat", "10", "10")):
            scores.AppendItem(list(row))
        scores.Bind(dv.EVT_DATAVIEW_SELECTION_CHANGED, lambda _e: self.say(
            "Scores row chosen: " + (scores.GetTextValue(
                scores.GetSelectedRow(), 0)
                if scores.GetSelectedRow() != wx.NOT_FOUND else "none") + "."))
        sizer.Add(self._labelled(box, "Scores", scores), 0,
                  wx.EXPAND | wx.ALL, 3)

        folders = dv.DataViewTreeCtrl(box, size=(-1, 110))
        root = dv.DataViewItem()
        inbox = folders.AppendContainer(root, "Inbox")
        folders.AppendItem(inbox, "Receipts")
        folders.AppendItem(inbox, "Travel")
        folders.AppendItem(root, "Sent")
        folders.AppendItem(root, "Archive")
        folders.Bind(dv.EVT_DATAVIEW_SELECTION_CHANGED, lambda _e: self.say(
            "Folder chosen: " + (folders.GetItemText(folders.GetSelection())
                                 if folders.GetSelection().IsOk()
                                 else "none") + "."))
        folders.Bind(dv.EVT_DATAVIEW_ITEM_EXPANDED, lambda e: self.say(
            f"{folders.GetItemText(e.GetItem())} opened."))
        folders.Bind(dv.EVT_DATAVIEW_ITEM_COLLAPSED, lambda e: self.say(
            f"{folders.GetItemText(e.GetItem())} closed."))
        sizer.Add(self._labelled(box, "Folders", folders), 0,
                  wx.EXPAND | wx.ALL, 3)
        return sizer

    # ---- tabs -----------------------------------------------------------------

    def _tabs(self, panel):
        tabs = wx.Notebook(panel)
        for name in ("Profile", "Security", "Billing"):
            page = wx.Panel(tabs)
            row = wx.BoxSizer(wx.VERTICAL)
            row.Add(wx.StaticText(page, label=f"{name} settings go here."), 0,
                    wx.ALL, 6)
            page.SetSizer(row)
            tabs.AddPage(page, name)
        tabs.Bind(wx.EVT_NOTEBOOK_PAGE_CHANGED, lambda e: self.say(
            f"The {tabs.GetPageText(e.GetSelection())} tab is showing."))
        return tabs

    # ---- menus, a dialog and a sheet -----------------------------------------

    def _menu_bar(self):
        bar = wx.MenuBar()
        actions = wx.Menu()
        archive = actions.Append(wx.ID_ANY, "Archive\tCtrl+Shift+A")
        recent = wx.Menu()
        for name in ("Report", "Budget", "Notes"):
            item = recent.Append(wx.ID_ANY, name)
            self.Bind(wx.EVT_MENU, lambda _e, n=name: self.say(
                f"Opened recent {n}."), item)
        actions.AppendSubMenu(recent, "Recent")
        actions.AppendSeparator()
        wrap = actions.AppendCheckItem(wx.ID_ANY, "Wrap lines")
        self.Bind(wx.EVT_MENU, lambda _e: self.say("Archive was chosen."),
                  archive)
        self.Bind(wx.EVT_MENU, lambda e: self.say(
            f"Wrap lines is {'on' if e.IsChecked() else 'off'}."), wrap)
        bar.Append(actions, "Actions")
        return bar

    def _rename_dialog(self, _event):
        dlg = wx.TextEntryDialog(self, "New name:", "Rename", "Report")
        try:
            if dlg.ShowModal() == wx.ID_OK:
                self.say(f"Renamed to {dlg.GetValue()!r}.")
            else:
                self.say("The rename was cancelled.")
        finally:
            dlg.Destroy()

    def _confirm_sheet(self, _event):
        dlg = wx.MessageDialog(self, "Discard the draft?", "Confirm",
                               wx.YES_NO | wx.NO_DEFAULT)
        dlg.SetYesNoLabels("&Discard", "&Keep")

        def answered(event):
            self.say("The draft was discarded." if event.GetReturnCode()
                     == wx.ID_YES else "The draft was kept.")
            dlg.Destroy()

        dlg.Bind(wx.EVT_WINDOW_MODAL_DIALOG_CLOSED, answered)
        # A sheet on a Mac: modal to this window only.
        dlg.ShowWindowModal()


def main():
    app = wx.App()
    app.SetAppDisplayName(TITLE)
    ControlsFrame().Show()
    app.MainLoop()


if __name__ == "__main__":
    main()
