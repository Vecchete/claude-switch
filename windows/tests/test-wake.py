#!/usr/bin/env python3
"""The waiter of the Windows port, wake.py, which Claude Code runs in the background at the start of a session and at
the end of each turn: the checks of tests/test-wake.sh, on a scratch profile, with stand-in Claude Code processes. One
waits for each process, on a named pipe of its own; the words of /after-switch go on stderr with exit 2 once
claude-switch hands them over, nothing else wakes it, and it ends with its Claude Code. It runs through pyw.exe where
that's there, as claude-switch auto on writes it, so what it says and its exit status come through that one here too.
Elsewhere tests/test-wake.sh holds wake.py itself. Usage: test-wake.py [WAKE [USAGE_PY]]. Windows only."""
import importlib.util
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

if os.name != "nt":
    print("skipped: the named pipe of Windows only, tests/test-wake.sh holds wake.py elsewhere")
    sys.exit(0)

HERE = pathlib.Path(__file__).resolve().parent
WAKE = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else HERE.parent / "wake.py").resolve()
USAGE_PY = pathlib.Path(sys.argv[2] if len(sys.argv) > 2 else HERE.parent / "usage.py").resolve()
WORDS = "Carry on, the account changed."
LIMIT = {"type": "assistant", "timestamp": "2026-12-12T00:00:01Z", "isApiErrorMessage": True,
         "message": {"content": [{"type": "text", "text": "You have hit your limit"}]}}
failures = []
passes = 0


def check(name, condition):
    global passes
    try:
        condition = bool(condition() if callable(condition) else condition)
    except Exception as error:
        print(f"  ({type(error).__name__}: {error})")
        condition = False
    if condition:
        passes += 1
    else:
        failures.append(name)
        print("FAIL", name)
        if os.environ.get("CLAUDE_SWITCH_FAIL_FAST"):
            sys.exit(1)


