"""Markdown to plain text, for anything that is SPOKEN rather than rendered.

Used by the assistant's voice and by Self Drive's speech; unflattened,
markdown reads aloud as "star star" and backticks.
"""

import re


def markdown_to_speech(text):
    """Keep the words, drop the syntax, so what is spoken carries the words
    of the reply on screen."""
    # Fenced code blocks: keep the inner code, drop the fences.
    text = re.sub(r"```[^\n]*\n(.*?)```", r"\1", text, flags=re.S)
    text = re.sub(r"`([^`]+)`", r"\1", text)                 # inline code
    text = re.sub(r"\*\*([^*]+)\*\*", r"\1", text)           # **bold**
    text = re.sub(r"__([^_]+)__", r"\1", text)               # __bold__
    text = re.sub(r"\*([^*]+)\*", r"\1", text)               # *italic*
    text = re.sub(r"(?<!\w)_([^_]+)_(?!\w)", r"\1", text)    # _italic_
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r"\1", text)  # [t](url)
    text = re.sub(r"(?m)^#{1,6}\s+", "", text)               # heading marks
    text = re.sub(r"(?m)^\s*[-*]\s+", "", text)              # bullet marks
    text = re.sub(r"(?m)^\s*\d+\.\s+", "", text)             # ordered marks
    text = re.sub(r"(?m)^\s*[-*_]{3,}\s*$", "", text)        # horizontal rules
    return text
