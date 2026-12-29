"""Runs the real installer script over a stand-in Claudio, to check that an
update opens Claudio again, whatever Restart Manager does. Takes about half a
minute, shows no window and says its results.

    .venv\\Scripts\\python.exe DevTools\\setup_reopen_check.py

installer.iss is compiled as it is, but for its app id and its names in the
registry, so the installed Claudio and its sign-in entry are never touched. The
stand-in is a small program called Claudio.exe that writes down the arguments
it was opened with. A second Setup has Restart Manager's answer replaced by the
refusal an Arm PC can give (DevTools/restart_manager_probe.py).

Everything is in a temporary folder and is uninstalled and deleted afterwards.
Needs Inno Setup 6 and the C# compiler that comes with Windows.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

import win32api
import win32job


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSC = os.path.join(os.environ["WINDIR"], "Microsoft.NET", "Framework64",
                   "v4.0.30319", "csc.exe")
ISCC = [os.path.join(os.environ.get(base, ""), *rest, "Inno Setup 6", "ISCC.exe")
        for base, rest in (("LOCALAPPDATA", ["Programs"]),
                           ("ProgramFiles(x86)", []), ("ProgramFiles", []))]
NO_WINDOW = subprocess.CREATE_NO_WINDOW

STAND_IN = r"""
using System; using System.IO; using System.Threading;
static class StandIn {
    static void Main(string[] args) {
        if (args.Length == 1 && args[0] == "--wait") {
            Thread.Sleep(60000); return;
        }
        File.AppendAllText(Environment.GetEnvironmentVariable("REOPEN_RECORD"),
                           string.Join("\n", args) + "\n\0");
    }
}
"""

UPDATE = ["/VERYSILENT", "/RESTARTAPPLICATIONS", "/NORESTART"]
PROJECT = ["--folder", "C:\\My projects\\Caf\u00e9 one\\", "--resume",
           "0b1c-22"]


def end_with_the_job(job, wanted):
    """Whether everything in `job` is ended when its last handle closes, as
    it is however this process ends."""
    limits = win32job.QueryInformationJobObject(
        job, win32job.JobObjectExtendedLimitInformation)
    limits["BasicLimitInformation"]["LimitFlags"] = (
        win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE if wanted else 0)
    win32job.SetInformationJobObject(
        job, win32job.JobObjectExtendedLimitInformation, limits)


def replaced(text, old, new, times):
    if text.count(old) != times:
        raise SystemExit(f"installer.iss has {text.count(old)} of {old!r}, not "
                         f"{times}: this check needs updating")
    return text.replace(old, new)


def make_setup(folder, name, app_id, refused):
    """Compile installer.iss into `folder`, for an app of its own."""
    with open(os.path.join(ROOT, "ProjectBuilds", "installer.iss"),
              encoding="utf-8-sig") as f:
        script = f.read()
    script = replaced(script, "9E5B3C2A-7D14-4F8B-9A31-2C6E5D4F1B7A", app_id, 1)
    script = replaced(script, '#define AppName "Claudio"',
                      f'#define AppName "{name}"', 1)
    script = replaced(script, 'ValueName: "Claudio"', f'ValueName: "{name}"', 1)
    script = replaced(script, "CurrentVersion\\Run', 'Claudio')",
                      f"CurrentVersion\\Run', '{name}')", 1)
    if refused:
        script = replaced(script, "RmShutdown(ClaudioSession, 0, 0)", "350", 1)
        script = replaced(script, "RmShutdown(ClaudioSession, RmForceShutdown, 0)",
                          "350", 1)
    path = os.path.join(folder, "ProjectBuilds", name + ".iss")
    with open(path, "w", encoding="utf-8-sig") as f:
        f.write(script)
    compiler = next((p for p in ISCC if os.path.exists(p)), None)
    if compiler is None:
        raise SystemExit("Inno Setup 6 is not installed")
    return subprocess.Popen(
        [compiler, "/Q", "/F" + name, path], creationflags=NO_WINDOW,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def check():
    """Run every case, and return how many failed."""
    folder = tempfile.mkdtemp(prefix="claudio-reopen-")
    installed = []
    failures = []

    def record(name):
        return os.path.join(folder, name + "-record.txt")

    def environment(name):
        return dict(os.environ, REOPEN_RECORD=record(name))

    def run_setup(name, arguments):
        app = os.path.join(folder, name)
        log = os.path.join(folder, name + ".log")
        subprocess.run([os.path.join(folder, "ProjectBuilds", "output",
                                     name + ".exe"),
                        f"/DIR={app}", "/NOICONS", f"/LOG={log}", *arguments],
                       env=environment(name), check=True, timeout=60,
                       creationflags=NO_WINDOW)
        return app

    def case(said, name, arguments, expected):
        """Update a running stand-in, and see what it was opened with."""
        if os.path.exists(record(name)):
            os.remove(record(name))
        app = os.path.join(folder, name)
        running = subprocess.Popen([os.path.join(app, "Claudio.exe"), "--wait"],
                                   env=environment(name),
                                   creationflags=NO_WINDOW)
        run_setup(name, arguments)
        closed = running.poll() is not None
        time.sleep(1.5)
        opened = []
        if os.path.exists(record(name)):
            with open(record(name), encoding="utf-8") as f:
                opened = [text.rstrip("\n").split("\n")
                          for text in f.read().split("\0")[:-1]]
        good = closed and opened == expected
        print(f"{'Passed' if good else 'FAILED'}: {said}")
        if not good:
            failures.append(said)
            print(f"  closed: {closed}, opened with {opened}, not {expected}")
            with open(os.path.join(folder, name + ".log"),
                      encoding="utf-8-sig") as f:
                print("".join(f.readlines()[-25:]))

    try:
        bundle = os.path.join(folder, "ProjectBuilds", "dist", "Claudio")
        os.makedirs(os.path.join(bundle, "_internal"))
        # Made here because both compilers would try to at once.
        os.mkdir(os.path.join(folder, "ProjectBuilds", "output"))
        for name in ("LICENSE", "THIRD-PARTY-NOTICES.md"):
            shutil.copy(os.path.join(ROOT, name), folder)
        for path in (os.path.join(bundle, "_internal", "kept.txt"),
                     os.path.join(folder, "ProjectBuilds", "release-notes.txt")):
            with open(path, "w", encoding="utf-8") as f:
                f.write("A stand-in.\n")
        source = os.path.join(folder, "stand_in.cs")
        with open(source, "w", encoding="utf-8") as f:
            f.write(STAND_IN)
        subprocess.run([CSC, "/nologo", "/target:winexe",
                        "/out:" + os.path.join(bundle, "Claudio.exe"), source],
                       check=True, creationflags=NO_WINDOW)

        setups = {
            "ClaudioReopenCheck": make_setup(
                folder, "ClaudioReopenCheck",
                "5D0E7F61-3B52-4C7E-8E0B-6A1F2C9D4E01", refused=False),
            "ClaudioRefusedCheck": make_setup(
                folder, "ClaudioRefusedCheck",
                "5D0E7F61-3B52-4C7E-8E0B-6A1F2C9D4E02", refused=True)}
        for name, compiling in setups.items():
            said, _ = compiling.communicate(timeout=60)
            if compiling.returncode != 0:
                raise SystemExit(f"{name} did not compile:\n{said}")
        reopen = [f"/REOPENARG={argument}" for argument in PROJECT]
        cases = {
            "ClaudioReopenCheck": [
                ("the same project and conversation come back, once",
                 UPDATE + reopen, [PROJECT]),
                ("a silent install by hand opens nothing",
                 ["/VERYSILENT"], [])],
            "ClaudioRefusedCheck": [
                ("they come back when Restart Manager refuses",
                 UPDATE + reopen, [PROJECT]),
                ("the background Claudio comes back as itself",
                 UPDATE + ["/REOPENARG=--tray"], [["--tray"]]),
                ("an update started by 1.2.0 still opens Claudio when Restart "
                 "Manager refuses", UPDATE, [["--from-setup"]])]}

        def install_and_update(name):
            installed.append(os.path.join(folder, name))
            run_setup(name, ["/VERYSILENT"])
            for said, arguments, expected in cases[name]:
                case(said, name, arguments, expected)

        with ThreadPoolExecutor() as both:
            list(both.map(install_and_update, setups))
    finally:
        installed = [app for app in installed
                     if os.path.exists(os.path.join(app, "unins000.exe"))]
        for app in installed:
            subprocess.run([os.path.join(app, "unins000.exe"), "/VERYSILENT",
                            "/SUPPRESSMSGBOXES"], timeout=60,
                           creationflags=NO_WINDOW)
        # The uninstaller finishes from a copy of itself in the Temp folder.
        until = time.monotonic() + 15
        while (any(os.path.exists(os.path.join(app, "unins000.exe"))
                   for app in installed) and time.monotonic() < until):
            time.sleep(0.2)
        shutil.rmtree(folder, ignore_errors=True)
        if os.path.exists(folder):
            print(f"{folder} could not be deleted")
    return len(failures)


def main():
    job = win32job.CreateJobObject(None, "")
    end_with_the_job(job, True)
    win32job.AssignProcessToJobObject(job, win32api.GetCurrentProcess())
    try:
        failed = check()
    finally:
        # Everything started has ended, and this process is in the job as
        # well: it would be ended before its results, or its error, were
        # written.
        end_with_the_job(job, False)
    print(f"{failed} failed" if failed else "All passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
