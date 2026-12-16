"""What to tell the user about WHY a turn ended, from the result's
`terminal_reason`. Pure: no wx, no SDK imports.

The values are the CLI's own; the full list is in Claude Code's bundle beside
`aborted_tools`. Only the ones that leave the user with something to know or
do get a sentence: an ordinary finish, a stop the user asked for and a
deferred tool say nothing here.
"""

_CONTEXT_FULL = ("The conversation is too long for Claude to continue. Type "
                 "/compact to shrink it, or start a new conversation.")

_PROBLEMS = {
    "prompt_too_long": _CONTEXT_FULL,
    "blocking_limit": _CONTEXT_FULL,
    "rapid_refill_breaker": _CONTEXT_FULL,
    "image_error": "Claude could not read an image in this turn, so it stopped.",
    "model_error": "The model returned an error, so the turn stopped.",
    "malformed_tool_use_exhausted": ("Claude kept asking for tools in a form "
                                     "that could not be run, so it gave up."),
    "budget_exhausted": "The turn ran out of its budget.",
    "hook_stopped": "A hook stopped Claude from continuing.",
    "stop_hook_prevented": "A hook stopped Claude from continuing.",
    "max_turns": "Claude reached the most steps allowed in one turn.",
    "turn_setup_failed": "The turn could not be started.",
}

# HTTP statuses the API answers with that have a plain meaning.
_API_STATUS = {
    429: "Claude's service is limiting requests right now.",
    529: "Claude's service is overloaded right now.",
}

STOPPED = ("aborted_streaming", "aborted_tools")


def explain(reason, is_error=False, api_status=None):
    """The sentence for a turn that ended badly, or None when the ending
    needs no comment."""
    if reason in _PROBLEMS:
        return _PROBLEMS[reason]
    if reason == "api_error":
        status = _API_STATUS.get(api_status)
        if status is None and api_status and api_status >= 500:
            status = "Claude's service had a server error."
        return (status or "Claude's service returned an error.") + (
            " The turn stopped. Try sending your message again.")
    if reason in STOPPED or reason in ("completed", "tool_deferred",
                                       "background_requested"):
        return None
    if is_error:
        return "The turn ended with an error."
    return None
