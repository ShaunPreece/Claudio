"""Add from JSON, from the MCP servers dialog: the JSON a server's instructions
give for Claude Desktop, VS Code or Claude Code, pasted whole, with a name for
a server the JSON leaves unnamed and which projects it is for
(mcp_config.servers_from_json). Every server in the JSON is added.

A problem is shown in a message box and focus goes to the field it is about.
"""

import wx

import mcp_config
from ui.dark_mode import ThemedDialog
from ui.dialog_buttons import ok_cancel_row
from ui.lists import Choice


class McpJsonDialog(ThemedDialog):
    def __init__(self, parent):
        super().__init__(parent, title="Add MCP server from JSON",
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        # Public result, read by the caller after ShowModal == wx.ID_OK:
        # (name, config) pairs.
        self.servers = []
        panel = wx.Panel(self)
        outer = wx.BoxSizer(wx.VERTICAL)

        def field(label, make, grow=0):
            # A screen reader names a control after the static text CREATED
            # just before it, whatever the layout, so the label is made first
            # and the control after it.
            outer.Add(wx.StaticText(panel, label=label), 0,
                      wx.LEFT | wx.RIGHT | wx.TOP, 10)
            control = make()
            # Indented as far as its label, and close under it.
            outer.AddSpacer(5)
            outer.Add(control, grow, wx.EXPAND | wx.LEFT | wx.RIGHT, 10)
            return control

        self.json = field(
            "&JSON from the server's instructions:",
            lambda: wx.TextCtrl(panel, style=wx.TE_MULTILINE | wx.TE_DONTWRAP,
                                size=self.FromDIP(wx.Size(-1, 200))), 1)
        self.name = field("&Name, if the JSON does not give one:",
                          lambda: wx.TextCtrl(panel))
        self.scope = field("Applies &to:", lambda: Choice(
            panel, choices=[label for _s, label in mcp_config.SCOPES]))
        self.scope.SetSelection(0)

        buttons = ok_cancel_row(panel, "&Add")
        outer.Add(buttons, 0, wx.ALIGN_RIGHT | wx.ALL, 10)

        panel.SetSizer(outer)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(panel, 1, wx.EXPAND)
        self.SetSizer(sizer)
        self.SetInitialSize(self.FromDIP(wx.Size(600, 460)))
        self.CentreOnParent()

        self.Bind(wx.EVT_BUTTON, self._on_add, id=wx.ID_OK)

    def scope_value(self):
        return mcp_config.SCOPES[self.scope.GetSelection()][0]

    def _on_add(self, event):
        found = mcp_config.servers_from_json(self.json.GetValue(),
                                             self.name.GetValue())
        if not isinstance(found, mcp_config.Problem):
            self.servers = found
            event.Skip()
            return
        dlg = wx.MessageDialog(self, found.message, "Add MCP server from JSON",
                               wx.OK | wx.ICON_WARNING)
        dlg.ShowModal()
        dlg.Destroy()
        control = self.json if found.field == "json" else self.name
        control.SetFocus()
        if found.field == "name":
            control.SelectAll()
