"""Things said to the voice assistant that Claudio acts on itself instead of
sending to Claude."""

import re


# Only the WHOLE of what was said: "clear my flagged emails" is for Claude.
_NEW_CONVERSATION = frozenset({
    "clear", "clear the conversation", "clear conversation",
    "new conversation", "start a new conversation", "start new conversation",
    "new chat", "start again", "start over", "fresh start",
})

# The same rule: "stop the timer" and "cancel my meeting" are for Claude.
_STOP = frozenset({
    "stop", "stop it", "stop that", "stop now", "please stop", "stop please",
    "cancel", "cancel it", "cancel that",
    "never mind", "nevermind", "forget it", "thats enough", "enough",
    "be quiet", "quiet", "shush", "hush",
})

# The listen lock hears the whole room, where "enough" or "never mind" is
# usually said to somebody else. Only these stop a turn there.
_LOCK_STOP = frozenset({"stop", "stop it", "cancel", "cancel that"})

# Ends the listen lock. Said in the lock, never sent to Claude.
_STOP_LISTENING = frozenset({
    "stop listening", "stop listening please", "please stop listening",
    "stop listening now",
})


def _whole(text):
    """The words of `text` alone, without "Hey Claudio" ahead of them, which
    changes who a command is for and never which command it is."""
    text = after_name(text) or text
    # Apostrophes dropped rather than spaced, so "that's" is one word.
    text = (text or "").lower().replace("'", "").replace("’", "")
    return " ".join(re.sub(r"[^a-z ]+", " ", text).split())


def wants_new_conversation(text):
    """True if `text` asks for a fresh conversation and nothing else."""
    return _whole(text) in _NEW_CONVERSATION


def wants_stop(text):
    """True if `text` asks Claude to stop and nothing else."""
    return _whole(text) in _STOP


def wants_lock_stop(text):
    """True if `text`, heard in the listen lock, asks Claude to stop."""
    return _whole(text) in _LOCK_STOP


# Said before "stop listening" without changing what it asks: "Stop. Stop
# listening.", "Okay, stop listening".
_LEAD_INS = frozenset({"stop", "ok", "okay", "please", "right", "so", "claudio"})
# Said after a lock command without changing it: "Unmute Claudio".
_TRAILERS = frozenset({"please", "now", "claudio", "thanks"})


def _lock_command(text, phrases):
    words = _whole(text).split()
    while words and words[0] in _LEAD_INS and " ".join(words) not in phrases:
        words.pop(0)
    while words and words[-1] in _TRAILERS and " ".join(words) not in phrases:
        words.pop()
    return " ".join(words) in phrases


def wants_stop_listening(text):
    """True if `text` asks the listen lock to end."""
    return _lock_command(text, _STOP_LISTENING)


# Mutes the listen lock: it stays on, and acts on nothing but "unmute" and
# "stop listening". For a headset with no mute of its own. "Un-mute" reaches
# `_whole` as "un mute".
_MUTE = frozenset({
    "mute", "mute please", "please mute", "mute now", "mute the microphone",
    "mute microphone", "mute the mic", "mute mic",
})
_UNMUTE = frozenset({
    "unmute", "un mute", "unmute please", "please unmute", "unmute now",
    "unmute the microphone", "unmute microphone", "unmute the mic",
    "unmute mic", "stop muting", "mute off", "turn off mute", "turn mute off",
    "turn off the mute", "turn the mute off", "end mute", "cancel mute",
    "unmute yourself",
})


def wants_mute(text):
    """True if `text` asks the listen lock to mute."""
    return _lock_command(text, _MUTE)


def wants_unmute(text):
    """True if `text` asks a muted listen lock to listen again.

    THE LAST SENTENCE IS ENOUGH: "Okay, here we go. Unmute." Only a muted
    lock asks, and it acts on nothing else, so the looser match can do no
    more than unmute it. Mute keeps to the whole utterance, since a sentence
    ending a request to Claude must not silence the lock."""
    if _lock_command(text, _UNMUTE):
        return True
    sentences = [s for s in re.split(r"[.!?]+", text or "") if s.strip()]
    return len(sentences) > 1 and _lock_command(sentences[-1], _UNMUTE)


