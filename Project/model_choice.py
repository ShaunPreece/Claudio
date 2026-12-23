"""The permission modes and models offered in the Claude menu, and how a model
id is turned into something worth saying aloud. No wx here: the menus that
use these live in ui/model_menus.py.
"""

from typing import NamedTuple

import settings


MODE_DISPLAY = {
    # Claude Code's own names, so the menu matches the Claude app and its docs.
    "default":            "Manual",
    "acceptEdits":        "Accept edits",
    "plan":               "Plan",
    "auto":               "Auto",
    "bypassPermissions":  "Bypass permissions",
    "dontAsk":            "Don't ask",
}
# Modes confirmed before they are chosen from the menu, with what each does.
# Don't ask is the opposite of Bypass: Claude Code refuses any tool that is not
# already allowed in the permission settings, rather than running it.
CONFIRMED_MODES = {
    "bypassPermissions": (
        "Bypass permissions runs every tool without asking, including "
        "commands and file changes. Only use it if you are certain about "
        "what Claude will do."),
    "dontAsk": (
        "Don't ask never shows an approval dialog. Any tool that is not "
        "already allowed in your Claude Code permission settings is refused "
        "automatically, and Claude carries on without it."),
}
# Ctrl+P steps through these. The confirmed modes are left out so a keypress
# can never switch approvals off; from one of them, Ctrl+P returns to Manual.
# Ctrl+Shift+P reaches Bypass on its own key, behind the same confirmation.
CYCLE_MODES = ["default", "acceptEdits", "plan", "auto"]


def mode_name(mode):
    return MODE_DISPLAY.get(mode, mode)


FAMILY_ALIASES = {"fable", "opus", "sonnet", "haiku"}

EFFORT_LEVELS = ["low", "medium", "high", "xhigh", "max"]
EFFORT_DISPLAY = {
    "low":    "Low",
    "medium": "Medium",
    "high":   "High",
    "xhigh":  "Extra high",
    "max":    "Max",
}


def effort_name(level):
    return EFFORT_DISPLAY.get(level, level)


class ModelOption(NamedTuple):
    """One item of the Model menu.

    value: what is passed as --model; None passes nothing, so Claude Code uses
        the account or settings default.
    resolved: the concrete id the CLI says `value` maps to today, or None when
        not known.
    effort_levels: the effort levels the model accepts. None means not known
        (no live list yet), so every level is offered; an empty tuple means the
        model takes no effort setting at all.
    """
    value: str | None
    label: str
    resolved: str | None = None
    effort_levels: tuple | None = None
    help: str = ""


# Used until the CLI reports its own list, and when it reports none. A FAMILY
# ALIAS resolves to the newest model in the family that the installed CLI
# knows; a concrete id PINS a version so it does not move when a newer one
# ships.
FALLBACK_OPTIONS = [
    ModelOption(None,              "Default (use account setting)"),
    ModelOption("fable",           "Fable (latest)"),
    ModelOption("opus",            "Opus (latest)"),
    ModelOption("sonnet",          "Sonnet (latest)"),
    ModelOption("haiku",           "Haiku (latest)"),
]


def fallback_options(saved):
    return _with_saved(list(FALLBACK_OPTIONS), saved)


def options_from_cli(models, saved, configured=None):
    """The Model menu built from the `models` list in the CLI's initialize
    response, which is tailored to the account and carries each entry's
    resolved id and effort support. Empty if the list is missing or unusable,
    so the caller keeps what it has.

    `configured`: the model the user's Claude Code settings name, or None. The
    CLI's "default" entry describes the account's default and ignores it, so
    the Default item is then described from the configured model instead."""
    models = [m for m in models or [] if isinstance(m, dict) and m.get("value")]
    options = []
    seen = set()
    for m in models:
        # The CLI names its no-flag default "default"; passing that literally
        # as --model is not the same as passing nothing.
        value = None if m["value"] == "default" else m["value"]
        if value in seen:
            continue
        seen.add(value)
        if value is None and configured:
            options.append(_configured_default(models, configured))
            continue
        resolved = m.get("resolvedModel") or None
        name = m.get("displayName") or pretty_model(resolved or value)
        if value is None:
            label = f"Default ({pretty_model(resolved)})" if resolved else "Default"
        elif value in FAMILY_ALIASES:
            label = f"{name} (latest)"
        else:
            label = name
        options.append(ModelOption(value, label, resolved, _effort_levels(m),
                                   _help_text(m)))
    if not options:
        return []
    return _with_saved(options, saved)


def _effort_levels(entry):
    return tuple(level for level in EFFORT_LEVELS
                 if entry.get("supportsEffort")
                 and level in (entry.get("supportedEffortLevels") or ()))


def _help_text(entry):
    # The CLI separates phrases with a middle dot, which is read aloud as a
    # symbol name.
    return (entry.get("description") or "").replace(" · ", ", ")


def _configured_default(models, configured):
    """The Default item when the settings name a model. One the list does not
    offer keeps its name and no more: its id and effort levels are unknown."""
    # "opus[1m]" is "opus" with the longer context, and is listed as "opus".
    names = (configured, configured.removesuffix("[1m]"))
    entry = next((m for name in names for m in models
                  if name in (m["value"], m.get("resolvedModel"))), None)
    if entry is None:
        return ModelOption(None, f"Default ({pretty_model(names[-1])})")
    resolved = entry.get("resolvedModel") or None
    return ModelOption(None, f"Default ({pretty_model(resolved or names[-1])})",
                       resolved, _effort_levels(entry), _help_text(entry))


def _with_saved(options, saved):
    """Keep a saved choice selectable when the list does not offer it, such
    as a pinned id the CLI no longer lists: it still works as --model, and a
    menu with nothing checked would hide what is in use."""
    if any(o.value == saved for o in options):
        return options
    label = pretty_model(saved) if saved else "Default"
    return options + [ModelOption(saved, label)]


def pretty_model(model_id):
    """'claude-opus-4-8' -> 'Opus 4.8', 'claude-haiku-4-5-20251001' -> 'Haiku
    4.5'. The raw id if it is not that shape."""
    if not model_id:
        return model_id
    name = model_id[len("claude-"):] if model_id.startswith("claude-") else model_id
    parts = name.split("-")
    # A trailing snapshot date is not part of the version.
    if len(parts) > 1 and len(parts[-1]) == 8 and parts[-1].isdigit():
        parts = parts[:-1]
    if not parts or not parts[0]:
        return model_id
    family = parts[0].capitalize()
    version = ".".join(parts[1:])
    return f"{family} {version}".strip()


def _cache_key(model):
    # None (account default) has no stable version, so it gets its own slot.
    return model or "default"


def cached_resolved_model(model):
    """The concrete id menu choice `model` last resolved to, or None. Shown as
    "last known" until the CLI connects and reports the real one."""
    return settings.RESOLVED_MODEL_CACHE.get().get(_cache_key(model))


def save_resolved_model(model, model_id):
    cache = settings.RESOLVED_MODEL_CACHE.get()
    key = _cache_key(model)
    if cache.get(key) != model_id:
        cache[key] = model_id
        settings.RESOLVED_MODEL_CACHE.save(cache)
