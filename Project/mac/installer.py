"""macOS's update installer (`selfupdate.installer`): the disk image the
build makes, swapped into place by a helper script once every Claudio has
quit.

A MAC HAS NO RESTART MANAGER, so Claudio does what it does on Windows: asks
every Claudio process to quit (the window that asked included), and the
helper reopens the app with `restart_arguments` once the swap is done, or
has failed, so the user is never left with Claudio gone.

THE SWAP IS TWO RENAMES in the app's own folder: the new copy is written
beside the old one first, so a copy that fails part way leaves the old app
untouched, and the old one is moved back if the second rename fails. The
helper is /bin/sh, which every Mac has; Claudio's own Python is inside the
bundle being replaced.
"""

import os
import subprocess
import sys

from child_processes import DETACHED


# How long the helper waits for every Claudio to quit, in tenths of a second.
_QUIT_WITHIN = 600

# $1 the disk image, $2 the app, $3 the log, then the arguments to reopen
# the app with.
_HELPER = r"""
dmg=$1; app=$2; log=$3; shift 3
exec >>"$log" 2>&1
say() { echo "$(date '+%d %b %Y %H:%M:%S') update: $*"; }
reopen() { open "$app" --args "$@"; }
say "waiting for every Claudio to quit"
n=0
while pgrep -f "$app/Contents/MacOS/" >/dev/null; do
    n=$((n + 1))
    if [ "$n" -gt QUIT_WITHIN ]; then
        say "a Claudio did not quit, so nothing was installed"
        reopen "$@"; exit 1
    fi
    sleep 0.1
done
mnt=$(mktemp -d /tmp/claudio-update.XXXX) || { say "no folder"; reopen "$@"; exit 1; }
if ! hdiutil attach -quiet -nobrowse -readonly -noautoopen -mountpoint "$mnt" "$dmg"; then
    say "the disk image would not open"; rmdir "$mnt"; reopen "$@"; exit 1
fi
new="$app.new"; old="$app.old"
rm -rf "$new" "$old"
if ditto "$mnt/Claudio.app" "$new"; then
    hdiutil detach "$mnt" -quiet; rmdir "$mnt"
    if mv "$app" "$old" && mv "$new" "$app"; then
        rm -rf "$old"; say "installed"
    else
        say "the new copy could not be put in place"
        [ -d "$old" ] && [ ! -d "$app" ] && mv "$old" "$app"
        rm -rf "$new"
    fi
else
    say "the new copy could not be made"
    hdiutil detach "$mnt" -quiet; rmdir "$mnt"; rm -rf "$new"
fi
xattr -dr com.apple.quarantine "$app" 2>/dev/null
reopen "$@"
""".replace("QUIT_WITHIN", str(_QUIT_WITHIN))


def file_name(version):
    return f"Claudio-{version}.dmg"


def app_path():
    """The .app this process runs from, or None outside one: a run from the
    source has nothing to replace."""
    if not getattr(sys, "frozen", False):
        return None
    contents = os.path.dirname(os.path.dirname(os.path.realpath(
        sys.executable)))
    app = os.path.dirname(contents)
    return app if app.endswith(".app") else None


def start(installer, restart_arguments, log_path):
    app = app_path()
    if app is None:
        raise OSError("only an installed Claudio can update itself")
    if not os.access(os.path.dirname(app), os.W_OK):
        raise OSError(f"{os.path.dirname(app)} cannot be written to")
    subprocess.Popen(
        ["/bin/sh", "-c", _HELPER, "claudio-update", installer, app,
         log_path, *restart_arguments],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, close_fds=True, **DETACHED)
    import wx

    wx.CallAfter(_quit_every_claudio)


def _quit_every_claudio():
    """Every other Claudio process, the background one included, asked to
    quit as the user's Command+Q would, then this one's windows closed."""
    from AppKit import NSBundle, NSRunningApplication

    own = os.getpid()
    bundle_id = NSBundle.mainBundle().bundleIdentifier()
    for app in NSRunningApplication.runningApplicationsWithBundleIdentifier_(
            bundle_id):
        if app.processIdentifier() != own:
            app.terminate()
    _close_own_windows()


def _close_own_windows():
    """AN APP WITH A MODAL DIALOG UP DOES NOT QUIT when asked, and the
    update's own dialog is up. So this process ends its dialogs, then closes
    its windows as the user would, and ends with the last of them."""
    import wx

    for window in wx.GetTopLevelWindows():
        if isinstance(window, wx.Dialog) and window.IsModal():
            window.EndModal(wx.ID_CANCEL)

    def close_all():
        for window in wx.GetTopLevelWindows():
            if window:
                window.Close(force=True)

    wx.CallAfter(close_all)
