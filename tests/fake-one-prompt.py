#!/usr/bin/env python3
"""A run of claude for one prompt whose turn ended on an error, as Claude Code 2.1.358 ends it: it starts the hook of its
StopFailure, HOOK, with the input it reads itself, and ends a second later at most, once it killed what still runs of the
hook, its process group and the processes below it. Usage: fake-one-prompt.py ARGUMENTS_OF_CLAUDE..."""
import os
import pathlib
import signal
import subprocess
import sys


def below(pid):
    """PID, and the processes it started, and those they did."""
    found = [pid]
    for stat in pathlib.Path("/proc").glob("[0-9]*/stat"):
        try:
            if int(stat.read_text().rsplit(")", 1)[1].split()[1]) == pid:
                found += below(int(stat.parent.name))
        except (OSError, ValueError, IndexError):
            continue
    return found


hook = subprocess.Popen(["/bin/sh", "-c", os.environ["HOOK"]], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE, start_new_session=True,
                        env={**os.environ, "CLAUDE_PID": str(os.getpid()), "CLAUDE_CODE_SESSION_ATTENDED": "0"})
hook.stdin.write(sys.stdin.buffer.read())
hook.stdin.close()
try:
    hook.wait(1)
except subprocess.TimeoutExpired:
    for pid in below(hook.pid):
        os.kill(pid, signal.SIGKILL)
sys.exit(1)
