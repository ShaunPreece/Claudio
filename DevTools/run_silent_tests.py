"""Run the silent test suite on a Windows desktop of its own.

Some tests build real wx dialogs, hidden, and a hidden window can still be
activated; anything a test activates takes the keyboard from whatever the user
is typing in. A desktop created here is never shown, and a window can only take
focus on the desktop it lives on, so nothing the suite does can reach the
user's.

    .venv\\Scripts\\python.exe DevTools\\run_silent_tests.py [pytest arguments]

`--watch-focus` also names every test during which a window came to the front
on the hidden desktop (see `focus_watch.py`), which is how a test that takes
focus is found.

`run_hidden` is the same desktop for any other command, such as a DevTools
script that has to put a window on screen to photograph it.
"""

import os
import subprocess
import sys
import tempfile
import time

import win32con
import win32event
import win32job
import win32process
import win32service


DESKTOP = "ClaudioSilentTests"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PYTHON = os.path.join(ROOT, ".venv", "Scripts", "python.exe")


def _kill_on_close_job():
    """A job object whose processes all die when its last handle closes, so a
    run stopped part way leaves nothing behind on a desktop nobody can see."""
    job = win32job.CreateJobObject(None, "")
    info = win32job.QueryInformationJobObject(
        job, win32job.JobObjectExtendedLimitInformation)
    info["BasicLimitInformation"]["LimitFlags"] |= (
        win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE)
    win32job.SetInformationJobObject(
        job, win32job.JobObjectExtendedLimitInformation, info)
    return job


def _end_job(job, within=5.0):
    """Kill every process left in the job and wait for them to go. Killing is
    asynchronous, and every process cmd started inherits its handle on the
    log, which cannot be deleted until the last of them has gone."""
    win32job.TerminateJobObject(job, 1)
    deadline = time.monotonic() + within
    while (win32job.QueryInformationJobObject(
               job, win32job.JobObjectBasicAccountingInformation)
           ["ActiveProcesses"] and time.monotonic() < deadline):
        time.sleep(0.05)
    job.Close()


def run_hidden(argv, env=None):
    """Run argv on the hidden desktop and wait. Returns (exit code, output).

    Output is collected in a file: a console program on another desktop cannot
    write to this one's pipes. However the wait ends, Ctrl+C included, the
    whole process tree is killed and the file deleted."""
    fd, log = tempfile.mkstemp(prefix="claudio-hidden-", suffix=".txt")
    os.close(fd)
    # cmd does the redirection, so the program's own output and any child's
    # both land in the file.
    command = "cmd /c \"" + subprocess.list2cmdline(argv) + f" > \"{log}\" 2>&1\""
    job = _kill_on_close_job()
    desktop = win32service.CreateDesktop(DESKTOP, 0, win32con.GENERIC_ALL, None)
    process = None
    try:
        startup = win32process.STARTUPINFO()
        startup.lpDesktop = DESKTOP
        # Suspended until it is in the job, so no child can start outside it.
        process, thread, _pid, _tid = win32process.CreateProcess(
            None, command, None, None, False,
            win32process.CREATE_NO_WINDOW | win32process.CREATE_SUSPENDED,
            env if env is not None else dict(os.environ), ROOT, startup)
        try:
            win32job.AssignProcessToJobObject(job, process)
        except BaseException:
            win32process.TerminateProcess(process, 1)
            raise
        finally:
            win32process.ResumeThread(thread)
            thread.Close()
        # Timed, because Python cannot deliver Ctrl+C during an infinite wait.
        while (win32event.WaitForSingleObject(process, 200)
               == win32event.WAIT_TIMEOUT):
            pass
        code = win32process.GetExitCodeProcess(process)
        with open(log, encoding="utf-8", errors="replace") as f:
            output = f.read()
        return code, output
    finally:
        _end_job(job)
        if process is not None:
            process.Close()
        desktop.CloseDesktop()
        _remove(log)


def _remove(path, within=2.0):
    """Delete a file a killed process had open. It stays locked for a moment
    even after the job has emptied, so the delete is retried."""
    deadline = time.monotonic() + within
    while True:
        try:
            os.remove(path)
            return
        except OSError as exc:
            if time.monotonic() >= deadline:
                print(f"Could not delete {path}: {exc}", file=sys.stderr)
                return
            time.sleep(0.05)


def main(args):
    # `tests` is always passed, so naming one file still runs the whole suite
    # as well. To run one file alone, call `run_hidden` with pytest arguments.
    pytest_args = ["-m", "pytest", "tests"]
    env = dict(os.environ)
    if "--watch-focus" in args:
        args = [a for a in args if a != "--watch-focus"]
        pytest_args += ["-p", "focus_watch"]
        env["PYTHONPATH"] = os.path.join(ROOT, "DevTools") + os.pathsep + \
            env.get("PYTHONPATH", "")
    code, output = run_hidden([PYTHON, *pytest_args, *args], env)
    sys.stdout.write(output)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
