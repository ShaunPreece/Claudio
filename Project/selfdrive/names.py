"""Matching what the user names to what is there: an installed app by the words
a person would say, a tray icon by its app, and a web address by its scheme.
Each system lists its own apps; the matching is shared.

NAMES DO NOT MATCH LITERALLY. The shortcut is "RODECaster App", its window
"RØDECaster App", and the user says "Rode Control". So matching folds accents,
drops punctuation and scores on words.
"""

import difflib
import math
import re
import unicodedata
import urllib.parse


# Entries that are never what somebody meant by "open X". An uninstaller
# matching the app's own name is the dangerous one.
_NEVER = ("uninstall", "readme", "release notes", "documentation", "website",
          "help", "support", "licence", "license", "changelog", "user guide",
          "manual")

# How alike two names must be letter by letter to count as a match when their
# words do not: picked so that "quill4all" (0.8) meets "QUILL for All".
_SPELT_ALIKE = 0.75


def never_meant(label):
    """Whether an app list entry is never what "open X" meant, such as an
    app's uninstaller or its user guide."""
    return any(word in label.lower() for word in _NEVER)


def _plain(text):
    """Case-folded and without accents. Ø does not decompose under NFKD, so it
    is replaced by hand."""
    text = text.replace("Ø", "O").replace("ø", "o")
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c)).casefold()


def fold(text):
    """`_plain` without punctuation, so RØDECaster meets Rodecaster, for
    scoring by words."""
    return re.sub(r"[^a-z0-9 ]+", " ", _plain(text)).strip()


def name_key(text):
    """A name as compared for being the same app: case and accents folded,
    SYMBOLS KEPT. Folded, "Notepad++" is "notepad", and Windows Notepad would
    be dropped as its repeat."""
    return " ".join(_plain(text).split())


def _weights(labels):
    """How much each word is worth, by how rare it is across the app list.

    A COMMON WORD MUST NOT DECIDE A MATCH: "control" is in half the
    shortcuts, so unweighted, "Rode Control" ranks Control Panel above
    RODECaster App. Rarity weighting needs no stop-word list.
    """
    counts = {}
    for label in labels:
        for word in set(fold(label).split()):
            counts[word] = counts.get(word, 0) + 1
    total = max(1, len(labels))
    weights = {word: math.log(1 + total / count) for word, count in counts.items()}
    # A word in NO entry ("rode", inside "rodecaster") is the most distinctive
    # thing the user said, so it gets the highest weight.
    weights[None] = math.log(1 + total)
    return weights


def _score(wanted, candidate, weights):
    """How well an app's name answers the request, from 0 to 1, by weighted
    words, prefixes and fragments."""
    want = [w for w in fold(wanted).split() if w]
    have = set(fold(candidate).split())
    if not want or not have:
        return 0.0
    joined_have = "".join(sorted(have))
    earned = 0.0
    possible = 0.0
    for word in want:
        weight = weights.get(word, weights.get(None, 1.0))
        possible += weight
        if word in have:
            earned += weight
        elif len(word) >= 3 and any(h.startswith(word) for h in have):
            # "rode" against "rodecaster": just under an exact word.
            earned += weight * 0.9
        elif len(word) >= 4 and word in joined_have:
            earned += weight * 0.5
    by_words = earned / possible if possible else 0.0
    return max(by_words, _spelling(wanted, candidate))


def _spelling(wanted, candidate):
    """How alike two names are letter by letter with the spaces taken out,
    from 0 to 1, or 0 below `_SPELT_ALIKE`. Catches the names no word
    matches: "quill4all" shares no word with "QUILL for All"."""
    ratio = difflib.SequenceMatcher(
        None, fold(wanted).replace(" ", ""),
        fold(candidate).replace(" ", "")).ratio()
    return ratio if ratio >= _SPELT_ALIKE else 0.0


def rank(name, entries, limit=5):
    """The (label, path) entries that might be what `name` asked for, best
    first, as (label, path, score) triples. The score lets the caller ask
    rather than pick when two matches are close."""
    weights = _weights([label for label, _path in entries])
    scored = [(_score(name, label, weights), label, path)
              for label, path in entries]
    scored = [item for item in scored if item[0] > 0]
    scored.sort(key=lambda item: (-item[0], len(item[1])))
    # THE NAME ITSELF IS NO QUESTION. Every word of "QUILL for All" is also in
    # "QUILL for All User Guide", so by score the two tie.
    exact = [(label, path, score) for score, label, path in scored
             if name_key(label) == name_key(name)]
    if exact:
        return exact[:1]
    return [(label, path, score) for score, label, path in scored[:limit]]


def icon_for(app_label, labels):
    """The tray icon belonging to an app, or None.

    BY THE APP'S OWN NAME, NEVER BY WHAT THE USER SAID. Tooltips carry status
    words, so "Settings" scores perfectly against "NVIDIA Settings, driver
    update available". The icon must START with the name the app list
    resolved the request to, on a word boundary.
    """
    wanted = fold(app_label)
    if not wanted:
        return None
    for label in labels:
        folded = fold(label)
        if folded == wanted or folded.startswith(wanted + " "):
            return label
    return None


def is_web_address(url):
    """Whether `url` is an http or https address, the only kind a drive opens
    as a page. A host with an unmatched square bracket makes urlsplit raise,
    and is no address."""
    try:
        return urllib.parse.urlsplit(url).scheme.lower() in ("http", "https")
    except ValueError:
        return False


# The first word of the item that opens an app's window, whatever follows it:
# "Open AccessCaster", "Show", "Restore window".
_OPEN_WORDS = ("open", "show", "restore")


def opening_item(names, app_label):
    """The menu item that opens the app's window, or None.

    BY ITS FIRST WORD, so "Open AccessCaster" and "Show" both count and
    "Open log folder" counts only when nothing better is there: an item that
    also names the app wins, then the shortest.
    """
    wanted = fold(app_label)
    candidates = [name for name in names
                  if fold(name).split()[:1] and
                  fold(name).split()[0] in _OPEN_WORDS]
    if not candidates:
        return None
    naming = [name for name in candidates if wanted and wanted in fold(name)]
    return min(naming or candidates, key=len)
