"""Self Drive's Mac acting channel on real apps, without a drive: opens a
note in TextEdit and a page in Safari, then brings each forward, fills in
TextEdit's text and presses Safari's sidebar button twice, printing each
ActionResult.

IT TAKES THE FRONT, so ask before running it. The app that was in front is
brought back at the end, and the apps it started are quit without saving.

Needs Accessibility for the process that runs it.

Run: .venv/bin/python DevTools/selfdrive_mac_act.py
"""

import os
import sys
import tempfile
import time

from AppKit import NSRunningApplication, NSWorkspace


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Project"))
from mac.selfdrive import apps, ax
from mac.selfdrive.native import NativeChannel


def _running(bundle_id):
    return bool(NSRunningApplication
                .runningApplicationsWithBundleIdentifier_(bundle_id).count())


def _quit(bundle_id):
    os.system(f"osascript -e 'tell application id \"{bundle_id}\" to quit' "
              ">/dev/null 2>&1")


def _say(what, result):
    print(f"{what}: landed {result.landed}, {result.evidence}: "
          f"{result.detail}")


def _target(channel, app_name):
    return next(t for t in channel.list_targets() if t.app == app_name)


def _number(channel, target, role, name=None):
    channel.describe(target)
    for index, (control, label) in channel._numbered[target.key].items():
        if control == role and (name is None or label == name):
            return index
    raise SystemExit(f"No {role} {name or ''} in {target.name}")


def main():
    front = NSWorkspace.sharedWorkspace().frontmostApplication()
    started = [bundle for bundle in ("com.apple.TextEdit", "com.apple.Safari")
               if not _running(bundle)]
    folder = tempfile.mkdtemp(prefix="selfdrive-act-")
    note = os.path.join(folder, "note.txt")
    with open(note, "w") as f:
        f.write("Before.")
    channel = NativeChannel()
    try:
        # launch takes an app; a file is opened the way Finder opens it.
        NSWorkspace.sharedWorkspace().openFile_withApplication_(
            note, "TextEdit")
        time.sleep(2)
        _say("launch_url example.com", channel.launch_url("https://example.com"))

        edit = _target(channel, "TextEdit")
        _say("focus TextEdit", channel.focus(edit))
        field = _number(channel, edit, "AXTextArea")
        _say("set_field", channel.set_field(edit, field, "After."))
        print("  TextEdit now reads:", channel.read(edit, index=field)
              .splitlines()[1:2])

        safari = _target(channel, "Safari")
        _say("focus Safari", channel.focus(safari))
        # Safari remembers whether its sidebar was open, so the button is
        # pressed by whichever name it has, twice, leaving it as it was.
        for _ in range(2):
            channel.describe(safari)
            name = next(label for _role, label
                        in channel._numbered[safari.key].values()
                        if label in ("show sidebar", "hide sidebar"))
            _say(f"activate {name}", channel.activate(
                safari, _number(channel, safari, "AXButton", name)))

        found = apps.find("calculator")
        print("find calculator:", found[:1])
    finally:
        for bundle in started:
            if bundle == "com.apple.TextEdit":
                os.system("osascript -e 'tell application \"TextEdit\" to "
                          "quit saving no' >/dev/null 2>&1")
            else:
                # terminate() from a process that is not in front is ignored
                # as activate is, so the app is asked through Apple events.
                _quit(bundle)
        if front is not None:
            # As the channel does: NSRunningApplication's activate is
            # ignored for a caller that is not in front.
            ax.ax.AXUIElementSetAttributeValue(
                ax.app_element(front.processIdentifier()), "AXFrontmost",
                True)
        os.remove(note)
        os.rmdir(folder)


if __name__ == "__main__":
    main()
