"""Watches a first run of the installed Claudio, for reading afterwards with
setup.log: which app was in front and when, each macOS prompt included, and
which Claudio processes ran.

It waits for every Claudio to quit, Claudio Dev and the installed app, and
installs a new build from --install when given. It then puts the user's
settings aside, kept as settings.json.before-first-run (an older backup is
left as it is), and starts a fresh file with the focus and stream logs on, so
setup runs as for a new user and the first window logs what it does. Last, it
opens Claudio; nothing should be opened by hand meanwhile. It never puts the
settings back: that is done by hand once the run has been read (the backup is
the whole file).

Detached from the shell that starts it, so it outlives Claudio Dev, and ends
itself after --minutes.

Run: .venv/bin/python DevTools/first_run_watch.py [--minutes 30]
         [--install ProjectBuilds/output/Claudio-<version>.dmg]
Writes: ~/Library/Logs/Claudio/first-run-watch.log
"""

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import time


SETTINGS = os.path.expanduser(
    "~/Library/Application Support/Claudio/settings.json")
BACKUP = SETTINGS + ".before-first-run"
LOG = os.path.expanduser("~/Library/Logs/Claudio/first-run-watch.log")
VOICEOVER_LOG = os.path.expanduser(
    "~/Library/Logs/Claudio/first-run-voiceover.log")
DEV = "Claudio Dev.app/Contents/MacOS"
INSTALLED = "/Applications/Claudio.app/Contents/MacOS/Claudio"
# How long Claudio Dev is waited for before the watch gives up.
DEV_QUIT_WITHIN_S = 15 * 60
POLL_S = 0.3


def write(line):
    now = time.time()
    stamp = time.strftime("%H:%M:%S", time.localtime(now))
    with open(LOG, "a", encoding="utf-8") as handle:
        handle.write(f"{stamp}.{int(now % 1 * 1000):03d} {line}\n")


def processes():
    out = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True,
                         text=True).stdout
    return out.splitlines()


def claudio_running():
    return any(DEV in line or INSTALLED in line for line in processes())


def install(dmg):
    """The build in `dmg` in place of /Applications/Claudio.app."""
    mount = subprocess.run(["mktemp", "-d", "/tmp/claudio-dmg.XXXX"],
                           capture_output=True, text=True).stdout.strip()
    subprocess.run(["hdiutil", "attach", "-nobrowse", "-readonly",
                    "-mountpoint", mount, dmg], check=True,
                   capture_output=True)
    try:
        shutil.rmtree("/Applications/Claudio.app", ignore_errors=True)
        subprocess.run(["ditto", os.path.join(mount, "Claudio.app"),
                        "/Applications/Claudio.app"], check=True)
    finally:
        subprocess.run(["hdiutil", "detach", mount], capture_output=True)
        os.rmdir(mount)
    write(f"installed {os.path.basename(dmg)}")


def installed():
    """Each installed Claudio process, as "pid role"."""
    found = []
    for line in processes():
        pid, _, command = line.strip().partition(" ")
        if command.startswith(INSTALLED):
            role = command[len(INSTALLED):].strip() or "window"
            if "resource_tracker" in role:
                continue
            found.append(f"{pid} {role}")
    return tuple(found)


def front():
    asn = subprocess.run(["lsappinfo", "front"], capture_output=True,
                         text=True).stdout.strip()
    if not asn:
        return "nothing"
    info = subprocess.run(["lsappinfo", "info", "-only", "name", "-only",
                           "pid", asn], capture_output=True,
                          text=True).stdout
    return " ".join(info.split())


def set_settings_aside():
    if os.path.exists(BACKUP):
        write(f"a backup is already there, left as it is: {BACKUP}")
    elif os.path.exists(SETTINGS):
        shutil.copy2(SETTINGS, BACKUP)
        write(f"settings kept as {BACKUP}")
    with open(SETTINGS, "w", encoding="utf-8") as handle:
        json.dump({"focus_log": True, "stream_log": True}, handle)
    write("fresh settings written: focus and stream logs on")


def watch(minutes, dmg):
    write(f"waiting for every Claudio to quit, for at most "
          f"{DEV_QUIT_WITHIN_S // 60} minutes")
    waited = time.monotonic()
    while claudio_running():
        if time.monotonic() - waited > DEV_QUIT_WITHIN_S:
            write("Claudio did not quit; nothing was changed")
            return
        time.sleep(1)
    write("every Claudio has quit")
    if dmg:
        install(dmg)
        # Every permission given to an earlier build forgotten: an ad hoc
        # signed build is a new app to macOS, yet System Settings still shows
        # the old entry switched on, so the run would not start as a new
        # user's does.
        subprocess.run(["tccutil", "reset", "All", "com.claudio.app"],
                       capture_output=True)
        write("every permission for com.claudio.app reset")
    set_settings_aside()
    # What VoiceOver says, from the start: setup's focus log cannot see
    # anything until Accessibility is allowed partway through. Owned here,
    # and stopped however the watch ends.
    listener = subprocess.Popen(
        [sys.executable, os.path.join(os.path.dirname(__file__),
                                      "voiceover_listen.py"), VOICEOVER_LOG],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    write(f"recording VoiceOver to {VOICEOVER_LOG}")
    # Opened here, once everything is ready: a Claudio opened by hand while
    # the build is copied starts on the old settings, as a set-up app, and
    # its features then meet the permissions reset under it.
    subprocess.run(["open", "/Applications/Claudio.app"], capture_output=True)
    write("opened the installed Claudio")
    try:
        _follow(minutes)
    finally:
        listener.terminate()
        try:
            listener.wait(5)
        except subprocess.TimeoutExpired:
            listener.kill()
        write("VoiceOver recording stopped")


def _follow(minutes):
    ends = time.monotonic() + minutes * 60
    last_front = last_procs = None
    while time.monotonic() < ends:
        now_front, now_procs = front(), installed()
        if now_front != last_front:
            write(f"in front: {now_front}")
            last_front = now_front
        if now_procs != last_procs:
            write(f"Claudio processes: {', '.join(now_procs) or 'none'}")
            last_procs = now_procs
        time.sleep(POLL_S)
    write("watch ended")


def detach():
    """Fork twice into a session of its own, so quitting the app that ran
    the shell does not end the watch."""
    if os.fork():
        os._exit(0)
    os.setsid()
    if os.fork():
        os._exit(0)
    devnull = os.open(os.devnull, os.O_RDWR)
    for fd in (0, 1, 2):
        os.dup2(devnull, fd)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--minutes", type=float, default=30)
    parser.add_argument("--install")
    args = parser.parse_args()
    dmg = os.path.abspath(args.install) if args.install else None
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    print(f"Watching; see {LOG}")
    sys.stdout.flush()
    detach()
    # A kill ends the watch as its timeout does, so the VoiceOver recording
    # it started is stopped too.
    signal.signal(signal.SIGTERM, lambda *_args: sys.exit(0))
    try:
        watch(args.minutes, dmg)
    except Exception as exc:
        write(f"the watch failed: {exc!r}")


if __name__ == "__main__":
    main()
