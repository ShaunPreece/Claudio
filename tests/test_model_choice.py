"""The Model menu built from the CLI's initialize response."""

import model_choice as mc


# Shaped like the CLI's `models` list, trimmed to the fields that matter.
CLI_MODELS = [
    {"value": "default", "resolvedModel": "claude-opus-5-5",
     "displayName": "Default (recommended)",
     "description": "Opus 5.5 · Best for everyday, complex tasks",
     "supportsEffort": True,
     "supportedEffortLevels": ["low", "medium", "high", "xhigh", "max"]},
    {"value": "opus", "resolvedModel": "claude-opus-5-5",
     "displayName": "Opus 5.5", "supportsEffort": True,
     "supportedEffortLevels": ["max", "low", "high"]},
    {"value": "haiku", "resolvedModel": "claude-haiku-4-5-20251001",
     "displayName": "Haiku 4.5"},
    {"value": "claude-opus-4-6", "resolvedModel": "claude-opus-4-6",
     "displayName": "Opus 4.6", "supportsEffort": True,
     "supportedEffortLevels": ["low", "medium", "high", "max"]},
]


def by_value(options):
    return {o.value: o for o in options}


def test_default_maps_to_no_flag_and_names_its_model():
    opt = by_value(mc.options_from_cli(CLI_MODELS, None))[None]
    assert opt.label == "Default (Opus 5.5)"
    assert opt.resolved == "claude-opus-5-5"
    assert "·" not in opt.help


def test_default_names_the_model_the_settings_do():
    opts = by_value(mc.options_from_cli(CLI_MODELS, None, "haiku"))
    assert opts[None].label == "Default (Haiku 4.5)"
    assert opts[None].resolved == "claude-haiku-4-5-20251001"
    assert opts[None].effort_levels == ()
    assert len(opts) == len(CLI_MODELS)


def test_a_configured_long_context_model_is_found_in_the_list():
    for configured in ("opus[1m]", "claude-opus-5-5[1m]"):
        opt = by_value(mc.options_from_cli(CLI_MODELS, None, configured))[None]
        assert opt.label == "Default (Opus 5.5)"
        assert opt.resolved == "claude-opus-5-5"


def test_a_configured_model_not_in_the_list_is_still_named():
    opt = by_value(mc.options_from_cli(
        CLI_MODELS, None, "claude-opus-4-1[1m]"))[None]
    assert opt == mc.ModelOption(None, "Default (Opus 4.1)")


def test_aliases_are_marked_latest_and_ids_are_bare():
    opts = by_value(mc.options_from_cli(CLI_MODELS, None))
    assert opts["opus"].label == "Opus 5.5 (latest)"
    assert opts["claude-opus-4-6"].label == "Opus 4.6"


def test_effort_levels_follow_menu_order_and_support():
    opts = by_value(mc.options_from_cli(CLI_MODELS, None))
    assert opts["opus"].effort_levels == ("low", "high", "max")
    assert opts["haiku"].effort_levels == ()


def test_saved_choice_missing_from_list_stays_selectable():
    opts = by_value(mc.options_from_cli(CLI_MODELS, "claude-opus-4-1"))
    assert opts["claude-opus-4-1"].label == "Opus 4.1"
    # Unknown, so the menu offers every level rather than none.
    assert opts["claude-opus-4-1"].effort_levels is None


def test_unusable_list_yields_nothing():
    assert mc.options_from_cli(None, "opus") == []
    assert mc.options_from_cli([{"displayName": "no value"}], "opus") == []


def test_pretty_model_drops_snapshot_date():
    assert mc.pretty_model("claude-haiku-4-5-20251001") == "Haiku 4.5"
    assert mc.pretty_model("claude-opus-5-5") == "Opus 5.5"


def test_fallback_keeps_saved_pin():
    values = [o.value for o in mc.fallback_options("claude-opus-4-8")]
    assert None in values and "opus" in values and "claude-opus-4-8" in values


def test_a_list_without_default_still_labels_the_default():
    options = mc.options_from_cli([{"value": "opus"}], None)
    assert all(isinstance(o.label, str) and o.label for o in options)
    assert options[-1] == mc.ModelOption(None, "Default")
