"""Windows: the StopFailure hook of claude-switch, which claude-switch auto on writes in ~/.claude/settings.json. It
runs claude-switch hook, next to this file, and ends as it ends: 2 with a sentence on stderr for Claude, which wakes the
session, 0 otherwise.

In a session a person attends that's all. A run of claude -p, or one a program gives its messages, can end with its
turn: Claude Code then ends this hook, and every process below it, 0.13 to 0.22 seconds after it started it (2.1.332
and 2.1.358, on the PC on 2026-12-29), and the machine stayed on the account at its limit, one run after the other. So
there, before anything else, the work goes to a process that has no parent left to be found by, 0.05 seconds in, and
this only waits for its words, for a session that goes on all the same. That's why this file is as small as it is:
claude-switch.py alone takes as long to load. cmd.exe is the parent in between, since it starts and ends the fastest,
with no console: the hidden one it would get took 2 seconds to come up on a busy PC.
"""
import os
import sys

MAIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "claude-switch.py")


def work_apart():
    """claude-switch hook in a process whose parent is gone at once, with the input of this hook. The exit status of the
    hook, None when it couldn't start."""
    import subprocess
    shell = os.path.join(os.environ.get("SystemRoot") or r"C:\Windows", "System32", "cmd.exe")
    command = f'"{shell}" /d /s /c "start "" /b "{sys.executable}" -I "{MAIN}" hook"'
    try:
        worker = subprocess.Popen(command, stdin=sys.stdin, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  env={**os.environ, "CLAUDE_SWITCH_ALONE": "yes"},
                                  creationflags=subprocess.DETACHED_PROCESS)
    except OSError:
        return None
    words = worker.stdout.read().strip()
    if not words:
        return 0
    with open(2, "wb", buffering=0, closefd=False) as claude_reads:
        claude_reads.write(words + b"\n")
    return 2


if __name__ == "__main__":
    if os.environ.get("CLAUDE_CODE_SESSION_ATTENDED") == "0" \
            and os.environ.get("CLAUDE_CODE_ENTRYPOINT") != "claude-desktop":
        status = work_apart()
        if status is not None:
            sys.exit(status)
    import runpy
    sys.argv = [MAIN, "hook"]
    runpy.run_path(MAIN, run_name="__main__")
