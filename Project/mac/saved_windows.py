"""macOS's saved windows (`saved_windows`).

After a process with the same bundle identifier quits abnormally, AppKit
asks "reopen its windows?" in a modal alert, inside wx.App's own startup.
Python's identifier is shared by every source run and every test run, so
one killed run puts that alert in front of the next, which waits on it with
no window of its own: the test suite hangs in its first wx.App.

Registered defaults are the lowest-priority domain and are never written to
disk, so this changes nothing outside the process.
"""

from Foundation import NSUserDefaults


def ignore():
    NSUserDefaults.standardUserDefaults().registerDefaults_(
        {"ApplePersistenceIgnoreState": True})
