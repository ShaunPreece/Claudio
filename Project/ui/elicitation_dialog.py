"""The dialogs that answer an MCP server asking the user for input
(`elicitation.py`). A form request becomes a form of native controls, one per
field; a URL request becomes a page to open. Each ends with one of three
results, matching the three answers a server can be given:

  wx.ID_OK      accept: send the form, or open the page
  wx.ID_NO      decline: an explicit no
  wx.ID_CANCEL  cancel: dismissed without answering, which is Escape

NO DEFAULT BUTTON in either dialog. The request usually arrives straight after the approval
dialog for the tool that makes it, and the Enter that approved the tool would
otherwise land on Submit.

Each field's label is static text created just before its control, so the
screen reader names the control from it, and the label carries everything a
reader needs to fill the field in: required, its limits, and the server's
description. Text from the server is escaped, since wx reads an ampersand as a
mnemonic marker.
"""

import wx
from wx.lib.scrolledpanel import ScrolledPanel

import elicitation as el
from ui.browser import is_web_address
from ui.dark_mode import ThemedDialog
from ui.lists import Choice
from ui.text_dialog import TextDialog


NOT_CHOSEN = "Not chosen"


def _escape(text):
    return text.replace("&", "&&")


def _label(made):
    """A field's label: its title, whether it is required, its limits and
    the server's description, in the order they are needed."""
    parts = [made.label]
    if made.required:
        parts.append("required")
    limits = el.hint(made)
    if limits:
        parts.append(limits)
    text = ", ".join(parts)
    if made.description:
        text += f". {made.description}"
    return text


def _from(request):
    """Who is asking, as it is spoken: the server's display name when it
    gave one, otherwise its configured name."""
    return request.display_name or request.server


def title(request):
    return request.title or f"{_from(request)} asks for input"


