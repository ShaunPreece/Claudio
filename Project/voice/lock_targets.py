"""Finding the open project a name spoken to the listen lock means.

Whisper writes a folder name the way it sounds ("hydro" for Hydra, "access
caster" for Access Caster), so names are compared as letters and digits only,
and closely enough rather than exactly. Pure, so it is tested without windows.
"""

import difflib
import re


# How alike a spoken name and a folder name must be, as difflib's ratio of the
# two with spaces and punctuation removed. "hydro" and "hydra" score 0.8.
CLOSE_ENOUGH = 0.75


def _letters(name):
    return re.sub(r"[^a-z0-9]+", "", (name or "").lower())


def match(spoken, names):
    """The names in `names` that `spoken` means: one exactly, else every
    name tied for closest above `CLOSE_ENOUGH`. Empty for none."""
    said = _letters(spoken)
    if not said:
        return []
    exact = [name for name in names if _letters(name) == said]
    if exact:
        return exact[:1]
    scores = [(difflib.SequenceMatcher(None, said, _letters(name)).ratio(),
               name) for name in names]
    best = max((score for score, _name in scores), default=0)
    if best < CLOSE_ENOUGH:
        return []
    return [name for score, name in scores if score == best]

