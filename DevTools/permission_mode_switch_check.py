"""Why Claudio launches every session with --allow-dangerously-skip-permissions.

A session cannot be switched into Bypass permissions after it has started
unless the process was launched allowing it. The CLI answers the
set_permission_mode control request with error_code bypass_not_launched, and
nothing else says so: the engine's own mode moves, the menu moves, and only the
next turn's init message reveals the session is still in its old mode.

Runs the CLI twice, with and without the flag, and prints the control response
to each. No prompt is sent, so it costs nothing and needs no model.

    python DevTools\\permission_mode_switch_check.py

Measured against Claude Code 2.1.289 on 22nd October 2026:

    without --allow-dangerously-skip-permissions
      error, bypass_not_launched: Cannot set permission mode to
      bypassPermissions because the session was not launched with
      --dangerously-skip-permissions
    with --allow-dangerously-skip-permissions
      success: {"mode": "bypassPermissions"}
"""

import json
import os
import subprocess
import sys
import threading
import time


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Project"))

# updater, not engine: the same resolver engine.system_cli_path() uses, with
# none of the SDK imports, so this check runs without the app's virtualenv.
import updater


def probe(allow):
    cli = updater.resolve_cli_exe() or "claude"
    cmd = [cli, "--print", "--verbose",
           "--input-format", "stream-json", "--output-format", "stream-json",
           # The mode to start in is deliberately NOT bypassPermissions: the
           # question is whether a running session can be moved into it.
           "--permission-mode", "auto"]
    if allow:
        cmd.append("--allow-dangerously-skip-permissions")
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True,
                            encoding="utf-8", cwd=os.path.expanduser("~"))
    answer = []

    def read():
        for line in proc.stdout:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if msg.get("type") == "control_response":
                answer.append(msg.get("response", {}))

    threading.Thread(target=read, daemon=True).start()
    # The CLI ignores control requests until it has initialised.
    time.sleep(4)
    proc.stdin.write(json.dumps({
        "type": "control_request", "request_id": "req_1",
        "request": {"subtype": "set_permission_mode",
                    "mode": "bypassPermissions"}}) + "\n")
    proc.stdin.flush()
    for _ in range(40):
        if answer:
            break
        time.sleep(0.25)
    proc.kill()

    flag = "with" if allow else "without"
    print(f"{flag} --allow-dangerously-skip-permissions")
    if not answer:
        print("  no control response")
        return
    got = answer[0]
    if got.get("subtype") == "error":
        print(f"  error, {got.get('error_code')}: {got.get('error')}")
    else:
        print(f"  success: {json.dumps(got.get('response'))}")


if __name__ == "__main__":
    probe(allow=False)
    probe(allow=True)
