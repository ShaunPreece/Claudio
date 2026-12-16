"""How much of Claude's working the transcript shows. Apart from the model so
the settings registry can declare the setting without loading the transcript.

TOOL_LINES keeps each tool request and cuts each result to the line it is
spoken as, so the work can be followed without reading its output."""

FULL = "full"
TOOL_LINES = "lines"
RESPONSES = "responses"
DETAIL_LEVELS = (RESPONSES, TOOL_LINES, FULL)


def detail_level(value):
    """`value` if it is a detail level, else the default, RESPONSES."""
    return value if value in DETAIL_LEVELS else RESPONSES
