"""Add MCP server, from the MCP servers dialog: the server's name, whether it
is a program on this PC or a web address, the command or the address, its
environment variables or headers, and which projects it is for.

The second and fourth fields' labels follow the kind, and a screen reader
names each field after the label made just before it. A problem is shown in a
message box and focus goes to the field it is about.
"""

import wx

import mcp_config
from ui.dark_mode import ThemedDialog
from ui.dialog_buttons import ok_cancel_row
from ui.lists import Choice


_TARGET_LABELS = {
    "stdio": "&Command that starts it:",
    "http": "Add&ress:",
    "sse": "Add&ress:",
}
_EXTRAS_LABELS = {
    "stdio": "&Environment variables, one NAME=value per line:",
    "http": "&Headers, one Name: value per line:",
    "sse": "&Headers, one Name: value per line:",
}


class McpAddDialog(ThemedDialog):
    def __init__(self, parent):
        super().__init__(parent, title="Add MCP server",
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        panel = wx.Panel(self)
        outer = wx.BoxSizer(wx.VERTICAL)

        def field(label, make):
            # A screen reader names a control after the static text CREATED
            # just before it, whatever the layout, so the label is made first
            # and the control after it.
            text = wx.StaticText(panel, label=label)
            outer.Add(text, 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
            control = make()
            # Indented as far as its label, and close under it.
            outer.AddSpacer(5)
            outer.Add(control, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 10)
            return text, control

        _t, self.name = field("&Name:", lambda: wx.TextCtrl(panel))
        _t, self.kind = field("&Kind:", lambda: Choice(
            panel, choices=[label for _k, label in mcp_config.KINDS]))
        self.kind.SetSelection(0)
        self.target_label, self.target = field(
            _TARGET_LABELS["stdio"], lambda: wx.TextCtrl(panel))
        self.extras_label, self.extras = field(
            _EXTRAS_LABELS["stdio"],
            lambda: wx.TextCtrl(panel, style=wx.TE_MULTILINE,
                                size=self.FromDIP(wx.Size(-1, 90))))
        _t, self.scope = field("Applies &to:", lambda: Choice(
            panel, choices=[label for _s, label in mcp_config.SCOPES]))
        self.scope.SetSelection(0)

        buttons = ok_cancel_row(panel, "&Add")
        outer.Add(buttons, 0, wx.ALIGN_RIGHT | wx.ALL, 10)

        panel.SetSizer(outer)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(panel, 1, wx.EXPAND)
        self.SetSizer(sizer)
        self.SetInitialSize(self.FromDIP(wx.Size(560, -1)))
        self.CentreOnParent()

        self.kind.Bind(wx.EVT_CHOICE, lambda _e: self._label_fields())
        self.Bind(wx.EVT_BUTTON, self._on_add, id=wx.ID_OK)

    def _kind(self):
        return mcp_config.KINDS[self.kind.GetSelection()][0]

    def _label_fields(self):
        kind = self._kind()
        for text, labels in ((self.target_label, _TARGET_LABELS),
                             (self.extras_label, _EXTRAS_LABELS)):
            text.SetLabel(labels[kind])
        self.Layout()

    def spec(self):
        return mcp_config.Spec(
            name=self.name.GetValue(),
            kind=self._kind(),
            target=self.target.GetValue(),
            extras=self.extras.GetValue(),
            scope=mcp_config.SCOPES[self.scope.GetSelection()][0],
        )

    def _on_add(self, event):
        problem = mcp_config.problem(self.spec())
        if problem is None:
            event.Skip()
            return
        dlg = wx.MessageDialog(self, problem.message, "Add MCP server",
                               wx.OK | wx.ICON_WARNING)
        dlg.ShowModal()
        dlg.Destroy()
        control = {"name": self.name, "target": self.target,
                   "extras": self.extras}[problem.field]
        control.SetFocus()
        if problem.field != "extras":
            control.SelectAll()
