"""The Permission mode, Model and Effort submenus of the Claude menu, and the
state behind them: the chosen mode, model and effort, and the concrete model
the chosen one resolves to.

The Model menu starts from a fallback list and is rebuilt from the CLI's own
list once the engine connects (apply_cli_models). The Effort menu offers only
the levels the chosen model accepts: the CLI answers success to any effort
level, invalid ones included, so the menu is the only guard.

Menu LABELS such as "Default (Opus 5.5)" or "Opus 5.5 (latest)" must never be
shown as the model in use. Everything user-facing names the model from its
resolved id (display_model_name, model_field_text); only the "Model set to X."
confirmation echoes the label, because it names the item just chosen.
"""

import wx

import model_choice as mc
import settings
from settings import Setting


class ModelMenus:
    def __init__(self, frame,
                 mode_setting: Setting[str] = settings.PERMISSION_MODE,
                 model_setting: Setting[str] | Setting[str | None] = (
                     settings.MODEL),
                 effort_setting: Setting[str | None] = settings.EFFORT):
        """The three `settings.Setting`s the window saves its choices in. The
        voice assistant and the Project Launcher each keep their own, for
        the reasons given in `settings`."""
        self.frame = frame
        self._mode_setting = mode_setting
        self._model_setting = model_setting
        self._effort_setting = effort_setting
        saved = settings.read_all()
        # A risky mode persists too; the welcome names the active mode so it
        # is never silently on.
        self.mode = self._known_mode(mode_setting.get(saved))
        self.model = model_setting.get(saved)
        self.options = mc.fallback_options(self.model)
        saved_effort = effort_setting.get(saved)
        self.effort = saved_effort if saved_effort in mc.EFFORT_DISPLAY else None
        # The concrete id this choice resolves to. Seeded from the per-choice
        # cache at startup, then confirmed by the CLI's model list or a reply.
        self.resolved = mc.cached_resolved_model(self.model)
        self.confirmed = False
        # Whether the model has been changed since the last turn began, so
        # what replies report is still the model before it.
        self._changed_in_turn = False
        self._mode_ids = {}
        self._model_ids = {}
        self._effort_ids = {}
        self._mode_menu = None
        self._model_menu = None
        self._effort_menu = None
        self._effort_item = None

    # ---- construction ----------------------------------------------------

    def build(self, parent, cycle_id, bypass_id):
        """Append the three submenus to `parent`. `cycle_id` is the Ctrl+P item and
        `bypass_id` the Ctrl+Shift+P one."""
        mode_menu = wx.Menu()
        mode_menu.Append(cycle_id, "&Next mode\tCtrl+P",
                         "Move to the next of Manual, Accept edits, Plan and Auto")
        mode_menu.Append(bypass_id, "&Toggle Bypass permissions\tCtrl+Shift+P",
                         "Turn Bypass permissions on, after a confirmation, "
                         "or back to Manual")
        mode_menu.AppendSeparator()
        # No separator among radio items: on Windows it starts a new radio
        # group, and a radio item cannot be unchecked, so each group would
        # keep an item checked.
        for mode, label in [
            ("default",           "&Manual"),
            ("acceptEdits",       "&Accept edits"),
            ("plan",              "&Plan"),
            ("auto",              "A&uto"),
            ("bypassPermissions", "&Bypass permissions"),
            ("dontAsk",           "&Don't ask"),
        ]:
            self._mode_ids[mode] = self._radio(mode_menu, label,
                                               mode == self.mode, self._on_mode_menu)
        self._mode_menu = mode_menu
        # P, not M: Model is the next item along, and two M's at the same
        # level make the key cycle between them instead of opening one.
        parent.AppendSubMenu(mode_menu, "&Permission mode")
        self.frame.Bind(wx.EVT_MENU, lambda _: self.cycle_mode(), id=cycle_id)
        self.frame.Bind(wx.EVT_MENU, lambda _: self.toggle_bypass(), id=bypass_id)

        self._model_menu = wx.Menu()
        self._fill_model_menu()
        parent.AppendSubMenu(self._model_menu, "&Model")

        effort_menu = wx.Menu()
        self._effort_ids[None] = self._radio(
            effort_menu, "&Default (use account setting)",
            self.effort is None, self._on_effort_menu)
        for level in mc.EFFORT_LEVELS:
            self._effort_ids[level] = self._radio(
                effort_menu, mc.effort_name(level),
                level == self.effort, self._on_effort_menu)
        self._effort_menu = effort_menu
        self._effort_item = parent.AppendSubMenu(effort_menu, "&Effort")
        self._sync_effort_availability()

    def _fill_model_menu(self):
        """(Re)populate the Model menu from self.options."""
        menu = self._model_menu
        for item_id in self._model_ids.values():
            self.frame.Unbind(wx.EVT_MENU, id=item_id)
            menu.Delete(item_id)
        self._model_ids = {}
        for opt in self.options:
            self._model_ids[opt.value] = self._radio(
                menu, opt.label, opt.value == self.model,
                self._on_model_menu, opt.help)

    def _radio(self, menu, label, checked, handler, help_text=""):
        item_id = wx.NewIdRef()
        item = menu.AppendRadioItem(item_id, label, help_text)
        if checked:
            item.Check(True)
        self.frame.Bind(wx.EVT_MENU, handler, id=item_id)
        return item_id

    # ---- permission mode -------------------------------------------------

    def cycle_mode(self):
        try:
            i = mc.CYCLE_MODES.index(self.mode)
        except ValueError:
            i = -1
        self._apply_mode(mc.CYCLE_MODES[(i + 1) % len(mc.CYCLE_MODES)])

    def toggle_bypass(self):
        """Into Bypass only through the same confirmation as the menu; out of
        it straight to Manual, since turning approvals back on is never risky."""
        if self.mode == "bypassPermissions":
            self._apply_mode("default")
        elif self._confirm_mode("bypassPermissions"):
            self._apply_mode("bypassPermissions")

    def _on_mode_menu(self, event):
        mode = next((m for m, iid in self._mode_ids.items()
                     if iid == event.GetId()), None)
        if not mode:
            return
        if mode in mc.CONFIRMED_MODES and not self._confirm_mode(mode):
            self.sync()
            return
        self._apply_mode(mode)

    def _confirm_mode(self, mode):
        name = mc.MODE_DISPLAY[mode]
        icon = wx.ICON_WARNING if mode == "bypassPermissions" else wx.ICON_INFORMATION
        dlg = wx.MessageDialog(
            self.frame,
            f"{mc.CONFIRMED_MODES[mode]}\n\nEnable {name}?",
            f"Enable {name} mode?",
            wx.YES_NO | icon,
        )
        dlg.SetYesNoLabels("&Enable", "&Cancel")
        try:
            return dlg.ShowModal() == wx.ID_YES
        finally:
            dlg.Destroy()

    def _apply_mode(self, mode):
        frame = self.frame
        if frame.engine:
            frame.engine.set_permission_mode(mode)
        self.mode = mode
        self._mode_setting.save(mode)
        self.sync()
        frame.refresh_status_fields()
        frame.transcript.announce(f"Permission mode: {mc.mode_name(mode)}.")

    def set_for_conversation(self, mode):
        """Switch this conversation only, without saving: the next one opens
        in the mode chosen here (`opening_mode`)."""
        if self.frame.engine:
            self.frame.engine.set_permission_mode(mode)
        self.note_cli_mode(mode)

    def opening_mode(self):
        """The mode a new conversation opens in: the one saved, never one the
        last conversation moved to by itself or for itself alone."""
        self.mode = self._known_mode(self._mode_setting.get())
        self.sync()
        return self.mode

    def _known_mode(self, mode):
        return mode if mode in mc.MODE_DISPLAY else self._mode_setting.default

    def note_cli_mode(self, mode, announce=True):
        """Claude Code moved to another mode by itself: switched from the phone
        under Remote Control, out of Plan once a plan is approved, or started
        in another mode than the one asked for. Mirrored and announced but not
        saved, so the mode chosen here is still the one the next conversation
        starts in. Returns the mode it replaced."""
        replaced = self.mode
        self.mode = mode
        self.sync()
        self.frame.refresh_status_fields()
        if announce:
            self.frame.transcript.announce(
                f"Permission mode is now {mc.mode_name(mode)}.")
        return replaced

    def started_in(self, mode):
        """Claude Code started in `mode` instead of the mode asked for.
        Returns the refused mode, for the welcome to name, when it was saved
        as a choice. A mode that was only the default returns None, and the
        mode started in is saved in its place: otherwise an account without
        Auto would hear it refused at the start of every conversation."""
        refused = self.note_cli_mode(mode, announce=False)
        if self._mode_setting.is_saved():
            return refused
        self._mode_setting.save(mode)
        return None

    def mode_refused(self, mode, now, reason):
        """The CLI would not take a mode chosen here, so the window goes back
        to the one still in force. Saved too, but only when the refused mode
        had been saved: a mode set for one conversation alone never was.

        `now` is None when a later choice has already replaced the refused
        one, which stays as it is."""
        if now is None:
            self.frame.transcript.announce(
                f"Claude Code refused {mc.mode_name(mode)}: "
                f"{reason.rstrip('.')}.")
            return
        self.mode = self._known_mode(now)
        if self._mode_setting.get() == mode:
            self._mode_setting.save(self.mode)
        self.sync()
        self.frame.refresh_status_fields()
        self.frame.transcript.announce(
            f"Claude Code refused {mc.mode_name(mode)}: {reason.rstrip('.')}. "
            f"Still in {mc.mode_name(self.mode)}.")

    def mode_field_text(self):
        return f"Mode: {mc.mode_name(self.mode)}"

    # ---- model -----------------------------------------------------------

    def _on_model_menu(self, event):
        # None is a real value (Default), so "not found" is decided by the id.
        if event.GetId() not in self._model_ids.values():
            return
        alias = next(a for a, iid in self._model_ids.items() if iid == event.GetId())
        self._apply_model(alias)

    def _apply_model(self, alias):
        frame = self.frame
        if frame.engine:
            frame.engine.set_model(alias)
        self._changed_in_turn = True
        self._model_setting.save(alias)
        self._show_model(alias)
        frame.transcript.announce(
            f"Model set to {self._model_label(alias)}.{self._effort_caveat()}")

    def _show_model(self, alias):
        """Make `alias` the current choice, and what it resolves to the model
        in use."""
        self.model = alias
        self.sync()
        opt = self._current_option()
        if opt and opt.resolved:
            self.resolved = opt.resolved
            self.confirmed = True
            mc.save_resolved_model(alias, opt.resolved)
        else:
            # Unknown until the next reply, so this choice's cached "last
            # known" stands in until it confirms.
            self.resolved = mc.cached_resolved_model(alias)
            self.confirmed = False
        self._sync_effort_availability()
        self.frame.refresh_status_fields()

    def _model_label(self, alias):
        return next((o.label for o in self.options if o.value == alias),
                    alias or "Default")

    def model_refused(self, model, now, replaced, reason):
        """The CLI would not take a model chosen here, so the window and the
        saved choice go back to `now`, as for a mode (`mode_refused`). With
        `replaced`, a later choice has already taken its place and stays."""
        refused = (f"Claude Code refused {self._model_label(model)}: "
                   f"{reason.rstrip('.')}.")
        if not replaced:
            if self._model_setting.get() == model:
                self._model_setting.save(now)
            self._show_model(now)
            refused += f" Still on {self.display_model_name()}."
        self.frame.transcript.announce(refused)

    def apply_cli_models(self, models, configured=None, announce=True):
        """Rebuild the Model menu from the CLI's list and take the resolved id
        of the current choice from it. `configured` is the model Default runs,
        when the user's settings name one. `announce` False keeps a changed
        model quiet, for when the welcome about to be spoken names it anyway."""
        options = mc.options_from_cli(models, self.model, configured)
        if not options:
            return
        self.options = options
        if self._model_menu:
            self._fill_model_menu()
        self._sync_effort_availability()
        opt = self._current_option()
        if opt and opt.resolved:
            self._confirm_resolved(opt.resolved, announce)

    def turn_began(self):
        self._changed_in_turn = False

    def note_resolved(self, model_id):
        """Record the concrete model the stream reports (init event, then every
        reply). Ignored from a change of model until the next turn begins:
        the turn under way reports the model it began on, which would be
        announced, and saved as what the new choice runs."""
        if not self._changed_in_turn:
            self._confirm_resolved(model_id, announce=True)

    def _confirm_resolved(self, model_id, announce):
        """Announced only when it differs from what is already shown, so a
        cached "last known" that turns out right confirms silently."""
        if not model_id or (model_id == self.resolved and self.confirmed):
            return
        changed = model_id != self.resolved
        self.resolved = model_id
        self.confirmed = True
        mc.save_resolved_model(self.model, model_id)
        self.frame.refresh_status_fields()
        if changed and announce:
            self.frame.transcript.announce(f"Using {mc.pretty_model(model_id)}.")

    def _current_option(self):
        return next((o for o in self.options if o.value == self.model), None)

    # ---- effort ----------------------------------------------------------

    def _on_effort_menu(self, event):
        if event.GetId() not in self._effort_ids.values():
            return
        level = next(name for name, iid in self._effort_ids.items()
                     if iid == event.GetId())
        frame = self.frame
        self.effort = level
        if frame.engine:
            frame.engine.set_effort(level)
        self._effort_setting.save(level)
        self.sync()
        frame.refresh_status_fields()
        name = mc.effort_name(level) if level else "Default"
        frame.transcript.announce(f"Effort set to {name}.")

    def supported_efforts(self):
        """The levels the current model accepts; every level while the CLI's
        list is not known."""
        opt = self._current_option()
        if opt is None or opt.effort_levels is None:
            return tuple(mc.EFFORT_LEVELS)
        return opt.effort_levels

    def _effort_applies(self):
        return self.effort is not None and self.effort in self.supported_efforts()

    def _effort_caveat(self):
        """Appended to "Model set to X." when the saved effort does not apply
        to the new model. The choice is kept for models that accept it."""
        if self.effort is None or self._effort_applies():
            return ""
        name = mc.pretty_model(self.resolved) if self.resolved else "This model"
        if not self.supported_efforts():
            return f" {name} has no effort setting."
        return f" {name} does not offer {mc.effort_name(self.effort)} effort."

    def _sync_effort_availability(self):
        """Disable what the current model does not accept, rather than hide
        it, so a screen reader still finds the item and hears it unavailable."""
        if not self._effort_menu:
            return
        supported = self.supported_efforts()
        self._effort_item.Enable(bool(supported))
        for level, item_id in self._effort_ids.items():
            if level is not None:
                self._effort_menu.Enable(item_id, level in supported)

    def effort_phrase(self):
        """"High effort", or "" when effort is left to Claude Code or the
        model does not take the chosen level."""
        return f"{mc.effort_name(self.effort)} effort" if self._effort_applies() else ""

    def display_model_name(self):
        """The model actually in use, for prose: the live id; else the cached
        one marked "last known"; else the choice itself, pretty-printed and
        never as its menu label. A bare alias has no version and says so."""
        if self.resolved:
            name = mc.pretty_model(self.resolved)
            return name if self.confirmed else f"{name} (last known)"
        if self.model is None:
            return "Default"
        if self.model in mc.FAMILY_ALIASES:
            return f"latest {self.model.capitalize()}, version not yet known"
        return mc.pretty_model(self.model)

    def model_field_text(self):
        if not self.resolved:
            text = "Model: not yet known"
        else:
            suffix = "" if self.confirmed else " (last known)"
            text = f"Model: {mc.pretty_model(self.resolved)}{suffix}"
        effort = self.effort_phrase()
        return f"{text}, {effort}" if effort else text

    # ---- all -------------------------------------------------------------

    def sync(self):
        """Re-check the radio items against the current choices."""
        for menu, ids, current in ((self._mode_menu, self._mode_ids, self.mode),
                                   (self._model_menu, self._model_ids, self.model),
                                   (self._effort_menu, self._effort_ids, self.effort)):
            if not menu:
                continue
            for value, item_id in ids.items():
                item = menu.FindItemById(item_id)
                if item:
                    item.Check(value == current)
