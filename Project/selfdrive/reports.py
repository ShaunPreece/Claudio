"""What Claude is told after a step: its outcome, what the target announced,
and how a wait ended."""

from .channel import NOT_SENT, READER, REDREW


def took_over(said, advice):
    # Not "did it themselves": a take over by voice leaves the machine
    # untouched, and `advice` already covers what they may have done.
    return f"The user took over. They say: {said}\n{advice}"


def announced(heard, when):
    """What the target said to the user's screen reader, as a sentence. An
    empty list says nothing: silence is not news on every result, and the
    tool descriptions say where announcements appear."""
    if not heard:
        return ""
    return f"{when}, the app announced: " + "; ".join(
        f"'{text}'" for text in heard) + "."


def report(step, answered=False):
    """`outcome`, with what the target announced either side of the step.
    `answered` is True when the step's `until` wait saw the app respond.

    BEFORE AND DURING ARE KEPT APART. A message still arriving from the last
    step is not this one's, and crediting it here would pass a test that
    should have failed.
    """
    parts = [
        announced(step.get("heard_before"), "Before this step"),
        outcome(step, answered or bool(step.get("heard"))),
        announced(step.get("heard"), "While it happened"),
    ]
    return " ".join(part for part in parts if part)


def outcome(step, answered=False):
    """Turn a step's outcome into what Claude is told. `answered` is True when
    the app responded in a way the step itself could not see: an announcement
    during it, or its `until` wait being met.

    Blunt about not knowing: success reported without evidence teaches the
    model to trust a channel that cannot see, and the repeated click that
    follows is the expensive kind of mistake. Blunt only when there IS no
    evidence: "no way to tell" beside the app's own answer contradicts it.
    """
    result = step.get("outcome")
    detail = step.get("detail") or ""
    landed = step.get("landed")
    # FIRST, ahead of whether the step worked: a plan carried on unchanged
    # repeats work the user has just done.
    said = step.get("user_says")
    if said:
        return took_over(
            said, "Do what they asked. Everything you had planned is out of "
                  "date, so look again before you act, and do not repeat "
                  "anything they may already have done.")
    # Prepended: it changes what everything after it is worth. Only a run
    # the user let go on reaches a step, as Stop ends it, so this says they
    # chose to continue: told only that they meddled, Claude ends the drive.
    meddled = (
        "The user used their own keyboard or mouse, which paused the drive, "
        "and then chose to continue, so carry on with the task. Anything you "
        "found before this may have moved or changed: look again before you "
        "act. "
        if step.get("interfered") else ""
    )
    if result != "done":
        return f"{meddled}{result}. {detail}".strip()
    if meddled:
        return f"{meddled}The step reports: {detail}".strip()
    if step.get("evidence") == NOT_SENT and not landed:
        # A rehearsal. "It did not land" would read as a failure, and a run
        # that believes its first step failed talks itself into stopping.
        return (
            f"{detail} That is expected and is not a failure. Carry on through "
            f"the whole task as though it had worked, describing each step."
        )
    # A redraw is not proof, but "no way to tell, look again" beside it sends
    # Claude to look for an effect it has already been told about.
    if landed is None and answered:
        # The app's answer follows; the channel's "nothing changed" would
        # contradict it.
        return f"Sent ({step.get('action') or detail})."
    if landed is None and step.get("evidence") == REDREW:
        return f"Sent ({detail})."
    if landed is None and step.get("evidence") == READER:
        return (
            f"Sent to your screen reader ({detail}). Where it landed cannot "
            f"be confirmed, so say so rather than claim it."
        )
    if landed is None:
        return (
            f"Sent, but there was no way to tell whether it had any effect "
            f"({detail}). Do NOT repeat it. Look again and say what you find, "
            f"or use wait_for if the app may take a while to answer."
        )
    if landed is False:
        return f"It did not land ({detail})."
    return f"Done ({detail})."


def with_wait(description, spec):
    """A step's description with its `until` wait said on the end, so the user
    hears the wait as part of the step rather than as a step of its own.

    The model is asked to say the wait in plain words itself, and the
    description is then left alone. This is the fallback for when it does
    not: the search words read out bare ("wait for 'across'") mean little,
    but say that a wait is coming."""
    if "wait" in description.casefold():
        return description
    text = (spec.get("text") or "").strip()
    if text and spec.get("gone"):
        wait = f"'{text}' to go"
    elif text and spec.get("changes"):
        wait = f"the '{text}' line to change"
    elif text:
        wait = f"'{text}'"
    elif spec.get("focus"):
        wait = "focus to move"
    else:
        wait = "the result"
    return f"{description.rstrip(' .')}, and wait for {wait}"


def waited(result, condition, after):
    """How a wait ended, as a sentence. `after` says what the time is
    counted from."""
    took = f"{result.elapsed:.1f} seconds"
    if result.found:
        return f"{took} {after}, {result.found.rstrip('.')}."
    return (f"Nothing happened in the {took} {after}: {condition.missed()}. "
            f"Look or read once to check before deciding it failed, or wait "
            f"again if the app may still be working.")
