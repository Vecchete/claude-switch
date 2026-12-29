#!/usr/bin/env -S python3 -I
"""claude-switch's waiter. The Windows port of share/wake.sh.

Claude Code runs it in the background at the start of each session and at the end of each turn, hooks of
~/.claude/settings.json with asyncRewake, which claude-switch auto on writes. It waits until claude-switch hands the
session /after-switch after a switch, then puts the words on stderr and exits 2: that wakes the session at once when it
waits at its prompt, and right after its turn when it's busy. One waits for each Claude Code process, the others exit at
once. It exits 0 in every other case, so it never wakes a session in a loop.

On Windows claude-switch reaches it through a named pipe, which one process alone can make under its name, so a second
run finds that one waits already. It waits on that pipe and on the end of its Claude Code, and looks at nothing
meanwhile. Elsewhere it waits on a FIFO, as share/wake.sh does, which the suites of tests/ check here too.

Its record in ~/.claude-accounts/.wake and what it waits on are those usage.py looks for, which it takes from there.
"""
import contextlib
import importlib.util
import json
import os
import pathlib
import re
import signal
import sys
import threading
import time

WINDOWS = os.name == "nt"
# How often it looks whether its Claude Code still runs, in seconds. Not on Windows, which says when a process ends.
CHECK = float(os.environ.get("CLAUDE_SWITCH_WAKE_CHECK") or 60)
# How long a program that reached the pipe has to say what it wants, in seconds.
PATIENCE = 5
# A program of Claude Desktop: the app, or the Claude Code its Code tab runs. As desktop.py has it.
DESKTOP_PROGRAM = re.compile(r"\\WindowsApps\\Claude_|\\AnthropicClaude\\|\\Claude-Data\\[^\\]+\\claude-code\\|"
                             r"\\Packages\\Claude_[^\\]+\\LocalCache\\|\\Roaming\\Claude\\claude-code\\", re.IGNORECASE)


def usage():
    """usage.py, next to this file: python -I puts no folder of a script on the path."""
    spec = importlib.util.spec_from_file_location("usage", pathlib.Path(__file__).resolve().with_name("usage.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def linux_parents():
    """This process and those above it, the nearest first, as (pid, name, program)."""
    pid = os.getpid()
    for _ in range(64):
        if pid <= 1:
            return
        try:
            folder = pathlib.Path(f"/proc/{pid}")
            name = (folder / "comm").read_text().rstrip("\n")
            program = (folder / "cmdline").read_bytes().split(b"\0")[0].decode(errors="replace")
            above = int((folder / "stat").read_text().rpartition(")")[2].split()[1])
        except (OSError, ValueError, IndexError):
            return
        yield pid, name, program
        pid = above


def windows_parents():
    """This process and those above it, the nearest first, as (pid, name, program). A process that started after the one
    it's named the parent of took the pid of one gone, so it ends there."""
    import ctypes
    from ctypes import wintypes

    class Entry(ctypes.Structure):
        _fields_ = (("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", wintypes.LONG), ("dwFlags", wintypes.DWORD),
                    ("szExeFile", wintypes.WCHAR * 260))

    kernel = ctypes.WinDLL("kernel32")
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    for walk in (kernel.Process32FirstW, kernel.Process32NextW):
        walk.argtypes = (wintypes.HANDLE, ctypes.POINTER(Entry))
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.QueryFullProcessImageNameW.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                  ctypes.POINTER(wintypes.DWORD))
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    # TH32CS_SNAPPROCESS.
    snapshot = kernel.CreateToolhelp32Snapshot(2, 0)
    if snapshot == wintypes.HANDLE(-1).value:
        return
    found = {}
    entry = Entry(dwSize=ctypes.sizeof(Entry))
    more = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
    while more:
        found[entry.th32ProcessID] = (entry.th32ParentProcessID, entry.szExeFile)
        more = kernel.Process32NextW(snapshot, ctypes.byref(entry))
    kernel.CloseHandle(snapshot)
    pid, started = os.getpid(), None
    for _ in range(64):
        if pid not in found:
            return
        mine = USAGE.started_at(pid)
        if started is not None and (mine is None or int(mine) > int(started)):
            return
        started = mine
        program = ""
        # PROCESS_QUERY_LIMITED_INFORMATION, which the processes of this user give without more rights.
        handle = kernel.OpenProcess(0x1000, False, pid)
        if handle:
            size = wintypes.DWORD(32768)
            path = ctypes.create_unicode_buffer(size.value)
            if kernel.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)):
                program = path.value
            kernel.CloseHandle(handle)
        above, name = found[pid]
        yield pid, name, program
        if started is None:
            return
        pid = above


