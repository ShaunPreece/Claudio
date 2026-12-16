"""Self Drive: Claude operates another app or website on the user's behalf.

The Claudio window is not focused during a run, so the screen reader is busy
reading the app being driven and nothing Claudio writes is heard. Everything in
this package is built around that one fact: narration goes out through system
TTS (narrator.py), and when an answer is owed a dialog comes to the front to
take it (gate.py, ui/drive_dialog.py), then hands the front back.
"""