# Reading Claude's replies again, by voice key or listen lock. Whole phrases
# only: "repeat the test" is for Claude.
REPEAT = "repeat"
PREVIOUS = "previous"
NEXT = "next"
_READ_BACK = {
    REPEAT: frozenset({"repeat", "repeat that", "repeat it", "repeat please",
                       "say that again", "say it again", "again",
                       "repeat the message", "repeat message",
                       "repeat the last message", "repeat last message",
                       "read that again",
                       "last message", "read the last message",
                       "most recent message", "latest message",
                       "latest reply", "most recent reply",
                       "read the latest message"}),
    PREVIOUS: frozenset({"previous message", "previous", "go back",
                         "back", "the one before",
                         # Whisper's hearing of "previous message".
                         "previous passage", "previous messages",
                         "previous reply", "message before"}),
    NEXT: frozenset({"next message", "next", "next reply",
                     "next passage", "next messages",
                     "message after", "the one after", "go forward"}),
}


def read_back(text):
    """REPEAT, PREVIOUS or NEXT when `text` asks to hear a reply again,
    else None."""
    for which, phrases in _READ_BACK.items():
        if _lock_command(text, phrases):
            return which
    return None


# Said to a Self Drive, by voice key or listen lock: the buttons of its
# dialog, a pause, or an instruction. Whole phrases, so that the listen lock,
# which hears the whole room, acts only on what was plainly said to it.
DRIVE_PAUSE = "pause"
# "No" on its own: Skip at a question, a pause while the drive is running.
DRIVE_NO = "no"
_DRIVE_CONTINUE = frozenset({
    "continue", "carry on", "go ahead", "go on", "yes", "yeah", "yep",
    "yes continue", "yes go ahead", "do it", "yes do it",
})
_DRIVE_SKIP = frozenset({
    "skip", "skip it", "skip that", "skip this", "skip this one",
    "skip this step", "skip the step", "skip step",
})
_DRIVE_STOP = frozenset({
    "stop", "stop it", "cancel", "cancel that", "stop drive", "stop the drive",
    "stop driving", "cancel the drive", "end the drive", "stop self drive",
})
_DRIVE_PAUSE = frozenset({
    "wait", "pause", "hold on", "hang on", "wait a moment", "wait a second",
    "wait a minute", "pause the drive", "pause drive",
})
_DRIVE_NO = frozenset({"no", "nope", "no no"})
# "Take over" or "no" leads an instruction: "Take over, use the other
# folder". Speech recognition writes "take over" as one word as often as two.
# "No" needs the punctuation recognition writes for a pause after it, so
# "no problem" is not taken as an instruction to do "problem".
_DRIVE_LEAD = re.compile(
    r"^\s*(?:(take\s*-?\s*over)\b[\s,.:;!?-]*|(no)\s*[,.:;!?-]+\s*)(.*)$",
    re.IGNORECASE | re.DOTALL)


def drive_command(text):
    """(what, instruction) for words said to a drive, or None for words
    that are none of its commands. `what` is a `selfdrive.choices` answer,
    DRIVE_PAUSE or DRIVE_NO; `instruction` is what follows "take over" or
    "no", as said, and empty for everything else."""
    from selfdrive import choices

    for what, phrases in ((choices.CONTINUE, _DRIVE_CONTINUE),
                          (choices.SKIP, _DRIVE_SKIP),
                          (choices.ABORT, _DRIVE_STOP),
                          (DRIVE_PAUSE, _DRIVE_PAUSE),
                          (DRIVE_NO, _DRIVE_NO)):
        if _lock_command(text, phrases):
            return what, ""
    led = _DRIVE_LEAD.match(text or "")
    if led is None:
        return None
    instruction = led.group(3).strip()
    if led.group(2) and not _whole(instruction):
        return DRIVE_NO, ""
    return choices.TAKE_OVER, instruction if _whole(instruction) else ""


# Switching who the user talks to, by voice key or listen lock. Only a short
# name after the verb (`_NAME_WORDS`), so "talk to me about the hallway
# sensor" is a prompt, not a project called "me about the hallway sensor".
_TALK_VERBS = ("talk to", "speak to")
# These also begin ordinary requests ("switch to dark mode", "go back to the
# last commit"), so they switch only to a project that is open; anything else
# after them is a prompt.
_SWITCH_VERBS = ("go back to", "back to", "switch to")
_ASSISTANT = frozenset({"assistant", "the assistant", "voice assistant",
                        "the voice assistant"})
