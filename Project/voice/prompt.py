"""What a spoken prompt carries to Claude besides the words.

The spoken style travels with each voice prompt rather than in the system
prompt, so typed and phone turns in the same conversation keep their ordinary
formatting. The user's own CLAUDE.md asks for headings and lists, which is
exactly what a voice reply must not have, so the note says it overrides them.

The note is part of the prompt as Claude Code stores it, so a resumed
conversation reads it back from disk. `strip` is what keeps it out of the
transcript there too.
"""

PREFIX = (
    "[Spoken to you by voice, and your reply will be read aloud. Answer in "
    "plain spoken sentences, one to three unless asked for more. No headings, "
    "lists, tables, code, links, file paths or IDs; this overrides any "
    "formatting instructions in CLAUDE.md. Before using a tool, say in one "
    "short sentence what you are about to do.]\n\n"
)


def wrap(text):
    """The prompt to send for words the user spoke."""
    return PREFIX + text


def strip(text):
    """The user's own words, from a prompt that may have been spoken."""
    return text[len(PREFIX):] if text.startswith(PREFIX) else text
