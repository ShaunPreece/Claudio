"""Whether VoiceOver reads a long announcement to the end, which decides how
large `chat.speech.CHUNK_LIMIT` can be on a Mac. Apple documents no limit.

Posts announcements of growing length, the way `mac.announce` posts a reply
piece, and times VoiceOver's output for each (`mac.voiceover_audio`). If
VoiceOver reads each one whole, seconds per thousand characters stays about
the same at every length; where it cuts a line short, that figure drops.
Every time includes VoiceOver's output tail of about 3 seconds, which counts
for most in the shortest line.

VoiceOver speaks an app's announcements only while the app is active, so the
probe opens a window and keeps it in front. Run it with nobody at the Mac:
any key pressed in the window, or another app taking the front, spoils the
line being timed, and the probe ends. VoiceOver talks for several minutes.

Run: .venv/bin/python DevTools/announce_length_probe.py [lengths...] [--log FILE]
Default lengths: 500 2000 5000 10000 20000.
"""

import argparse
import os
import sys
import time
from datetime import datetime


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Project"))

import wx
from AppKit import NSApplication

from mac.announce import _post
from mac.voiceover_audio import VoiceOverAudio


POLL_MS = 50
# Longer than any pause VoiceOver leaves between sentences or paragraphs.
QUIET_FOR = 1.0
STARTS_WITHIN = 3.0
# Between lines, so one line's tail cannot be timed as the next line's sound.
SETTLE = 3.0

_SENTENCES = (
    "The quick brown fox jumps over the lazy dog near the river bank.",
    "A screen reader turns the text on the screen into speech or braille.",
    "This sentence is here only to make the announcement longer.",
    "Long replies are split into pieces before they are spoken.",
    "Each piece waits for the one before it to finish.",
    "The probe times how long VoiceOver keeps talking.",
    "Paragraphs are separated by a blank line, as they are in a reply.",
    "Nothing in this text needs to be remembered.",
)


def sample_text(length):
    """Plain prose of about `length` characters, in paragraphs of four
    sentences, ending with a sentence that says the end was reached."""
    ending = "This is the end of the test announcement."
    paragraphs, sentences, size, i = [], [], len(ending), 0
    while size < length:
        sentence = _SENTENCES[i % len(_SENTENCES)]
        sentences.append(sentence)
        size += len(sentence) + 1
        i += 1
        if len(sentences) == 4:
            paragraphs.append(" ".join(sentences))
            sentences = []
            size += 1
    sentences.append(ending)
    paragraphs.append(" ".join(sentences))
    return "\n\n".join(paragraphs)


class Probe(wx.Frame):
    def __init__(self, lengths, log):
        super().__init__(None, title="Announcement length probe")
        wx.StaticText(wx.Panel(self), label=(
            "VoiceOver is being timed. Press any key to stop."))
        self._lengths = list(lengths)
        self._log = log
        self._audio = VoiceOverAudio()
        self._results = []
        self._timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._tick, self._timer)
        self.Bind(wx.EVT_CHAR_HOOK, self._on_key)
        self._state = None
        self.Show()
        self.Raise()
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        self._write(f"Started {datetime.now():%H:%M:%S}. "
                    f"Lengths: {' '.join(map(str, self._lengths))}")
        wx.CallLater(int(SETTLE * 1000), self._next)

    def _write(self, line):
        print(line, flush=True)
        if self._log:
            with open(self._log, "a", encoding="utf-8") as f:
                f.write(line + "\n")

    def _on_key(self, event):
        self._finish("Stopped by a key press: the last line was not timed.")

    def _next(self):
        if not self._lengths:
            self._finish("Done.")
            return
        if self._audio.playing() is None and self._results:
            self._finish("VoiceOver's output can no longer be read.")
            return
        length = self._lengths.pop(0)
        text = sample_text(length)
        _post(text, "queued")
        now = time.monotonic()
        self._state = {"chars": len(text), "sent": now, "first": None,
                       "last": None}
        self._timer.Start(POLL_MS)

    def _tick(self, _event):
        if not NSApplication.sharedApplication().isActive():
            self._finish("Another app came to the front: VoiceOver stops "
                         "speaking a background app's announcement.")
            return
        s = self._state
        now = time.monotonic()
        playing = self._audio.playing()
        if playing:
            if s["first"] is None:
                s["first"] = now
            s["last"] = now
        if s["first"] is None:
            if now - s["sent"] >= STARTS_WITHIN:
                self._timer.Stop()
                self._write(f"{s['chars']:>6} chars: no sound within "
                            f"{STARTS_WITHIN:g} s (dropped, or VoiceOver "
                            "output unreadable)")
                wx.CallLater(int(SETTLE * 1000), self._next)
            return
        if now - s["last"] < QUIET_FOR:
            return
        self._timer.Stop()
        seconds = s["last"] - s["first"]
        per_k = seconds / s["chars"] * 1000
        self._results.append((s["chars"], seconds))
        self._write(f"{s['chars']:>6} chars: {seconds:7.1f} s, "
                    f"{per_k:5.1f} s per thousand characters")
        wx.CallLater(int(SETTLE * 1000), self._next)

    def _finish(self, reason):
        self._timer.Stop()
        self._write(reason)
        if len(self._results) >= 2:
            # The slope between the two shortest lines removes the fixed tail.
            (c1, t1), (c2, t2) = self._results[0], self._results[1]
            if c2 != c1:
                rate = (t2 - t1) / (c2 - c1)
                tail = t1 - rate * c1
                self._write(f"Speech rate from the two shortest: "
                            f"{rate * 1000:.1f} s per thousand characters, "
                            f"tail {tail:.1f} s.")
                for chars, seconds in self._results[2:]:
                    expected = tail + rate * chars
                    self._write(f"{chars:>6} chars: heard {seconds:.0f} s of "
                                f"an expected {expected:.0f} s "
                                f"({seconds / expected:.0%})")
        wx.CallAfter(self.Destroy)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("lengths", nargs="*", type=int,
                        default=[500, 2000, 5000, 10000, 20000])
    parser.add_argument("--log")
    args = parser.parse_args()
    if VoiceOverAudio().playing() is None:
        print("VoiceOver's output cannot be read: is VoiceOver on, and has "
              "it spoken since it started?")
    app = wx.App()
    Probe(sorted(args.lengths), args.log)
    app.MainLoop()


if __name__ == "__main__":
    main()