class ElicitationFormDialog(ThemedDialog):
    """A form-mode request. `content` holds the answers once it ends with
    wx.ID_OK."""

    def __init__(self, parent, request):
        super().__init__(parent, title=title(request),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.request = request
        self.content = None
        # key -> how to read the field, and what to focus when it is wrong.
        self._readers = {}
        self._targets = {}

        outer = wx.BoxSizer(wx.VERTICAL)
        intro = [request.message or "The server asks for some details."]
        if request.description:
            intro.append(request.description)
        intro.append(f"From the MCP server {request.server}.")
        self.intro = wx.StaticText(self, label=_escape("\n\n".join(intro)))
        self.intro.Wrap(self.FromDIP(520))
        outer.Add(self.intro, 0, wx.ALL, 10)

        # Scrolls a focused field into view, so Tab never lands on one that
        # is off the bottom of a long form. None for an empty form: a panel
        # with nothing focusable inside takes focus itself, ahead of Accept.
        self.fields = None
        if request.fields:
            self.fields = ScrolledPanel(self, style=wx.TAB_TRAVERSAL)
            form = wx.BoxSizer(wx.VERTICAL)
            for made in request.fields:
                self._add_field(form, made)
            self.fields.SetSizer(form)
            self.fields.SetupScrolling(scroll_x=False)
            # Tall enough for the whole form, up to a cap past which it
            # scrolls: a scrolled panel's own minimum is next to nothing.
            self.fields.SetMinSize(wx.Size(
                -1, min(form.GetMinSize().height, self.FromDIP(460))))
            outer.Add(self.fields, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 5)

        # Children of the dialog, outside the scrolled form, so they are
        # always in view. An empty form is a request to confirm, so its first
        # button says so.
        buttons = wx.BoxSizer(wx.HORIZONTAL)
        buttons.AddStretchSpacer()
        self.submit = wx.Button(
            self, wx.ID_OK, "&Submit" if request.fields else "&Accept")
        self.decline = wx.Button(self, wx.ID_NO, "&Decline")
        self.cancel = wx.Button(self, wx.ID_CANCEL, "Cancel")
        for button in (self.submit, self.decline, self.cancel):
            buttons.Add(button, 0, wx.ALL, 5)
        outer.Add(buttons, 0, wx.EXPAND | wx.ALL, 5)

        # Where the dialog's activation puts focus: the first field, or
        # Accept on an empty form.
        self.first_field = next(
            (t for t in self._targets.values() if t is not None), self.submit)

        self.SetSizer(outer)
        self.SetInitialSize(wx.Size(self.FromDIP(580), -1))
        self.CentreOnParent()

        self.Bind(wx.EVT_BUTTON, self._on_submit, id=wx.ID_OK)
        self.Bind(wx.EVT_BUTTON, lambda _e: self.EndModal(wx.ID_NO), id=wx.ID_NO)

    def _add_field(self, form, made):
        page = self.fields
        label = _escape(_label(made))
        if made.kind == el.BOOLEAN:
            control = wx.CheckBox(page, label=label)
            control.SetValue(bool(made.default))
            form.Add(control, 0, wx.ALL, 8)
            self._readers[made.key] = control.GetValue
            self._targets[made.key] = control
            return
        if made.kind == el.MULTI:
            # A static box is a real accessible grouping: its label is read as
            # focus enters the first box inside it.
            group = wx.StaticBoxSizer(wx.VERTICAL, page, label)
            chosen = set(made.default or [])
            checks = []
            for value, option in made.options:
                check = wx.CheckBox(group.GetStaticBox(), label=_escape(option))
                check.SetValue(value in chosen)
                group.Add(check, 0, wx.ALL, 4)
                checks.append((value, check))
            form.Add(group, 0, wx.EXPAND | wx.ALL, 8)
            self._readers[made.key] = lambda: [v for v, c in checks if c.GetValue()]
            self._targets[made.key] = checks[0][1] if checks else None
            return

        text = wx.StaticText(page, label=label)
        text.Wrap(self.FromDIP(500))
        form.Add(text, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        if made.kind == el.CHOICE:
            values = [v for v, _o in made.options]
            labels = [o for _v, o in made.options]
            preset = made.default in values
            if not (made.required and preset):
                values.insert(0, None)
                labels.insert(0, NOT_CHOSEN)
            control = Choice(page, choices=labels)
            control.SetSelection(values.index(made.default) if preset else 0)
            self._readers[made.key] = lambda: values[control.GetSelection()]
        else:
            value = "" if made.default is None else str(made.default)
            control = wx.TextCtrl(page, value=value)
            self._readers[made.key] = control.GetValue
        form.Add(control, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 8)
        self._targets[made.key] = control

    def answers(self):
        """What each field holds now, for `elicitation.collect`."""
        return {key: read() for key, read in self._readers.items()}

    def _on_submit(self, _event):
        result = el.collect(self.request.fields, self.answers())
        if isinstance(result, el.Problem):
            dlg = wx.MessageDialog(self, result.message, self.GetTitle(),
                                   wx.OK | wx.ICON_WARNING)
            dlg.ShowModal()
            dlg.Destroy()
            target = self._targets.get(result.key)
            if target is not None:
                target.SetFocus()
                if isinstance(target, wx.TextCtrl):
                    target.SelectAll()
            return
        self.content = result
        self.EndModal(wx.ID_OK)


class ElicitationUrlDialog(TextDialog):
    """A URL-mode request: a page the server needs the user to visit, such
    as a sign-in. The address is in the text so it can be read in full
    before anything is opened."""

    def __init__(self, parent, request):
        buttons = ((wx.ID_NO, "&Decline"), (wx.ID_CANCEL, "Cancel"))
        if is_web_address(request.url):
            heading = "An MCP server asks you to open a web page."
            asks = "asks you to open this page in your browser"
            buttons = ((wx.ID_OK, "&Open page"),) + buttons
        else:
            # A path or another scheme would be run by the system, not shown
            # in a browser (`is_web_address`), so it is never offered.
            heading = ("An MCP server asks you to open something that is not "
                       "a web page. Claudio will not open it.")
            asks = "asks you to open this address, which is not a web page"
        body = (f"{_from(request)} {asks}:\n"
                f"{request.url}\n\n{request.message}\n\n"
                f"From the MCP server {request.server}.")
        super().__init__(
            parent, title(request), heading,
            # Not &Details: Alt+D is Decline.
            "De&tails:", body, (600, 340), buttons=buttons,
        )
        # TextDialog makes its first button the default; see the note at the
        # top on the Enter that approved the tool.
        self.SetDefaultItem(None)


def dialog_for(parent, request):
    """The dialog that answers `request`."""
    if request.mode == "url":
        return ElicitationUrlDialog(parent, request)
    return ElicitationFormDialog(parent, request)


def action_for(result):
    """The answer a dialog's result stands for."""
    return {wx.ID_OK: el.ACCEPT, wx.ID_NO: el.DECLINE}.get(result, el.CANCEL)