_WHICH = frozenset({
    "which project", "which project is this", "which window",
    "who am i talking to", "who am i speaking to", "where am i",
    "what am i talking to",
})
# The longest project name a switch is listened for, in words.
_NAME_WORDS = 4

ASSISTANT = "assistant"
PROJECT = "project"
OPEN_PROJECT = "open project"
WHICH = "which"


def switch(text):
    """(ASSISTANT, None), (WHICH, None) for asking where the words are
    going, (PROJECT, the name as said), or (OPEN_PROJECT, the name as said),
    which is a switch only if a project of that name is open and otherwise a
    prompt. None for a prompt."""
    said = _whole(text)
    for lead_in in ("ok ", "okay ", "right ", "now ", "claudio "):
        if said.startswith(lead_in):
            said = said[len(lead_in):]
    if said in _WHICH:
        return WHICH, None
    for verbs, kind in ((_TALK_VERBS, PROJECT), (_SWITCH_VERBS, OPEN_PROJECT)):
        for verb in verbs:
            if said.startswith(verb + " "):
                rest = said[len(verb) + 1:]
                if rest in _ASSISTANT:
                    return ASSISTANT, None
                if 0 < len(rest.split()) <= _NAME_WORDS:
                    return kind, rest
                return None
    return None


# The greeting, then one word, then punctuation, which is how Whisper writes
# a pause: "Hey Claudio, what time is it?". Not "Claudio's settings dialog"
# or "Claudio should start faster", which are about the app, said to a
# project. THE GREETING IS REQUIRED: on long recordings Whisper writes its
# hint words where nothing was said, the name among them ("Claudio,
# VoiceOver, Claudio, the paragraph..."), and "hey" is not a hint word.
# "Hay" is how Whisper writes "hey" in some voices.
_ADDRESS = re.compile(
    r"^\s*(?:hey|hay|hi|ok|okay)[\s,]+([a-z]+)\s*[,.!?:;]+\s*(.*)$",
    re.IGNORECASE | re.DOTALL)
# Said without a pause, there is no punctuation: "Hey Claudio stop". Only
# after a greeting nobody opens a remark with, which "OK" is ("OK Claudio
# should start faster"), and not for "Hey Claude Code is slow today".
_ADDRESS_RUN_ON = re.compile(
    r"^\s*(?:hey|hay|hi)[\s,]+([a-z]+)\s+(?!code\b)(.*)$",
    re.IGNORECASE | re.DOTALL)

# Whisper does not know the name, though primed with it (`service.HOTWORDS`),
# and writes it differently from one sentence to the next: Claudio, Cloudio,
# Claudeio, Claudia, and Claude, which it is also primed with. So the word
# after the greeting counts as the name when it starts as the name does and
# is within this many letters of it, rather than matching a list of the
# spellings seen so far. "Claude" is two away, "cloud" three.
_NAME_LETTERS = 2


def _is_name(word):
    word = word.lower()
    return word[:1] in ("c", "k") and _letters_apart(word, "claudio") <= _NAME_LETTERS


def _letters_apart(a, b):
    """How many letters must be added, removed or changed to turn `a` into
    `b`."""
    previous = list(range(len(b) + 1))
    for i, letter in enumerate(a, 1):
        current = [i]
        for j, other in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1,
                               previous[j - 1] + (letter != other)))
        previous = current
    return previous[-1]


_NAME_ALONE = re.compile(r"^\s*(?:hey|hay|hi|ok|okay)[\s,]+([a-z]+)[\s,.!?:;]*$",
                         re.IGNORECASE)


def name_alone(text):
    """Whether `text` is "Hey Claudio" with nothing after it: the user
    calling the assistant before saying what they want."""
    found = _NAME_ALONE.match(text or "")
    return found is not None and _is_name(found.group(1))


def after_name(text):
    """What follows "Hey Claudio," at the start of `text`, or None when it
    does not start by addressing Claudio."""
    text = text or ""
    found = _ADDRESS.match(text) or _ADDRESS_RUN_ON.match(text)
    if found is None or not _is_name(found.group(1)):
        return None
    return found.group(2).strip()


def claudio_request(text):
    """What follows "Hey Claudio," at the start of `text`, for the assistant
    alone, or None. Whatever it is: "Hey Claudio, stop" stops the assistant,
    and never the project in front."""
    rest = after_name(text)
    if rest is None or not _whole(rest):
        return None
    return rest[0].upper() + rest[1:]
