"""Keeping Claudio itself up to date.

NOT `updater.py` beside this package, which is about the user's Claude Code
install and has nothing to do with Claudio's own version.

Claudio reads one small signed file per track from a bucket, compares the
version in it with its own, and tells the user when a newer one exists. The
rule the whole feature is built on is that CHECKING IS AUTOMATIC AND
INSTALLING NEVER IS: an app that rearranges itself unannounced is worst for a
screen-reader user, who finds out by walking into the change.

The index format, version ordering and signature rules belong to the publishing
tool that writes the index, not to this package. `versions.py`, the file names
and the signature checks copy its rules, so a change made here alone leaves
Claudio misreading what that tool publishes.

What goes where:

  versions.py   SemVer ordering, and the track read off the running version
  signing.py    the public key, and Ed25519 verification that fails closed
  indexfile.py  the index document, parsed strictly
  check.py      the verdict, and where a track's files live
  http.py       the one opener, with Claudio's own User-Agent
  checker.py    fetch, verify, then parse, in that order
  downloader.py the installer download and the proof it is the right file
  restart.py    reopening this window once the installer has closed it
  phrases.py    every sentence the feature says

The window's part - when to ask, how to tell the user, and carrying the whole
download inside the dialog the decision was made in - is `ui/app_updates.py`.
"""