def find_claude():
    """The pid of the Claude Code of this hook: the one CLAUDE_PID names, which Claude Code gives its hooks, or the
    nearest process named claude above this one. None in a session of Claude Desktop, which goes on with the login of
    Desktop: woken, it would meet the limit again."""
    if WINDOWS and os.environ.get("CLAUDE_CODE_ENTRYPOINT") == "claude-desktop":
        return None
    given = os.environ.get("CLAUDE_PID") or ""
    found = int(given) if given.isascii() and given.isdigit() else None
    for pid, name, program in windows_parents() if WINDOWS else linux_parents():
        if DESKTOP_PROGRAM.search(program) if WINDOWS \
                else "claude-desktop" in (name, os.path.basename(program)):
            return None
        if found is None and not given and name.lower() in ("claude", "claude.exe") and pid != os.getpid():
            found = pid
    return found


def lasting(claude):
    """True when the session of the process CLAUDE goes on taking messages: one a person attends in its terminal, or one
    a program shows a person as it's written, from messages it streams in, as Yep Anywhere does. A run of claude -p, or
    of the Agent SDK for one prompt, ends once it answered, and Claude Code waits for its background hooks before it
    ends: a waiter would hold it there."""
    attended = os.environ.get("CLAUDE_CODE_SESSION_ATTENDED")
    if attended == "1":
        return True
    arguments = USAGE.arguments_of(claude)
    if not arguments:
        return False
    streamed = partial = printing = False
    previous = ""
    for argument in arguments[1:]:
        streamed = streamed or argument == "--input-format=stream-json" \
            or (argument == "stream-json" and previous == "--input-format")
        partial = partial or argument == "--include-partial-messages"
        printing = printing or argument in ("-p", "--print")
        previous = argument
    if streamed and partial:
        return True
    # A Claude Code that doesn't say whether a person attends: its terminal session.
    return attended is None and os.environ.get("CLAUDE_CODE_ENTRYPOINT") == "cli" and not printing


def files_of(base):
    return [base.with_name(f"{base.name}{suffix}") for suffix in (".json", ".fifo", ".lock")]


def tidy():
    """Takes away what waiters of processes gone left behind, ended with their Claude Code."""
    for file in USAGE.WAKE.glob("*.json" if WINDOWS else "*.lock"):
        pid, _, start = file.stem.partition("-")
        if pid.isdigit() and USAGE.started_at(int(pid)) != start:
            for left in files_of(file.with_suffix("")):
                with contextlib.suppress(OSError):
                    left.unlink(missing_ok=True)


def leave(base):
    """The record and the FIFO go with the waiter: claude-switch knows it by them."""
    for file in files_of(base)[:2]:
        with contextlib.suppress(OSError):
            file.unlink(missing_ok=True)


def words_in(message):
    """The words of MESSAGE, what claude-switch wrote, None when it's nothing to wake a session for."""
    head, newline, words = message.rstrip(b"\0").decode("utf-8", "replace").partition("\n")
    words = words.rstrip("\n")
    return words if head == "tell" and newline and words else None