def soon(condition, seconds=20):
    """True once CONDITION holds, within SECONDS."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.05)
    return False


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data) if not isinstance(data, str) else data, encoding="utf-8")


root = pathlib.Path(tempfile.mkdtemp(prefix="claude-switch-wake."))
home = root / "home"
store = home / ".claude-accounts"
folder = store / ".wake"
running = []
try:
    for path in (home / ".claude" / "sessions", store, root / "bare"):
        path.mkdir(parents=True)
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith(("CLAUDE", "ANTHROPIC"))}
    env.update(HOME=str(home), USERPROFILE=str(home), APPDATA=str(root / "roaming"), LOCALAPPDATA=str(root / "local"))
    os.environ.update(HOME=str(home), USERPROFILE=str(home))
    spec = importlib.util.spec_from_file_location("usage", USAGE_PY)
    usage = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(usage)
    write(home / ".claude" / "skills" / "after-switch" / "SKILL.md",
          f"---\ndescription: test\ndisable-model-invocation: true\n---\n\n{WORDS}\n")

    class Claude:
        """A stand-in Claude Code: a process that runs until it's ended, with ARGUMENTS on its command line."""

        def __init__(self, *arguments):
            self.process = subprocess.Popen(
                [sys.executable, "-I", "-c", "import time; time.sleep(600)", *arguments], stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
            running.append(self.process)
            self.pid = self.process.pid
            self.start = usage.started_at(self.pid)
            self.record = folder / f"{self.pid}-{self.start}.json"

        def waits(self):
            """True while a waiter waits for this one."""
            return usage.pipe_waits(usage.wake_pipe(self.pid, self.start))

        def hand(self, data):
            """What claude-switch does to hand /after-switch over, with DATA: what the waiter answers, None when nobody
            does."""
            from multiprocessing import connection
            try:
                with connection.Client(usage.wake_pipe(self.pid, self.start), family="AF_PIPE") as pipe:
                    pipe.send_bytes(data)
                    return pipe.recv_bytes(100) if pipe.poll(3) else b""
            except (OSError, EOFError):
                return None

        def end(self):
            self.process.kill()
            self.process.wait()

    launcher = shutil.which("pyw.exe")
    THROUGH = [launcher, "-3", "-I", str(WAKE)] if launcher else [sys.executable, "-I", str(WAKE)]

    class Waiter:
        """The waiter, run as Claude Code runs the hook of the session ID. CLAUDE is the stand-in it's the hook of, a
        pid, or None for no CLAUDE_PID, BEFORE what runs it, in place of the launcher."""
        count = 0

        def __init__(self, claude, ident, event="SessionStart", entrypoint="cli", attended="1", command=THROUGH,
                     **extra):
            Waiter.count += 1
            self.said = root / f"said.{Waiter.count}"
            session = dict(env, CLAUDE_CODE_ENTRYPOINT=entrypoint, **extra)
            if attended is not None:
                session["CLAUDE_CODE_SESSION_ATTENDED"] = attended
            if claude is not None:
                session["CLAUDE_PID"] = str(claude.pid if isinstance(claude, Claude) else claude)
            with open(self.said, "wb") as said:
                self.process = subprocess.Popen(command, env=session, cwd=root, stdin=subprocess.PIPE,
                                                stdout=subprocess.DEVNULL, stderr=said,
                                                creationflags=subprocess.CREATE_NO_WINDOW)
            running.append(self.process)
            self.process.stdin.write(json.dumps({
                "session_id": ident, "transcript_path": f"/work/{ident}.jsonl", "cwd": "/work/project",
                "hook_event_name": event, "source": "startup"}).encode())
            self.process.stdin.close()

        def ended(self):
            return self.process.poll() is not None

        def status(self):
            """Its exit status, once it ended."""
            return self.process.wait(20)

        def words(self):
            return self.said.read_text(encoding="utf-8")

    def cpu(pid):
        """The CPU time the process PID used, in seconds."""
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32")
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel.OpenProcess(0x1000, False, pid)
        times = [wintypes.FILETIME() for _ in range(4)]
        kernel.GetProcessTimes(handle, *(ctypes.byref(each) for each in times))
        kernel.CloseHandle(handle)
        return sum(each.dwHighDateTime << 32 | each.dwLowDateTime for each in times[2:]) / 1e7

    one = Claude()
    first = Waiter(one, "s1")
    check("arms: a pipe of its own for the Claude Code process", soon(one.waits))
    kept = json.loads(one.record.read_text(encoding="utf-8"))
    check("arms: the record of the session", kept == {
        "pid": one.pid, "start": one.start, "sessionId": "s1", "transcript": "/work/s1.jsonl", "cwd": "/work/project",
        "entrypoint": "cli"})
    plain = Claude()
    alone = Waiter(plain, "p1", command=[sys.executable, "-I", str(WAKE)])
    soon(plain.waits)
    time.sleep(0.5)
    used = cpu(alone.process.pid)
    time.sleep(2)
    check("arms: it waits without polling, no CPU", not alone.ended() and cpu(alone.process.pid) - used <= 0.02)

    # The end of a turn, and /clear, which gives the process another session id.
    second = Waiter(one, "s2", event="Stop")
    check("one waits for each process: the next run exits 0 at once", lambda: second.status() == 0)
    check("the record follows the session id the process is on, as after /clear",
          json.loads(one.record.read_text(encoding="utf-8"))["sessionId"] == "s2")
    check("the first still waits", not first.ended() and one.waits())
    check("nothing but tell and its words wakes it", soon(one.waits) and not first.ended()
          if all(one.hand(data) != b"taken" for data in (b"hello", b"tell", b"tell\n")) else False)
    # A program that came to the pipe and went, and one that says nothing: it goes on waiting for the next.
    from multiprocessing import connection
    connection.Client(usage.wake_pipe(one.pid, one.start), family="AF_PIPE").close()
    check("a program that comes and goes leaves it waiting", soon(one.waits) and not first.ended())

    check("tell: taken, as it answers claude-switch",
          one.hand(b"tell\nWords of the switch.\nSecond line, with \xc3\xa9.\n\0") == b"taken")
    check("tell: exit 2, which wakes the session", lambda: first.status() == 2)
    check("tell: the words on stderr, which Claude reads",
          first.words() == "Words of the switch.\nSecond line, with é.\n")
    check("tell: its pipe and record go", not one.waits() and not one.record.exists())
    check("tell: nothing waits there any more", one.hand(b"tell\nx\0") is None)

    # The end of the turn the words started.
    again = Waiter(one, "s2", event="Stop")
    check("the end of the turn it woke arms it again", soon(one.waits) and not again.ended())
    one.end()
    check("ends once its Claude Code is gone, exit 0, with nothing said",
          lambda: again.status() == 0 and again.words() == "")
    check("ends: its pipe and record go", soon(lambda: not one.record.exists()) and not one.waits())

    # The record of a process gone, left by a waiter killed with it, goes when another one arms.
    write(folder / "99999996-1.json", {"pid": 99999996, "start": "1"})
    write(folder / f"{plain.pid}-1.json", {"pid": plain.pid, "start": "1"})
    two = Claude()
    third = Waiter(two, "t1")
    check("the records of processes gone go when the next waiter arms, not the one of a process that runs",
          soon(two.waits) and soon(lambda: not (folder / "99999996-1.json").exists()
                                   and not (folder / f"{plain.pid}-1.json").exists()) and plain.record.exists())

    bare = dict(HOME=str(root / "bare"), USERPROFILE=str(root / "bare"))
    waiter = Waiter(two, "none", **bare)
    check("no store of accounts: exit 0 at once, nothing written",
          lambda: waiter.status() == 0 and not any((root / "bare").iterdir()))
    waiter = Waiter(99999996, "gone")
    check("a Claude Code that isn't there: exit 0 at once", lambda: waiter.status() == 0)
    waiter = Waiter(None, "nobody", command=[sys.executable, "-I", str(WAKE)])
    if not os.environ.get("CLAUDECODE"):
        check("no Claude Code above it: exit 0 at once", lambda: waiter.status() == 0)

    # Without CLAUDE_PID, the Claude Code it runs under: cmd.exe under that name, which runs it as its child.
    def under(path):
        """A program at PATH that runs the waiter below it."""
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(pathlib.Path(os.environ["SystemRoot"]) / "System32" / "cmd.exe", path)
        return f'"{path}" /d /s /c ""{sys.executable}" -I "{WAKE}""'

    before = set(folder.glob("*.json"))
    child = Waiter(None, "child", command=under(root / "run" / "claude.exe"))
    check("without CLAUDE_PID, the Claude Code it runs under",
          soon(lambda: set(folder.glob("*.json")) - before) and not child.ended())
    armed = json.loads(next(iter(set(folder.glob("*.json")) - before)).read_text(encoding="utf-8"))
    check("without CLAUDE_PID: tell wakes it too", lambda: armed["pid"] == child.process.pid and soon(
        lambda: usage.pipe_waits(usage.wake_pipe(armed["pid"], armed["start"]))) and usage.hand_over(armed)
        and child.status() == 2 and child.words() == f"{WORDS}\n")

    # A session of Claude Desktop, which keeps its own login: told by what Claude Code says of itself, or by where the
    # Claude Code of its Code tab is.
    before = set(folder.glob("*.json"))
    of_desktop = Claude()
    desk = Waiter(of_desktop, "desk", entrypoint="claude-desktop")
    check("a session of Claude Desktop: exit 0 at once, nothing armed",
          lambda: desk.status() == 0 and set(folder.glob("*.json")) == before and not of_desktop.waits())
    desk = Waiter(None, "desk", command=under(
        root / "Local" / "Claude-Data" / "claude_x" / "claude-code" / "2.1.358" / "0" / "claude.exe"))
    check("a session of Claude Desktop, by its program: exit 0 at once, nothing armed",
          lambda: desk.status() == 0 and set(folder.glob("*.json")) == before)

    # A session that ends once it answered: Claude Code waits for its background hooks before it ends, so a waiter would
    # hold it. One that goes on taking messages: a terminal session a person attends, and one a program shows a person
    # as it's written.
    stream = ("--output-format", "stream-json", "--verbose", "--input-format", "stream-json", "--model=haiku")
    for name, attended, entrypoint, arguments, arms in (
            ("claude -p, which ends once it answered", "0", "sdk-cli", ("-p", "Reply with OK."), False),
            ("one prompt of the Agent SDK", "0", "sdk-ts", stream, False),
            ("a session a program shows a person as it's written", "0", "sdk-ts",
             (*stream, "--permission-prompt-tool=stdio", "--include-partial-messages"), True),
            ("a terminal session a person attends", "1", "cli", (), True),
            ("claude -p of a Claude Code that doesn't say whether a person attends", None, "cli",
             ("-p", "Reply with OK."), False),
            ("a terminal session of a Claude Code that doesn't say it", None, "cli", (), True)):
        claude = Claude(*arguments)
        waiter = Waiter(claude, "kind", entrypoint=entrypoint, attended=attended)
        if arms:
            check(f"{name}: it arms, and tell wakes it", lambda: soon(claude.waits)
                  and claude.hand(b"tell\nCarry on.\0") == b"taken" and waiter.status() == 2)
        else:
            check(f"{name}: exit 0 at once, nothing armed",
                  lambda: waiter.status() == 0 and not claude.record.exists() and not claude.waits())
        claude.end()

    # usage.py remote restore hands /after-switch to the waiter itself: in a session no key reaches, as its process has
    # no console of its own here, and in one Claude Code keeps no record of, whose last turn a limit stopped.
    write(home / ".claude" / "keybindings.json", {"bindings": [{"context": "Chat", "bindings": {
        "ctrl+x ctrl+q": "command:remote-control", "ctrl+x ctrl+r": "command:after-switch"}}]})
    recorded, unknown = Claude(), Claude()
    write(home / ".claude" / "sessions" / f"{recorded.pid}.json", {
        "pid": recorded.pid, "procStart": recorded.start, "kind": "interactive", "status": "idle", "name": "recorded",
        "statusUpdatedAt": 0})
    stopped = "bbbbbbbb-0000-4000-8000-000000000005"
    write(home / ".claude" / "projects" / "-work" / f"{stopped}.jsonl", "".join(json.dumps(line) + "\n" for line in (
        {"type": "user", "timestamp": "2026-12-12T00:00:00Z", "message": {"content": "go on"}}, LIMIT)))
    fourth, fifth = Waiter(recorded, "aaaaaaaa-0000-4000-8000-000000000004"), Waiter(unknown, stopped)
    soon(lambda: recorded.waits() and unknown.waits())
    timing = dict(env, CLAUDE_SWITCH_REMOTE_SETTLE="1", CLAUDE_SWITCH_REMOTE_BACK="2", CLAUDE_SWITCH_REMOTE_WAIT="10",
                  CLAUDE_SWITCH_REMOTE_SOCKET=str(root / "none.sock"))
    for step in ("save", "restore"):
        subprocess.run([sys.executable, "-I", str(USAGE_PY), "remote", step], env=timing, stdin=subprocess.DEVNULL,
                       capture_output=True, timeout=120, creationflags=subprocess.CREATE_NO_WINDOW)
    check("restore: the waiter of a session no key reaches takes the words of /after-switch, and wakes it",
          lambda: fourth.status() == 2 and fourth.words() == f"{WORDS}\n")
    check("restore: and the waiter of a session Claude Code keeps no record of, which a limit stopped",
          lambda: fifth.status() == 2 and fifth.words() == f"{WORDS}\n")
    check("restore: done with both", not (store / ".remote.json").exists())
finally:
    for process in running:
        process.kill()
    for process in running:
        process.wait()
    shutil.rmtree(root, ignore_errors=True)

print(f"{passes} passed, {len(failures)} failed")
sys.exit(1 if failures else 0)
