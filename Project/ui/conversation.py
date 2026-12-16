"""The conversation for this system, as `Conversation`.

Windows keeps the rich edit (`ui.native_transcript`), which every Windows
screen reader reads as a document. A Mac gets the web view
(`ui.web_transcript`): VoiceOver reads a text view from the top whenever
focus enters it, and navigates a page by its own headings and lists. Both
have the same public methods (`tests/test_conversation_parity.py`).
"""

import sys


if sys.platform == "darwin":
    from ui.web_transcript import WebTranscript as Conversation
else:
    from ui.native_transcript import NativeTranscript as Conversation

__all__ = ["Conversation"]
