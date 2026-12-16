"""The About box (Help menu). Explains what Claudio is, the problem it solves, how
it compares to the Claude Code terminal, and the version you are running.
"""

import app_version
from system_names import COMPUTER, OS_NAME, SCREEN_READERS
from ui.text_dialog import TextDialog


def _about_text():
    """The full About text, with the live version line at the top so the screen
    reader announces it first."""
    return (
        f"Claudio. {app_version.about_text()}.\n"
        "Developed by Shaun Preece.\n"
        "\n"
        "WHAT CLAUDIO IS\n"
        "\n"
        f"Claudio is an accessible {OS_NAME} desktop front-end for Claude Code, "
        "built for screen-reader users. The name is Claude plus audio: it can "
        "read Claude's replies aloud. Instead of driving Claude Code through a "
        "terminal, Claudio talks to Claude Code through the official Claude "
        "Agent SDK and renders everything into ordinary, fully accessible "
        f"native {OS_NAME} controls: a conversation you read like any document, a "
        "message box you type into, and true modal dialogs when Claude needs "
        "your approval.\n"
        "\n"
        "WHAT IT SOLVES\n"
        "\n"
        "Running Claude Code in a terminal is hard with a screen reader. "
        "Terminals constantly redraw the screen, use spinners and live regions, "
        "and emit colour codes, so screen readers cannot reliably tell what is "
        "new. The experience is slow, noisy and confusing. Claudio removes the "
        "terminal from the loop entirely. You get a normal window that behaves "
        f"the way {SCREEN_READERS} expect, so you "
        "can read replies at your own pace, catch every approval prompt, and "
        "never lose your place.\n"
        "\n"
        "HOW IT COMPARES TO THE TERMINAL\n"
        "\n"
        "For day-to-day work on projects that live on the machine in front of "
        "you, Claudio loses almost nothing, and most of what it does lose is "
        "terminal user-interface clutter that was painful with a screen reader "
        "anyway. It uses the same Claude account, settings, CLAUDE.md, MCP "
        "servers, hooks, skills and custom commands as the terminal.\n"
        "\n"
        "Remote Control from a phone or the web works in Claudio's own window "
        "(the Remote Control item in the Sessions menu), and the Project "
        "Launcher on the Phone tab of App settings lets the phone open a "
        f"project on this {COMPUTER} without anyone at it. A few "
        "interactive terminal pickers (model, permissions, resume) do not work "
        "through the SDK, so Claudio provides its own accessible versions in its "
        "menus. Signing in happens inside Claudio, with a terminal as the "
        "fallback. And a "
        "headless machine with no screen still needs the terminal over SSH, "
        "because Claudio needs a desktop to draw its window on.\n"
        "\n"
        "A MESSAGE FROM SHAUN\n"
        "\n"
        "As a blind screen reader user, I built Claudio because the terminal "
        "was the weakest part of working with Claude Code, even with screen "
        "reader mode enabled. Reviewing the conversation inside the terminal "
        "requires some real screen reader gymnastics and even then can be "
        "unreliable and slow. This app removes a lot of those problems. In "
        "Claudio, each response is spoken aloud as it happens and the whole "
        "conversation is navigable message by message, and by list, with "
        "single-letter quick nav keys. It also removes a lot of un-needed "
        "screen reader "
        "noise such as spinner announcements and tool calls. I now use this "
        "app exclusively, no terminal, no Claude app or website. Every "
        "project is built using Claudio, including Claudio itself! That is "
        "how I know this is the more accessible option for working with "
        "Claude Code.\n"
        "\n"
        "Have fun & keep building!\n"
        "Shaun."
    )


class AboutDialog(TextDialog):
    def __init__(self, parent):
        super().__init__(
            parent, "About Claudio", "About Claudio", "&About:",
            _about_text(), (560, 480),
        )