def wait_on_fifo(base, claude, start):
    """The words claude-switch hands over through the FIFO of BASE, None once CLAUDE, started at START, is gone or when
    another run waits for it already."""
    import select
    lock = open(os.open(f"{base}.lock", os.O_WRONLY | os.O_CREAT, 0o600), "w")
    if not USAGE.take(lock, wait=False):
        return None
    tidy()
    fifo = base.with_name(f"{base.name}.fifo")
    fifo.unlink(missing_ok=True)

    def stop(*_):
        leave(base)
        os._exit(0)

    for name in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(name, stop)
    os.mkfifo(fifo, 0o600)
    # Open both ways, so a writer never waits and the FIFO never ends: claude-switch knows the waiter by it.
    descriptor = os.open(fifo, os.O_RDWR)
    pending = b""
    while True:
        if not select.select([descriptor], [], [], CHECK)[0]:
            if USAGE.started_at(claude) != start:
                return None
            continue
        *messages, pending = (pending + os.read(descriptor, 65536)).split(b"\0")
        for message in messages:
            words = words_in(message)
            if words:
                return words


def end_with(claude, start, base):
    """Windows: ends this run once the process CLAUDE, started at START, does: nothing tells a hook otherwise."""
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32")
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    # SYNCHRONIZE, which a wait takes. The process may have ended before: its handle is of another one then.
    handle = kernel.OpenProcess(0x00100000, False, claude)
    if handle and USAGE.started_at(claude) == start:
        # INFINITE.
        kernel.WaitForSingleObject(handle, 0xFFFFFFFF)
    leave(base)
    os._exit(0)


def wait_on_pipe(base, claude, start):
    """Windows: the words claude-switch hands over through the named pipe of CLAUDE, started at START, None when another
    run waits on it already."""
    from multiprocessing import connection
    try:
        listener = connection.Listener(USAGE.wake_pipe(claude, start), family="AF_PIPE")
    except OSError:
        return None
    tidy()
    threading.Thread(target=end_with, args=(claude, start, base), daemon=True).start()
    while True:
        try:
            with listener.accept() as pipe:
                words = words_in(pipe.recv_bytes(65536)) if pipe.poll(PATIENCE) else None
                if words:
                    pipe.send_bytes(b"taken")
                    return words
        except (OSError, EOFError):
            # A program that came and went. Not in a tight loop, whatever it is.
            time.sleep(0.2)


def main():
    if not USAGE.STORE.is_dir():
        return 0
    try:
        hook = json.loads(sys.stdin.buffer.read(1048576).decode("utf-8-sig", "replace")) if sys.stdin else None
    except (OSError, ValueError):
        hook = None
    hook = hook if isinstance(hook, dict) else {}
    claude = find_claude()
    if claude is None or not lasting(claude):
        return 0
    start = USAGE.started_at(claude)
    if not start:
        return 0
    base = USAGE.WAKE / f"{claude}-{start}"
    # Each run writes the record, since the session id of a process changes with /clear.
    USAGE.write_private(base.with_name(f"{base.name}.json"), {
        "pid": claude, "start": start, "sessionId": hook.get("session_id"), "transcript": hook.get("transcript_path"),
        "cwd": hook.get("cwd"), "entrypoint": os.environ.get("CLAUDE_CODE_ENTRYPOINT") or None})
    words = wait_on_pipe(base, claude, start) if WINDOWS else wait_on_fifo(base, claude, start)
    if words is None:
        # Gone, with its files, or one waits already, whose record this one is now.
        if USAGE.started_at(claude) != start:
            leave(base)
        return 0
    leave(base)
    with open(2, "wb", buffering=0, closefd=False) as claude_reads:
        claude_reads.write(words.encode("utf-8") + b"\n")
    return 2


if __name__ == "__main__":
    os.umask(0o077)
    USAGE = usage()
    status = 0
    with contextlib.suppress(OSError):
        status = main()
    # The thread that waits for the end of Claude Code never ends by itself.
    os._exit(status)
