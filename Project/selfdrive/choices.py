"""What App settings and the user guide show of Self Drive, readable where
Self Drive itself is not available: its modes, the user's answers and its
default voice.
"""

# The user's answers in a Self Drive dialog. CONTINUE, NOT "APPROVE": the same
# button answers a step waiting to happen and a run paused because the user
# touched the machine, and "approve" only fits the first.
CONTINUE = "continue"
SKIP = "skip"
ABORT = "abort"
TAKE_OVER = "take_over"

# How much a run asks. The value is also the name spoken at the start of a
# drive, so it must read well aloud.
#
#   STEP_BY_STEP  every action waits for the user to continue.
#   SUPERVISED    actions are announced and go through, except one whose
#                 description says it cannot be undone, which is asked about.
#   UNATTENDED    nothing is ever asked, not even before a purchase.
STEP_BY_STEP = "step by step"
SUPERVISED = "supervised"
UNATTENDED = "unattended"
MODES = (STEP_BY_STEP, SUPERVISED, UNATTENDED)
# What each mode is called in a list the user chooses from, in MODES order.
MODE_LABELS = (
    "Ask me before every action",
    # NOT "narrate": one letter from Narrator, and read as a screen reader
    # setting.
    "Speak each step, ask only before anything permanent",
    "Unattended, never ask",
)

# What is saved for "no voice of our own". A label rather than an empty value,
# because it is also the first entry of the list the voice is chosen from.
SYSTEM_DEFAULT_VOICE = "System default"

