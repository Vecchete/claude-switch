#!/usr/bin/env python3
"""Smoke tests of automatic switching in the Windows port: the checks of tests/test-auto.sh, on a scratch profile,
against a stand-in usage endpoint and gateway on this machine, with a stand-in claude, Desktop helper, notifier and
task scheduler. What list and the prompt show, auto on and off, auto order, an order of your own, the 5-hour limit,
the watch and the hook Claude Code runs, and Remote Control brought back after a switch.
Then what only Windows does: the hook runs Python with no shell between, the watch is a scheduled task, a session is
told by the creation time of its process, what a helper says in a hook stays out of what Claude reads, and a profile
whose path isn't ASCII works the same. They run on Windows, where tests/test-auto.sh can't, and on Linux.
Usage: test-auto.py [SCRIPT [USAGE_PY [HOOK_PY]]], windows/claude-switch.py, windows/usage.py and windows/hook.py by
default."""
import contextlib
import csv
import datetime
import http.server
import json
import os
import pathlib
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time

WINDOWS = os.name == "nt"
# A run as claude-switch starts usage.py: with a console of its own and no window on Windows.
NO_WINDOW = subprocess.CREATE_NO_WINDOW if WINDOWS else 0
HERE = pathlib.Path(__file__).resolve().parent
SCRIPT = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else HERE.parent / "claude-switch.py").resolve()
USAGE_PY = pathlib.Path(sys.argv[2] if len(sys.argv) > 2 else HERE.parent / "usage.py").resolve()
HOOK_PY = pathlib.Path(sys.argv[3] if len(sys.argv) > 3 else HERE.parent / "hook.py").resolve()
# The scratch profile's path isn't ASCII: what this says of it goes out in UTF-8, not in the code page of Windows.
for stream in (sys.stdout, sys.stderr):
    stream.reconfigure(encoding="utf-8", errors="replace")
DAY = 86400000
FAR = 4102444800000
failures = []
passes = 0


def check(name, condition):
    global passes
    if condition:
        passes += 1
    else:
        failures.append(name)
        print("FAIL", name)
        if os.environ.get("CLAUDE_SWITCH_FAIL_FAST"):
            sys.exit(1)


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data) if not isinstance(data, str) else data, encoding="utf-8")


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def executable(path, text):
    """A script the port runs: a .cmd on Windows, a file with a #! line elsewhere."""
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


def now():
    return int(time.time() * 1000)


def iso(ms):
    return datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")


def started_at_here():
    """When this process started, as Claude Code writes it in procStart: the start time /proc gives it on Linux, the
    creation time of the process on Windows. Read here apart from usage.py, which is what is tested."""
    if not WINDOWS:
        return pathlib.Path(f"/proc/{os.getpid()}/stat").read_text().rpartition(")")[2].split()[19]
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.windll.kernel32
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
    times = [wintypes.FILETIME() for _ in range(4)]
    kernel.GetProcessTimes(kernel.GetCurrentProcess(), *(ctypes.byref(entry) for entry in times))
    return str(times[0].dwHighDateTime << 32 | times[0].dwLowDateTime)


def lock_of(path):
    """The lock of the store PATH, taken as claude-switch takes it: the open file, which frees it once closed. None while
    a run holds it."""
    handle = open(path, "a+b")
    try:
        if WINDOWS:
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


def user_sid():
    line = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"], capture_output=True, text=True, check=True).stdout
    return next(csv.reader([line.strip()]))[1]


class Server(http.server.BaseHTTPRequestHandler):
    """The usage endpoint and the gateways: what ANSWERS holds for a path and a token, 404 otherwise. Logs each request.
    A PATCH or a PUT, which renames a session of Remote Control, goes in WRITES and is answered 200, but a PATCH of a
    title of RETIRED, which is answered as where /v1/sessions is retired."""
    answers = {}
    requests = []
    writes = []
    retired = set()

    def write_session(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        Server.writes.append({"method": self.command, "path": self.path, "title": body.get("title"),
                              "headers": {name.lower(): value for name, value in self.headers.items()}})
        status, answer = 200, {}
        if self.command == "PATCH" and body.get("title") in Server.retired:
            status, answer = 400, {"error": {"type": "invalid_request_error", "reason": "sessions_v1_retired"}}
        payload = json.dumps(answer).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    do_PATCH = do_PUT = write_session
    # What the Anthropic API answers a long-lived token, by path and token: its status and the
    # anthropic-ratelimit-unified-* headers of its subscription.
    heads = {}

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        token = self.headers.get("Authorization", "")[len("Bearer "):]
        Server.requests.append((self.path, token))
        status, fields = Server.heads.get((self.path, token), (401, {}))
        payload = json.dumps({} if status == 200 else {"error": {"type": "rate_limit_error"}}).encode()
        self.send_response(status)
        for name, value in fields.items():
            self.send_header(name, value)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        token = self.headers.get("Authorization", "")[len("Bearer "):]
        Server.requests.append((self.path, token))
        status, body = Server.answers.get((self.path, token), (404, {"error": "not here"}))
        payload = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *arguments):
        pass


def week(percent, resets, window=None):
    """A usage answer: the week at PERCENT until RESETS, and a 5-hour window at WINDOW percent when given."""
    limits = [{"kind": "weekly_all", "percent": percent, "resets_at": iso(resets)}]
    if window is not None:
        limits.append({"kind": "session", "percent": window, "resets_at": iso(resets)})
    return {"seven_day": {"utilization": percent, "resets_at": iso(resets)}, "limits": limits}


def unified(used, resets, status="allowed"):
    """The anthropic-ratelimit-unified-* headers of a subscription with no 5-hour window: its week at USED, a fraction,
    until RESETS, and its status, rejected once it's used up."""
    return {"anthropic-ratelimit-unified-7d-utilization": str(used),
            "anthropic-ratelimit-unified-7d-reset": str(resets // 1000), "anthropic-ratelimit-unified-7d-status": status}


def budget(spend, resets):
    return {"info": {"spend": spend, "max_budget": 25, "budget_reset_at": iso(resets)}}


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Server)
threading.Thread(target=server.serve_forever, daemon=True).start()
PORT = server.server_address[1]
root = pathlib.Path(tempfile.mkdtemp(prefix="claude-switch-auto."))
denied = []
# The stand-in sessions, which end with the test whatever happens.
fixtures = []
try:
    # The profile's path holds a letter that isn't ASCII, as a Windows user name may: what usage.py says of it comes
    # back to claude-switch whole.
    home, bin_, state = root / "home-ç", root / "bin", root / "state"
    share = home / ".local" / "share" / "claude-switch"
    store = home / ".claude-accounts"
    claude_dir = home / ".claude"
    settings = claude_dir / "settings.json"
    credentials = claude_dir / ".credentials.json"
    config = home / ".claude.json"
    sessions = claude_dir / "sessions"
    for folder in (sessions, bin_, state, share, store):
        folder.mkdir(parents=True, exist_ok=True)
    fake = HERE / "fake-claude.py"
    if WINDOWS:
        executable(bin_ / "claude.cmd", f'@"{sys.executable}" "{fake}" %*\n')
        executable(bin_ / "schtasks.cmd", '@echo %*>>"%FAKE_STATE%\\watch"\n@exit /b 0\n')
        executable(share / "notify.ps1", 'param($Title, $Body)\n'
                                         'Add-Content -LiteralPath "$env:FAKE_STATE\\notify" -Value "$Title $Body" '
                                         '-Encoding UTF8\n')
    else:
        executable(bin_ / "claude", f'#!/bin/sh\nexec "{sys.executable}" "{fake}" "$@"\n')
        executable(bin_ / "systemctl", '#!/bin/sh\nprintf "%s\\n" "$*" >> "$FAKE_STATE/watch"\n')
        executable(bin_ / "notify-send", '#!/bin/sh\nprintf "%s\\n" "$*" >> "$FAKE_STATE/notify"\n')
    # The Desktop helper logs what claude-switch asks of it, says something, and answers with the statuses
    # FAKE_DESKTOP_SWITCH gives each switch in turn, "3,0" for instance. FAKE_DESKTOP_INSIDE=0: Desktop runs the caller.
    executable(share / "desktop.py", f"#!{sys.executable}\n"
               "import os, pathlib, sys\n"
               "log = pathlib.Path(os.environ['FAKE_STATE']) / 'desktop'\n"
               "with open(log, 'a', encoding='utf-8') as handle:\n"
               "    handle.write(' '.join(sys.argv[1:]) + '\\n')\n"
               "print('desktop helper ran:', ' '.join(sys.argv[1:]), flush=True)\n"
               "if sys.argv[1] == 'switch':\n"
               "    count = sum(line.startswith('switch') for line in log.read_text(encoding='utf-8').splitlines())\n"
               "    statuses = os.environ.get('FAKE_DESKTOP_SWITCH', '0').split(',')\n"
               "    status = statuses[0] if len(statuses) == 1 else statuses[count - 1] if count <= len(statuses) else '0'\n"
               "    sys.exit(int(status or 0))\n"
               "if sys.argv[1] == 'inside':\n"
               "    sys.exit(int(os.environ.get('FAKE_DESKTOP_INSIDE', '1')))\n"
               "if sys.argv[1] == 'ready':\n"
               "    sys.exit(int(os.environ.get('FAKE_DESKTOP_READY', '0')))\n"
               "sys.exit(int(os.environ.get('FAKE_DESKTOP_QUIT', '0')) if sys.argv[1] == 'quit' else 0)\n")
    shutil.copy2(USAGE_PY, share / "usage.py")
    (share / "usage.py").chmod(0o755)
    # The programs of the hooks, as install.ps1 and install.sh put them there.
    waiter_file = share / ("wake.py" if WINDOWS else "wake.sh")
    shutil.copy2(HERE.parent / "wake.py" if WINDOWS else HERE.parent.parent / "share" / "wake.sh", waiter_file)
    if WINDOWS:
        shutil.copy2(HOOK_PY, share / "hook.py")
        shutil.copy2(SCRIPT, share / "claude-switch.py")

    env = {key: value for key, value in os.environ.items() if not key.upper().startswith(("CLAUDE", "ANTHROPIC"))}
    for key in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY"):
        env.pop(key, None)
    env.update(HOME=str(home), USERPROFILE=str(home), APPDATA=str(root / "roaming"), LOCALAPPDATA=str(root / "local"),
               PATH=f"{bin_}{os.pathsep}{os.environ['PATH']}", FAKE_STATE=str(state), TZ="UTC", no_proxy="127.0.0.1",
               NO_PROXY="127.0.0.1", CLAUDE_SWITCH_ANTHROPIC_URL=f"http://127.0.0.1:{PORT}",
               CLAUDE_SWITCH_REMOTE_SOCKET=str(state / "remote.sock"), CLAUDE_SWITCH_TAKE_IN_MS="0")

    def run(*arguments, stdin="", **extra):
        return subprocess.run([sys.executable, "-I", str(SCRIPT), *arguments], env=dict(env, **extra), cwd=home,
                              input=stdin, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=300)

    def out(result):
        return result.stdout + result.stderr

    def log(name):
        path = state / name
        return path.read_text(encoding="utf-8-sig", errors="replace") if path.exists() else ""

    def calls():
        return "".join(f"{line}|" for line in log("desktop").splitlines())

    def live_access():
        return read(credentials)["claudeAiOauth"]["accessToken"]

    def env_token():
        found = read(settings).get("env", {})
        return (found.get("ANTHROPIC_AUTH_TOKEN") or "") + (found.get("ANTHROPIC_API_KEY") or "")

    def rows(result):
        return result.stdout.splitlines()

    def marked(name):
        return any(line.startswith(f"* {name} ") for line in rows(run("list")))

    def usage_file(stem, refused=False):
        return store / ".usage" / f"{stem}{'.refused' if refused else ''}.json"

    def change_reading(stem, **fields):
        data = read(usage_file(stem))
        data.update(fields)
        write(usage_file(stem), data)

    def week_passed(stem):
        """The reading of STEM says its week reset a moment ago, as it does once its reset time passed."""
        data = read(usage_file(stem))
        data["weekly"]["resets"] = now() - 1000
        data["at"] = now() - 2000
        write(usage_file(stem), data)

    def stale(stem):
        """The reading of STEM as old as the last run of the task, so the next watch reads it again."""
        change_reading(stem, at=0)

    def old_switch():
        """The last switch, a minute ago: a hook's session failed after it."""
        write(store / ".switched", f"{now() - 60000}\n")

    def by_hand(name):
        """Puts the machine on the account NAME by hand, then turns automatic switching on again without moving the
        machine, as the checks after it need: a switch by hand turns it off, and auto on would go to the best
        account."""
        run(name)
        (store / ".auto").touch()

    def held_before(name, file):
        """The same, and the account FILE held by hand, as an earlier claude-switch held a switch by hand."""
        by_hand(name)
        write(store / ".hold", f"{file}\n")

    def limit_wait():
        """How long a request may wait for the reset of a limit, in a program that has Claude Code wait one out."""
        return read(settings).get("env", {}).get("CLAUDE_CODE_RETRY_WATCHDOG_MAX_USAGE_LIMIT_WAIT_MS")

    def waiters(event):
        """The entries of claude-switch's waiter for EVENT in settings.json."""
        return [entry for entry in read(settings).get("hooks", {}).get(event, [])
                if any(waiter_file.name in part for hook in entry["hooks"]
                       for part in (hook["command"], *hook.get("args", [])))]

    def refused(stem):
        return usage_file(stem, refused=True).exists()

    def refusal_holds(stem):
        """True while the refusal STEM met keeps it from being chosen, as usage.py's refused_until says: a reading that
        shows the limits that stopped it with room again ends it, and its file stays."""
        probe = ("import importlib.util, sys; spec = importlib.util.spec_from_file_location('usage', sys.argv[1]); "
                 "usage = importlib.util.module_from_spec(spec); spec.loader.exec_module(usage); "
                 "print(usage.refused_until(sys.argv[2], usage.now_ms()) is not None)")
        result = subprocess.run([sys.executable, "-I", "-c", probe, str(share / "usage.py"),
                                 str(store / f"{stem}.json")], env=env, capture_output=True, text=True, timeout=60)
        return result.stdout.strip() == "True"

    def open_session(started=None):
        write(sessions / f"{os.getpid()}.json", {"pid": os.getpid(), "procStart": started or started_at_here(),
                                                 "kind": "interactive", "status": "busy"})

    def hook(payload, **extra):
        return run("hook", stdin=payload if isinstance(payload, str) else json.dumps(payload), **extra)

    def own_hooks():
        """The StopFailure entries of claude-switch in settings.json, whatever path they run it from."""
        found = []
        for entry in read(settings).get("hooks", {}).get("StopFailure", []):
            handler = entry["hooks"][0]
            arguments = handler.get("args") or []
            if (handler["command"].endswith(" hook") and "claude-switch" in handler["command"]) or \
                    (arguments[-1:] == ["hook"] and any("claude-switch" in part for part in arguments)):
                found.append(entry)
        return found

    def requests_since(count, token):
        return any(request_token == token for _, request_token in Server.requests[count:])

    # A machine on a@example.com (Max, with a 5-hour window), with an Ultra account, a gateway key with a budget and an
    # Anthropic API key kept beside it.
    write(credentials, {"claudeAiOauth": {"accessToken": "A-token", "refreshToken": "A-refresh", "expiresAt": FAR,
                                          "refreshTokenExpiresAt": FAR, "rateLimitTier": "default_claude_max_5x"}})
    # The migrations of Claude Code are done on this profile, as on any machine in use.
    write(config, {"oauthAccount": {"emailAddress": "a@example.com", "accountUuid": "acct-a",
                                    "organizationUuid": "org-a-0000", "organizationType": "claude_max",
                                    "organizationRateLimitTier": "default_claude_max_5x"},
                   "hasCompletedOnboarding": True, "migrationVersion": 15})
    write(store / "u@example.com_org-u-00.json",
          {"name": "ultra", "login": {"claudeAiOauth": {"accessToken": "U-token", "refreshToken": "U-refresh",
                                                        "expiresAt": FAR, "refreshTokenExpiresAt": FAR,
                                                        "rateLimitTier": "default_claude_max_20x"}},
           "oauthAccount": {"emailAddress": "u@example.com", "accountUuid": "acct-u", "organizationUuid": "org-u-0000",
                            "organizationType": "claude_max", "organizationRateLimitTier": "default_claude_max_20x"}})
    write(store / "key_gw.json", {"kind": "key", "name": "gw", "env": {"ANTHROPIC_AUTH_TOKEN": "G-secret",
                                                                     "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{PORT}/gw"}})
    write(store / "key_api.json", {"kind": "key", "name": "api", "env": {"ANTHROPIC_API_KEY": "K-secret"}})
    # Beside other hooks, the hooks of a claude-switch installed elsewhere before, one for a shell and one run with no
    # shell, as Windows writes it.
    write(settings, {"env": {"ENABLE_TOOL_SEARCH": "true"},
                     "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "other-stop"}]}],
                               "StopFailure": [
                                   {"matcher": "server_error", "hooks": [{"type": "command", "command": "other-failure"}]},
                                   {"matcher": "rate_limit", "hooks": [{"type": "command",
                                                                        "command": "/old/place/claude-switch hook"}]},
                                   {"matcher": "rate_limit", "hooks": [{"type": "command", "command": "C:\\old\\pyw.exe",
                                                                        "args": ["-3", "-I", "C:\\old\\claude-switch.py",
                                                                                 "hook"]}]}]}})
    if not WINDOWS:
        for path in (credentials, config, settings, *store.glob("*.json")):
            path.chmod(0o600)
        store.chmod(0o700)
    A, U = "a@example.com_org-a-00", "u@example.com_org-u-00"
    Server.answers = {
        ("/api/oauth/usage", "A-token"): (200, week(60, now() + 3 * DAY, 10)),
        ("/api/oauth/usage", "U-token"): (200, week(30, now() + 2 * DAY)),
        ("/key/info", "G-secret"): (200, budget(3.2, now() + 10 * DAY)),
    }

    # What each account has left, in list.
    result = run("list")
    lines = rows(result)
    check("list: the LEFT column", bool(lines) and re.search(r"UNTIL +LEFT$", lines[0]) is not None)
    active_line = next((line for line in lines if line.startswith("* a@example.com ")), "")
    check("list: the week of the active account, under a path that isn't ASCII",
          re.search(r" 40% until [A-Z][a-z]{2} [0-9]{2}:[0-9]{2}$", active_line) is not None)
    check("list: the week of another account", any(line.startswith("  ultra ") and " 70% until " in line for line in lines))
    check("list: a gateway budget", any(line.startswith("  gw ") and "$21.80 until " in line for line in lines))
    check("list: the credit of an Anthropic API key is not readable",
          any(line.startswith("  api ") and line.endswith(" not readable") for line in lines))
    check("list: says why, once", out(result).count("The credit an Anthropic API key has left is not readable: the "
                                                    "Billing page of the Claude Console shows it.") == 1)
    check("list prints no token", not re.search(r"secret|-token", out(result)))
    if not WINDOWS:
        check("list: the readings are private", stat.S_IMODE((store / ".usage").stat().st_mode) == 0o700
              and stat.S_IMODE(usage_file(U).stat().st_mode) == 0o600)
    shutil.rmtree(store / ".usage")
    result = run("list", CLAUDE_SWITCH_ANTHROPIC_URL="http://127.0.0.1:9")
    check("list offline: still a list", result.returncode == 0
          and any(line.startswith("  ultra ") and line.endswith(" -") for line in rows(result)))
    shutil.rmtree(store / ".usage")
    prompt = root / "prompt.py"
    prompt.write_text(
        "import builtins, importlib.util, sys\n"
        "spec = importlib.util.spec_from_file_location('claude_switch', sys.argv[1])\n"
        "module = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(module)\n"
        "module.read_key = lambda menu: 'q'\n"
        "builtins.input = lambda question='': ''\n"
        "try:\n"
        "    module.cmd_prompt()\n"
        "finally:\n"
        "    module.cleanup()\n", encoding="utf-8")
    shown = subprocess.run([sys.executable, "-I", str(prompt), str(SCRIPT)], env=env, cwd=home, input="",
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300).stdout
    check("the prompt: what each account has left", any("ultra" in line and "70% until " in line
                                                         for line in shown.splitlines()))
    # As the screen shows it: on Linux TERM draws the list with escape sequences, which a console of Windows only takes.
    plain = [re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", line).replace("\r", "") for line in shown.splitlines()]
    check("the prompt: the accounts in the order automatic switching takes them",
          [line.split(") ")[1].split()[0] for line in plain if re.match(r" [ >] \d\) ", line)]
          == ["ultra", "gw", "api", "a@example.com"])

    # auto on: the flag, the hook, the watch, and the best account at once.
    check("auto: off at first", "Automatic switching is off" in out(run("auto")))
    (state / "desktop").unlink(missing_ok=True)
    result = run("auto", "on", FAKE_DESKTOP_SWITCH="3,0")
    check("auto on: exit 0", result.returncode == 0)
    check("auto on: the flag", (store / ".auto").exists())
    check("auto on: one hook of claude-switch", len(own_hooks()) == 1)
    handler = read(settings)["hooks"]["StopFailure"][-1]["hooks"][0]
    if WINDOWS:
        # The hooks reference: with args, command is spawned with no shell, and must be a real program on Windows.
        runner = pathlib.Path(handler.get("command", "")).name.lower()
        check("auto on: the hook runs Python, with no shell between", runner in ("pyw.exe", "pythonw.exe", "python.exe")
              and "shell" not in handler and pathlib.Path(handler["command"]).is_file())
        check("auto on: the hook runs hook.py, which runs claude-switch",
              handler.get("args", [])[-3:] == ["-I", str(share / "hook.py"), "hook"])
        check("auto on: no console window, through pyw.exe when it's there",
              runner == "pyw.exe" or not shutil.which("pyw.exe", path=env["PATH"]))
    else:
        check("auto on: the hook runs this claude-switch", handler.get("command") == f"{SCRIPT} hook"
              and "args" not in handler)
    check("auto on: in the background, waking the session", handler.get("asyncRewake") is True
          and handler.get("timeout") == 120)
    check("auto on: on the errors a switch can help", read(settings)["hooks"]["StopFailure"][-1]["matcher"]
          == "rate_limit|billing_error|authentication_failed|oauth_org_not_allowed|account_on_hold|unknown")
    # The waiter of each session: started with it and at the end of each of its turns, for a week.
    started = waiters("SessionStart")
    check("auto on: the waiter at the start of each session, in the background, for a week, waking it",
          len(started) == 1 and "matcher" not in started[0] and len(started[0]["hooks"]) == 1
          and started[0]["hooks"][0]["asyncRewake"] is True and started[0]["hooks"][0]["timeout"] == 604800)
    if WINDOWS:
        check("auto on: the waiter runs Python, with no shell between and no console window",
              started[0]["hooks"][0]["command"] == handler["command"]
              and started[0]["hooks"][0]["args"][-2:] == ["-I", str(share / "wake.py")])
    check("auto on: and at the end of each turn, after the other hooks", waiters("Stop") == started
          and read(settings)["hooks"]["Stop"][-1] == started[0])
    check("auto on: no request waits out a limit, in a program that has Claude Code do so", limit_wait() == "60000")
    keys = read(claude_dir / "keybindings.json")["bindings"][0]["bindings"]
    check("auto on: the keys and /after-switch are there before a session needs them",
          keys == {"ctrl+x ctrl+q": "command:remote-control", "ctrl+x ctrl+r": "command:after-switch"}
          and (claude_dir / "skills" / "after-switch" / "SKILL.md").is_file())
    check("auto on: the other hooks stay", read(settings)["hooks"]["Stop"][0]["hooks"][0]["command"] == "other-stop"
          and read(settings)["hooks"]["StopFailure"][0]["hooks"][0]["command"] == "other-failure")
    check("auto on: the rest of settings stays", read(settings)["env"]["ENABLE_TOOL_SEARCH"] == "true"
          and (WINDOWS or stat.S_IMODE(settings.stat().st_mode) == 0o600))
    if WINDOWS:
        check("auto on: the watch task", "/Change /TN claude-switch-watch /ENABLE" in log("watch"))
    else:
        check("auto on: the watch timer", "--user enable --now claude-switch-watch.timer" in log("watch").splitlines())
    check("auto on: to Ultra, the best", live_access() == "U-token"
          and "Switched to ultra: ultra is the best account with room." in out(result))
    # On Windows, desktop.py says first whether its sign-in would take: a restart that signs it out helps nobody.
    ready = "ready {}|" if WINDOWS else ""
    check("auto on: Desktop restarted without a question, once its sign-in would take",
          calls() == f"switch acct-u|{ready.format('acct-u')}quit|switch acct-u|start|")
    check("auto on: a notification", "Switched to ultra" in log("notify"))
    before = settings.read_bytes()
    result = run("auto", "on")
    check("auto on again: settings unchanged", settings.read_bytes() == before)
    check("auto on again: stays", "It stays on ultra, the best account with room." in out(result))
    result = run("auto")
    check("auto: says it's on, and the best", "Automatic switching is on" in out(result)
          and "The best account with room now is ultra." in out(result))

    # The watch: nothing without an open session, then the best account with room.
    Server.answers[("/api/oauth/usage", "U-token")] = (200, week(100, now() + 2 * DAY))
    stale(U)
    count = len(Server.requests)
    result = run("watch")
    check("watch, no session: nothing read", result.returncode == 0 and len(Server.requests) == count
          and live_access() == "U-token")
    # The hooks of an older claude-switch, brought up to date by the watch, with no session open: its waiter's, taken
    # out here, the errors its hook runs on, and the wait at a limit, which stays where the user set another one.
    before = settings.read_bytes()
    # auto off takes the wait at a limit out with its hooks, but not one of the user's. In a copy of the profile.
    aside = root / "off-home"
    shutil.copytree(home, aside)
    data = read(settings)
    data["env"]["CLAUDE_CODE_RETRY_WATCHDOG_MAX_USAGE_LIMIT_WAIT_MS"] = "21600000"
    write(aside / ".claude" / "settings.json", data)
    run("auto", "off", HOME=str(aside), USERPROFILE=str(aside))
    data = read(aside / ".claude" / "settings.json")
    check("auto off: a wait of the user's stays", len(data["hooks"]["StopFailure"]) == 1
          and data["env"].get("CLAUDE_CODE_RETRY_WATCHDOG_MAX_USAGE_LIMIT_WAIT_MS") == "21600000")
    data = read(settings)
    data["hooks"].pop("SessionStart")
    data["hooks"]["Stop"] = [entry for entry in data["hooks"]["Stop"] if entry not in waiters("Stop")]
    data["hooks"]["StopFailure"][-1]["matcher"] = "rate_limit"
    if WINDOWS:
        data["hooks"]["StopFailure"][-1]["hooks"][0]["args"][-2] = str(share / "claude-switch.py")
    data["env"].pop("CLAUDE_CODE_RETRY_WATCHDOG_MAX_USAGE_LIMIT_WAIT_MS")
    write(settings, data)
    run("watch")
    check("watch, no session: the hooks of an older claude-switch, as this one writes them",
          read(settings)["hooks"] == json.loads(before)["hooks"] and limit_wait() == "60000")
    settings.write_bytes(before)
    run("watch")
    check("watch, no session: settings.json left alone once they're there", settings.read_bytes() == before)
    data = read(settings)
    data["env"]["CLAUDE_CODE_RETRY_WATCHDOG_MAX_USAGE_LIMIT_WAIT_MS"] = "21600000"
    data["hooks"]["StopFailure"][-1]["matcher"] = "rate_limit"
    write(settings, data)
    run("watch")
    check("watch: a wait of the user's stays where the hooks are written again", limit_wait() == "21600000"
          and read(settings)["hooks"]["StopFailure"][-1]["matcher"] != "rate_limit")
    settings.write_bytes(before)
    # A session file whose process is another one now, and one whose process ended.
    open_session(started="1")
    ended = subprocess.Popen([sys.executable, "-c", "pass"])
    ended.wait()
    # Without procStart, only whether the process runs tells: it ended, though this test still holds it.
    write(sessions / "ended.json", {"pid": ended.pid})
    run("watch")
    check("watch: a session that isn't running counts for nothing", len(Server.requests) == count
          and live_access() == "U-token")
    (sessions / "ended.json").unlink()
    open_session()
    (state / "desktop").unlink(missing_ok=True)
    stale(U)
    result = run("watch")
    check("watch: a full week goes to the next rank, a key", result.returncode == 0 and env_token() == "G-secret")
    check("watch: says why", re.search(r"^Switched to gw: ultra reached its weekly limit, until ", result.stdout,
                                       re.MULTILINE) is not None)
    check("watch: a key leaves Desktop alone", log("desktop") == "")
    count = len(Server.requests)
    # The log past 1 MB keeps its last lines.
    (store / ".auto.log").write_text(("0" * 600 + "\n") * 2200, encoding="utf-8")
    result = run("watch")
    check("watch: on the best already, nothing to say", out(result) == "" and marked("gw"))
    check("watch: a log past 1 MB keeps its last lines", sum(
        line.startswith("0") for line in (store / ".auto.log").read_text(encoding="utf-8").splitlines()) == 2000)
    check("watch: what this run read isn't read again", not requests_since(count, "U-token"))
    change_reading("key_gw", at=now() - 250000)
    change_reading(U, at=now() - 250000)
    count = len(Server.requests)
    run("watch")
    check("watch: what the last run read is read again", requests_since(count, "G-secret"))
    check("watch: a full week is read again, a Reset gives it back before its time", requests_since(count, "U-token"))
    Server.answers[("/api/oauth/usage", "U-token")] = (200, week(5, now() + 7 * DAY))
    week_passed(U)
    run("watch")
    check("watch: back to Ultra once its week reset", live_access() == "U-token" and env_token() == "" and marked("ultra"))

    # A switch typed by hand turns automatic switching off, and says so. auto on goes back to the first account with
    # room at once.
    old_switch()
    result = run("a@example.com")
    check("by hand: switched", marked("a@example.com"))
    off = "Automatic switching is off now, since you chose {} yourself: claude-switch auto on turns it on again."
    check("by hand: automatic switching off, and said, nothing held", not (store / ".auto").exists()
          and not (store / ".hold").exists() and off.format("a@example.com") in result.stdout.splitlines())
    check("by hand: the time of the switch, for the hook",
          int((store / ".switched").read_text(encoding="utf-8")) > now() - 30000)
    check("by hand: the hooks and the watch go", not own_hooks() and not waiters("SessionStart") and not waiters("Stop")
          and limit_wait() is None and log("watch").splitlines()[-1].rstrip().endswith(
              "/DISABLE" if WINDOWS else "--user disable --now claude-switch-watch.timer"))
    Server.answers[("/api/oauth/usage", "A-token")] = (200, week(100, now() + 3 * DAY, 10))
    stale(A)
    result = run("watch")
    check("by hand: the machine stays, also once that account runs out", marked("a@example.com") and out(result) == "")
    result = run("auto", "on")
    check("by hand: auto on goes to the first account with room at once", marked("ultra")
          and re.search(r"^Switched to ultra: ", result.stdout, re.MULTILINE) is not None)
    # A hold an earlier claude-switch made with automatic switching on keeps its account while that has room, and goes
    # once it runs out.
    Server.answers[("/api/oauth/usage", "A-token")] = (200, week(60, now() + 3 * DAY, 10))
    stale(A)
    held_before("a@example.com", f"{A}.json")
    result = run("watch")
    check("held before: the watch keeps it",
          marked("a@example.com") and out(result) == "" and (store / ".hold").exists())
    Server.answers[("/api/oauth/usage", "A-token")] = (200, week(100, now() + 3 * DAY, 10))
    stale(A)
    run("watch")
    check("held before: let go once it runs out", marked("ultra") and not (store / ".hold").exists())
    # The Reset of claude.ai gives the week back before its time: held again, the account its last reading says is full
    # is read again, and the watch keeps it.
    Server.answers[("/api/oauth/usage", "A-token")] = (200, week(0, now() + 7 * DAY, 0))
    held_before("a@example.com", f"{A}.json")
    change_reading(A, at=now() - 250000)
    run("watch")
    check("held after a Reset: read again and kept", marked("a@example.com"))
    Server.answers[("/api/oauth/usage", "A-token")] = (200, week(100, now() + 3 * DAY, 10))
    stale(A)
    run("watch")
    check("held after a Reset: let go once it runs out again", marked("ultra"))
    run("auto", "on")

    # Nothing has room: the machine stays, one notification a day.
    Server.answers[("/api/oauth/usage", "U-token")] = (200, week(100, now() + 2 * DAY))
    week_passed(U)
    Server.answers[("/key/info", "G-secret")] = (200, budget(25.5, now() + 10 * DAY))
    stale("key_gw")
    subprocess.run([sys.executable, "-I", str(share / "usage.py"), "refuse", str(store / "key_api.json"), "billing_error"],
                   env=env, capture_output=True, timeout=120)
    (state / "notify").unlink(missing_ok=True)
    result = run("watch")
    check("nothing has room: stays", result.returncode == 0 and marked("ultra"))
    check("nothing has room: a notification", "No Claude account has room" in log("notify"))
    check("nothing has room: says which comes back first", "The first to have room again: api" in log("notify"))
    run("watch")
    check("nothing has room: once a day", log("notify").count("No Claude account") == 1)

    # The hook: a session meets the limit of the active account.
    for path in (store / ".usage").glob("*.refused.json"):
        path.unlink()
    Server.answers.update({("/api/oauth/usage", "U-token"): (200, week(30, now() + 2 * DAY)),
                           ("/key/info", "G-secret"): (200, budget(3.2, now() + 10 * DAY)),
                           ("/api/oauth/usage", "A-token"): (200, week(60, now() + 3 * DAY, 10))})
    shutil.rmtree(store / ".usage")
    run("watch")
    check("hook setup: on Ultra", marked("ultra"))
    Server.answers[("/api/oauth/usage", "U-token")] = (200, week(100, now() + 2 * DAY))
    # A log past 1 MB, cut before the hook writes to it.
    (store / ".auto.log").write_text(("0" * 600 + "\n") * 2200, encoding="utf-8")
    old_switch()
    failed = now()
    result = hook({"session_id": "s1", "hook_event_name": "StopFailure", "error": "rate_limit",
                   "last_assistant_message": "You've hit your weekly limit"},
                  ANTHROPIC_AUTH_TOKEN="from-the-session", CLAUDE_CODE_OAUTH_TOKEN="from-the-session")
    check("hook: exit 2 wakes the session", result.returncode == 2)
    check("hook: the account that stopped is refused until its week resets",
          refused(U) and read(usage_file(U, refused=True))["until"] > now() + DAY)
    check("hook: the next account is live", env_token() == "G-secret")
    check("hook: one sentence for Claude", len(result.stderr.splitlines()) == 1 and re.fullmatch(
        r"claude-switch moved this machine to gw: ultra reached its weekly limit, until .*\. The request that failed "
        r"can go out again now: carry on with the task where it stopped\.", result.stderr.strip()) is not None)
    check("hook: nothing on stdout", result.stdout == "")
    check("hook: claude-switch said the rest in its log",
          "Switched to gw, a gateway key" in (store / ".auto.log").read_text(encoding="utf-8"))
    check("hook: a log past 1 MB keeps its last lines", sum(
        line.startswith("0") for line in (store / ".auto.log").read_text(encoding="utf-8").splitlines()) == 2000)
    check("hook: a wake counted", len((store / ".woken" / "s1").read_text(encoding="utf-8").split()) == 1)
    # Nothing to say to a session no switch helps: what claude-switch says of it is for its log.
    ended_run = {"CLAUDE_CODE_SESSION_ATTENDED": "0", "CLAUDE_SWITCH_ALONE": "yes"}
    result = hook({"session_id": "p2", "error": "overloaded", "last_assistant_message": "x"}, **ended_run)
    check("hook: no word for a session nothing moved for",
          result.returncode == 0 and out(result) == "" and marked("gw"))

    # A run of claude -p, or one a program gives a single prompt, ends on the error of its turn, and Claude Code ends
    # the hook it has just started with every process below it: the machine moves on for the next run all the same.
    # HANDLER is that hook as auto on wrote it, before the switches by hand below take it out.
    handler = own_hooks()[0]["hooks"][0]
    command = [handler["command"], *handler["args"]] if WINDOWS else handler["command"]

    def one_prompt(payload, alive_for):
        """The hook as Claude Code runs it for claude -p, ended ALIVE_FOR seconds later with every process below it,
        told by their parents."""
        session = dict(env, CLAUDE_PID=str(os.getpid()), CLAUDE_CODE_SESSION_ATTENDED="0",
                       CLAUDE_CODE_ENTRYPOINT="sdk-cli")
        words = subprocess.Popen(command, shell=not WINDOWS, env=session, cwd=home, stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
        words.stdin.write(json.dumps(payload).encode())
        words.stdin.close()
        time.sleep(alive_for)
        if words.poll() is not None:
            return False
        if WINDOWS:
            subprocess.run([shutil.which("taskkill"), "/T", "/F", "/PID", str(words.pid)], capture_output=True)
        else:
            listed = subprocess.run(["ps", "-e", "-o", "pid=,ppid="], capture_output=True, text=True).stdout
            parents = [tuple(map(int, line.split())) for line in listed.splitlines()]
            below = [words.pid]
            for pid in below:
                below += [child for child, parent in parents if parent == pid]
            for pid in reversed(below):
                with contextlib.suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGKILL)
        words.wait()
        return True

    for turn in range(3):
        by_hand("ultra")
        old_switch()
        for path in (store / ".usage").glob("*.refused.json"):
            path.unlink()
        cut = one_prompt({"session_id": f"p{turn}", "hook_event_name": "StopFailure", "error": "rate_limit",
                          "last_assistant_message": "You've hit your weekly limit"}, 0.5)
        check(f"hook: claude -p ended before its hook was done, run {turn + 1}", cut and live_access() == "U-token")
        for _ in range(150):
            if env_token() == "G-secret":
                break
            time.sleep(0.1)
        check(f"hook: claude -p ended with its hook, and the machine moved on all the same, run {turn + 1}",
              env_token() == "G-secret" and refused(U))
        # The run that works may still say what it did.
        for _ in range(100):
            free = lock_of(store / ".lock")
            if free is not None:
                free.close()
                break
            time.sleep(0.1)
    # The same hook in a session that goes on, whose input a program streams in, wakes it with its one sentence.
    by_hand("ultra")
    old_switch()
    for path in (store / ".usage").glob("*.refused.json"):
        path.unlink()
    result = subprocess.run(command, shell=not WINDOWS,
                            env=dict(env, CLAUDE_PID=str(os.getpid()), CLAUDE_CODE_SESSION_ATTENDED="0",
                                     CLAUDE_CODE_ENTRYPOINT="sdk-ts"), cwd=home, input=json.dumps(
                                         {"session_id": "p9", "error": "rate_limit",
                                          "last_assistant_message": "You've hit your weekly limit"}).encode(),
                            capture_output=True, timeout=120, creationflags=NO_WINDOW)
    said = result.stderr.decode("utf-8", "replace").splitlines()
    check("hook: run as settings.json says, it wakes a session that goes on all the same", result.returncode == 2
          and len(said) == 1 and said[0].startswith("claude-switch moved this machine to gw: ")
          and result.stdout == b"")
    # The Reset of claude.ai gives the week back before its time: a reading taken after the refusal that shows the
    # limits that stopped the account with room again ends it, and only the refusal of limits a reading showed. Its file
    # stays.
    hooked = usage_file(U, refused=True).read_bytes()
    change_reading(U, at=now() - 400000)
    run("list")
    check("hook: a reading that still shows the limit keeps the refusal", refusal_holds(U))
    Server.answers[("/api/oauth/usage", "U-token")] = (200, week(0, now() + 7 * DAY))
    write(usage_file(U, refused=True), dict(json.loads(hooked), at=now() + 60000))
    change_reading(U, at=now() - 400000)
    run("list")
    check("hook: a reading taken before the refusal keeps it", refusal_holds(U))
    write(usage_file(U, refused=True), {key: value for key, value in json.loads(hooked).items() if key != "limits"})
    change_reading(U, at=now() - 400000)
    run("list")
    check("hook: a refusal no reading showed stays its time", refusal_holds(U))
    usage_file(U, refused=True).write_bytes(hooked)
    change_reading(U, at=now() - 400000)
    run("list")
    check("hook: a Reset ends the refusal its limit caused", refused(U) and not refusal_holds(U))
    usage_file(U, refused=True).write_bytes(hooked)
    Server.answers[("/api/oauth/usage", "U-token")] = (200, week(100, now() + 2 * DAY))
    change_reading(U, weekly={"used": 100.0, "resets": now() + 2 * DAY})

    # A second session failed before that switch: it only has to send its request again.
    transcript = root / "transcript.jsonl"
    transcript.write_text(json.dumps({"type": "assistant", "isApiErrorMessage": True, "timestamp": datetime.datetime.fromtimestamp(
        failed / 1000 - 5, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")}) + "\n", encoding="utf-8")
    result = hook({"session_id": "s2", "error": "rate_limit", "last_assistant_message": "x",
                   "transcript_path": str(transcript)})
    since = "has moved this machine to gw since the request went out"
    check("a second session: woken", result.returncode == 2 and since in result.stderr)
    check("a second session: the new account isn't refused for it", not refused("key_gw") and env_token() == "G-secret")

    # A request under way at the switch, which failed after it: its limit is the one of the account it went out on.
    # Claude Code is writing the last line of the transcript.
    def stamp(at):
        moment = datetime.datetime.fromtimestamp(at / 1000, datetime.timezone.utc)
        return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")

    switched = int((store / ".switched").read_text(encoding="utf-8"))
    transcript.write_text("".join(json.dumps(line) + "\n" for line in (
        {"type": "api-request", "timestamp": stamp(switched - 400)},
        {"type": "assistant", "isApiErrorMessage": True, "timestamp": stamp(switched + 600)},
        {"type": "system", "timestamp": stamp(switched + 600)})) + '{"type":"assistant","isApiErr', encoding="utf-8")
    under_way = {"session_id": "s2b", "error": "rate_limit", "last_assistant_message": "x",
                 "transcript_path": str(transcript)}
    result = hook(under_way)
    check("a request under way at the switch: woken, the new account not refused for it", result.returncode == 2
          and not refused("key_gw") and since in result.stderr)
    # Its subagents' requests failed with it, and each runs the hook too: one wake for them all.
    result = hook(under_way)
    check("a request of the same session that went out before it was woken: not woken again", result.returncode == 0
          and result.stderr == "" and len((store / ".woken" / "s2b").read_text(encoding="utf-8").split()) == 1)
    # A transcript whose last API error is an hour old doesn't say when this one failed.
    transcript.write_text(json.dumps({"type": "assistant", "isApiErrorMessage": True, "timestamp": datetime.datetime.fromtimestamp(
        time.time() - 3600, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")}) + "\n" + json.dumps({"type": "user"})
                          + "\n", encoding="utf-8")
    Server.answers[("/key/info", "G-secret")] = (200, budget(25.5, now() + 10 * DAY))
    old_switch()
    result = hook({"session_id": "s2", "error": "unknown", "last_assistant_message": "Budget has been exceeded!",
                   "transcript_path": str(transcript)})
    check("an old error in the transcript: this failure still refuses", result.returncode == 2 and refused("key_gw"))
    usage_file("key_gw", refused=True).unlink()
    Server.answers[("/key/info", "G-secret")] = (200, budget(3.2, now() + 10 * DAY))

    # A limit met on an account that can't be read, its access token having run out, waits for the reset Claude Code
    # notes beside the error. A quarter of an hour sent the machine back to an account at its weekly limit on 2026-12-31,
    # by a reading 29 hours old that gave it room.
    def unread_limit(name, error=None, age=2000, **noted):
        """The refusal of ultra after the hook of a session whose request failed AGE ms ago with NOTED beside it."""
        for path in (store / ".usage").glob("*.refused.json"):
            path.unlink()
        by_hand("ultra")
        old_switch()
        change_reading(U, weekly={"used": 83.0, "resets": now() + 2 * DAY}, at=now() - 29 * 3600000)
        transcript.write_text("".join(json.dumps(line) + "\n" for line in (
            {"type": "api-request", "timestamp": stamp(now() - age - 1000)},
            {"type": "assistant", "isApiErrorMessage": True, "error": "rate_limit", "timestamp": stamp(now() - age),
             **noted})), encoding="utf-8")
        saved = Server.answers.pop(("/api/oauth/usage", "U-token"))
        if error is not None:
            Server.answers[("/api/oauth/usage", "U-token")] = error
        hook({"session_id": f"u{name}", "error": "rate_limit", "last_assistant_message": "You've hit your limit",
              "transcript_path": str(transcript)})
        run("watch")
        Server.answers[("/api/oauth/usage", "U-token")] = saved
        return read(usage_file(U, refused=True))

    readings = {path: path.read_bytes() for path in (store / ".usage").iterdir()}
    answer = Server.answers[("/api/oauth/usage", "U-token")]
    resets = (now() + 2 * DAY) // 1000
    found = unread_limit("week", quotaLimits={"resetsAt": resets, "rateLimitType": "seven_day"})
    check("a limit on an account that can't be read: it waits for the reset the error names",
          found["until"] == resets * 1000 and found.get("limits") == ["weekly"]
          and found["phrase"] == "reached its weekly limit" and not marked("ultra"))
    change_reading(U, errorAt=now() - 400000)
    Server.answers[("/api/oauth/usage", "U-token")] = (200, week(30, now() + 2 * DAY))
    run("list")
    check("a limit on an account that can't be read: a later reading with room ends the wait", not refusal_holds(U))
    found = unread_limit("hours", apiErrorParams={"rate_limit_info": {"resetsAt": resets, "rateLimitType": "five_hour"}})
    check("a limit on an account that can't be read: the 5 hours too", found["until"] == resets * 1000
          and found.get("limits") == ["window"] and found["phrase"] == "reached its 5-hour limit")
    found = unread_limit("model", quotaLimits={"resetsAt": resets, "rateLimitType": "seven_day_fable"})
    check("a limit on an account that can't be read: one of a model alone, under no name",
          found["until"] == resets * 1000 and "limits" not in found and found["phrase"] == "hit a usage limit")
    quarter = lambda refusal: now() + 13 * 60000 < refusal["until"] <= now() + 15 * 60000
    check("a limit on an account that can't be read, with no reset named: a quarter of an hour",
          quarter(unread_limit("none")))
    check("a limit on an account that can't be read, with a reset that passed: a quarter of an hour",
          quarter(unread_limit("passed", quotaLimits={"resetsAt": now() // 1000 - 60, "rateLimitType": "seven_day"})))
    check("a limit on an account that can't be read, named by an error an hour old: a quarter of an hour",
          quarter(unread_limit("old", age=3600000, quotaLimits={"resetsAt": resets, "rateLimitType": "seven_day"})))
    # An account that can be read says itself what it has left.
    found = unread_limit("read", (200, week(99, now() + 2 * DAY)), quotaLimits={"resetsAt": resets,
                                                                                "rateLimitType": "seven_day"})
    check("a limit on an account that reads with room: a quarter of an hour, as before", quarter(found))
    Server.answers[("/api/oauth/usage", "U-token")] = answer
    for path, content in readings.items():
        path.write_bytes(content)
    by_hand("gw")

    # A gateway's budget comes back as an unknown error.
    result = hook({"session_id": "s3", "error": "unknown", "last_assistant_message": "API Error: 500 something else"})
    check("unknown error: nothing", result.returncode == 0 and result.stderr == "" and not refused("key_gw"))
    Server.answers[("/key/info", "G-secret")] = (200, budget(25.5, now() + 10 * DAY))
    old_switch()
    # A session asks the key it had until Claude Code took in settings.json: see tests/test-auto.sh.
    result = hook({"session_id": "s3", "error": "unknown",
                   "last_assistant_message": "API Error: 422 Budget has been exceeded! Key=me Current cost: 25.5"},
                  CLAUDE_SWITCH_TAKE_IN_MS="")
    wrote = settings.stat().st_mtime_ns // 1000000
    check("a spent budget: refused until it resets", result.returncode == 2 and refused("key_gw")
          and read(usage_file("key_gw", refused=True))["until"] > now() + 9 * DAY)
    check("a spent budget: the next key", env_token() == "K-secret")
    check("a spent budget: woken once the session took in the next key",
          int((store / ".woken" / "s3").read_text(encoding="utf-8").split()[-1]) >= wrote + 1500)
    transcript.write_text("".join(json.dumps(line) + "\n" for line in (
        {"type": "api-request", "timestamp": stamp(wrote + 900)},
        {"type": "assistant", "isApiErrorMessage": True, "timestamp": stamp(wrote + 950)})), encoding="utf-8")
    result = hook({"session_id": "s3b", "error": "unknown", "last_assistant_message": "Budget has been exceeded!",
                   "transcript_path": str(transcript)}, CLAUDE_SWITCH_TAKE_IN_MS="")
    check("a request right after the switch, on the key left: woken, the next key not refused for it",
          result.returncode == 2 and not refused("key_api") and env_token() == "K-secret"
          and "has moved this machine to api since the request went out" in result.stderr)
    (state / "desktop").unlink(missing_ok=True)
    old_switch()
    result = hook({"session_id": "s4", "error": "billing_error", "last_assistant_message": "Credit balance is too low"},
                  FAKE_DESKTOP_SWITCH="3,0")
    check("no credit: refused", result.returncode == 2 and refused("key_api") and "api ran out of credit" in result.stderr)
    check("no credit: on to the plan with a window", live_access() == "A-token" and env_token() == "")
    check("no credit: Desktop follows without a question",
          calls() == f"switch acct-a|{ready.format('acct-a')}quit|switch acct-a|start|inside|")
    # Windows hands a program its standard handles, not the files Python writes to: what the helper said must be in the
    # log, not in what Claude reads.
    check("no credit: what the Desktop helper said is in the log only", result.stdout == ""
          and "desktop helper ran: switch acct-a" not in result.stderr
          and "desktop helper ran: switch acct-a" in (store / ".auto.log").read_text(encoding="utf-8"))
    kept_refusal = usage_file("key_api", refused=True).read_bytes()
    run("key", "renew", "api", stdin="K-secret\n")
    check("no credit: a new key ends the wait", not refused("key_api"))
    usage_file("key_api", refused=True).write_bytes(kept_refusal)

    # Nothing left: no wake, Claude Code waits for the reset itself.
    Server.answers[("/api/oauth/usage", "A-token")] = (200, week(100, now() + 3 * DAY, 10))
    old_switch()
    result = hook({"session_id": "s5", "error": "rate_limit", "last_assistant_message": "x"})
    check("nothing left: no wake", result.returncode == 0 and result.stderr == "")

    # A session every account refuses isn't woken more than 3 times in 10 minutes.
    shutil.rmtree(store / ".usage")
    Server.answers.update({("/api/oauth/usage", "A-token"): (200, week(60, now() + 3 * DAY, 10)),
                           ("/api/oauth/usage", "U-token"): (200, week(30, now() + 2 * DAY))})
    write(store / ".woken" / "s6", "".join(f"{now()}\n" for _ in range(3)))
    result = hook({"session_id": "s6", "error": "rate_limit", "last_assistant_message": "x"})
    check("3 wakes in 10 minutes: no fourth", result.returncode == 0 and result.stderr == "")

    # Not logged in: the session found no credential, so the API key never went out, as with a key Claude Code hasn't
    # approved or whose approval a session wrote over. It is approved again and the session woken, never refused.
    by_hand("api")
    data = read(config)
    data["customApiKeyResponses"] = {"approved": [], "rejected": ["K-secret"]}
    write(config, data)
    old_switch()
    result = hook({"session_id": "s10", "error": "authentication_failed",
                   "last_assistant_message": "Not logged in · Please run /login"})
    check("not logged in on an API key: woken", result.returncode == 2 and result.stderr.startswith(
        "claude-switch let Claude Code use the key api. The request that failed can go out again now"))
    check("not logged in on an API key: not refused, the machine stays on it",
          not refused("key_api") and env_token() == "K-secret")
    answers = read(config)["customApiKeyResponses"]
    check("not logged in on an API key: approved again", "K-secret" in answers["approved"] and "K-secret" not in answers["rejected"])
    # A gateway names the key it refused. One other than the active key failed before the session took in a switch: that
    # key is refused, the active account isn't.
    write(store / "key_spent.json", {"kind": "key", "name": "spent", "env": {
        "ANTHROPIC_AUTH_TOKEN": "S-secret-m2Kp", "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{PORT}/spent"}})
    spent = {"session_id": "s11", "error": "unknown", "last_assistant_message":
             "API Error: 422 Budget has been exceeded! Key=team (sk-...m2Kp) Current cost: 500.0, Max budget: 500.0"}
    old_switch()
    result = hook(spent)
    check("a budget another key spent: woken", result.returncode == 2 and result.stderr.startswith(
        "The request went out with a key this machine had left: claude-switch has it on api."))
    check("a budget another key spent: the active key isn't refused", not refused("key_api") and env_token() == "K-secret")
    check("a budget another key spent: that key is refused", refused("key_spent"))
    usage_file("key_spent", refused=True).unlink()
    by_hand("spent")
    old_switch()
    result = hook(dict(spent, session_id="s12"))
    check("a budget the active key spent: refused, the machine moves on",
          result.returncode == 2 and refused("key_spent") and env_token() != "S-secret-m2Kp")
    # On a claude.ai account, Not logged in is about its sign-in: refused as before.
    by_hand("a@example.com")
    old_switch()
    hook({"session_id": "s13", "error": "authentication_failed", "last_assistant_message": "Not logged in · Please run /login"})
    check("not logged in on a claude.ai account: refused", refused(A))
    for path in [store / "key_spent.json", usage_file("key_spent"), *(store / ".usage").glob("*.refused.json")]:
        path.unlink(missing_ok=True)
    by_hand("a@example.com")
    # A proxy key another tool wrote in settings.json, kept by no account, spent: kept first, then refused like any key,
    # so it doesn't hold the machine.
    data = read(settings)
    data.setdefault("env", {}).update(ANTHROPIC_AUTH_TOKEN="P-secret-wxyz",
                                      ANTHROPIC_BASE_URL=f"http://127.0.0.1:{PORT}/proxy")
    write(settings, data)
    old_switch()
    result = hook({"session_id": "s14", "error": "unknown", "last_assistant_message":
                   "API Error: 422 Budget has been exceeded! Key=team (sk-...wxyz) Current cost: 500.0, Max budget: 500.0"})
    kept = store / "key_127.0.0.1.json"
    check("an unkept proxy key: kept as an account",
          kept.is_file() and read(kept)["env"].get("ANTHROPIC_AUTH_TOKEN") == "P-secret-wxyz")
    check("an unkept proxy key: refused, the machine moves on, the session woken",
          result.returncode == 2 and refused("key_127.0.0.1") and env_token() != "P-secret-wxyz")
    for path in [kept, usage_file("key_127.0.0.1"), *(store / ".usage").glob("*.refused.json")]:
        path.unlink(missing_ok=True)
    by_hand("a@example.com")

    # An account Anthropic put on hold, or whose organization turned Claude Code off for subscriptions, takes no
    # request: the machine moves on, and comes back a day later at the earliest.
    for error in ("account_on_hold", "oauth_org_not_allowed"):
        old_switch()
        result = hook({"session_id": f"s15-{error}", "error": error, "last_assistant_message": "x"})
        check(f"hook, {error}: the account refused for a day, the machine moves on, the session woken",
              result.returncode == 2 and not marked("a@example.com") and refused(A)
              and read(usage_file(A, refused=True))["reason"] == error
              and read(usage_file(A, refused=True))["until"] > now() + DAY - 60000)
        for path in (store / ".usage").glob("*.refused.json"):
            path.unlink()
        by_hand("a@example.com")

    # The sign-in ended while the machine was on it. Claude Code empties both tokens as Anthropic refuses to renew them,
    # before it runs the hook, and ~/.claude.json goes on naming the account.
    def sign_in_ends():
        data = read(credentials)
        data["claudeAiOauth"].update(accessToken="", refreshToken="", expiresAt=0)
        write(credentials, data)

    signed_in = (store / f"{A}.json").read_bytes()
    sign_in_ends()
    old_switch()
    (state / "notify").unlink(missing_ok=True)
    result = hook({"session_id": "s16", "error": "authentication_failed",
                   "last_assistant_message": "Login expired · Please run /login"})
    check("an ended sign-in: the machine moves on, the session woken", result.returncode == 2
          and (live_access() or env_token()) and not marked("a@example.com") and re.match(
              r"claude-switch moved this machine to .*: a@example\.com is signed out\. The request that failed",
              result.stderr) is not None)
    check("an ended sign-in: the account is signed out, with no wait of an hour",
          "dead" in read(store / f"{A}.json") and not refused(A))
    check("an ended sign-in: said on the desktop, once",
          log("notify").count("Claude account a@example.com is signed out") == 1)
    result = run("a@example.com")
    check("an ended sign-in: no switch goes back to it", result.returncode != 0
          and "claude-switch: a@example.com was signed out, nothing changed" in result.stderr)
    (store / f"{A}.json").write_bytes(signed_in)
    by_hand("a@example.com")
    sign_in_ends()
    (store / ".auto").unlink()
    listed = run("list")
    check("an ended sign-in: the list marks it, signed out, and says how to sign in again",
          any(re.match(r"\* a@example\.com .* signed out +signed out$", line) for line in rows(listed))
          and "a@example.com is signed out. Sign in again: claude-switch login a@example.com" in out(listed))
    result = run("login", "a@example.com", FAKE_EMAIL="a@example.com", FAKE_TOKEN="A2", FAKE_ACCOUNT="acct-a",
                 FAKE_ORG="org-a-0000")
    check("an ended sign-in: a new one of the account in use is the login at once", result.returncode == 0
          and live_access() == "A2-access" and marked("a@example.com") and "dead" not in read(store / f"{A}.json"))
    # Signed out with /logout, which takes the login out whole: nobody is signed in, and no account's sign-in ended.
    kept_login = credentials.read_bytes()
    credentials.write_text("{}\n", encoding="utf-8")
    listed = run("list")
    check("after /logout: no account in use, none signed out", not any(line.startswith("*") for line in rows(listed))
          and "dead" not in read(store / f"{A}.json"))
    credentials.write_bytes(kept_login)
    for path in (store / ".usage").glob("*.refused.json"):
        path.unlink()
    by_hand("ultra")
    (store / f"{A}.json").write_bytes(signed_in)
    by_hand("a@example.com")

    # The order the kinds of account rank in.
    check("auto order: Ultra, then keys, then the other plans at first",
          "in this order: Ultra subscriptions, then API and gateway keys, then Max and the other plans." in out(
              run("auto", "order")))
    run("auto", "order", "ultra")
    check("auto order ultra: to Ultra at once", marked("ultra"))
    result = run("auto", "order", "max")
    check("auto order max: kept, the others after",
          (store / ".auto-order").read_text(encoding="utf-8").strip() == "max ultra key")
    check("auto order max: says it",
          "order now: Max and the other plans, then Ultra subscriptions, then API and gateway keys." in out(result))
    check("auto order max: to the plan with a window at once", marked("a@example.com"))
    check("auto: says the order", "It ranks the accounts in this order: Max and the other plans, then" in out(run("auto")))
    run("auto", "order", "api", "ultra")
    check("auto order api: a key", (store / ".auto-order").read_text(encoding="utf-8").strip() == "key ultra max")
    result = run("auto", "order", "pro")
    check("auto order: an unknown kind is refused", result.returncode != 0
          and "pro is not a kind of account: ultra, max or key." in out(result)
          and (store / ".auto-order").read_text(encoding="utf-8").strip() == "key ultra max")
    result = run("auto", "order", "max", "max")
    check("auto order: a kind twice is refused", result.returncode != 0 and "max is twice in the order." in out(result))
    run("auto", "order", "ultra", "key", "max")

    # An order of your own, kept by the names of the account files, as UTF-8 with LF line ends on Windows too, which
    # list follows and automatic switching goes by at once. Then the 5-hour limit, counted only once it's on.
    result = run("order", "a@example.com", "api")
    saved = (store / ".order").read_bytes() if (store / ".order").exists() else b""
    check("order NAME...: kept by the names of the account files, the others after them in the order they had",
          saved == f"{A}.json\nkey_api.json\n{U}.json\nkey_gw.json\n".encode("utf-8"))
    check("order NAME...: to the first with room in your order at once", marked("a@example.com")
          and "Automatic switching takes the first account with room in your order now: a@example.com, then api, then "
          "ultra, then gw." in result.stdout)
    check("list: in your order", [line[2:].split()[0] for line in rows(run("list"))[1:5]]
          == ["a@example.com", "api", "ultra", "gw"])
    check("order: says your order is the one", "in your order: a@example.com, then api, then ultra, then gw."
          in out(run("order")))
    Server.answers[("/api/oauth/usage", "A-token")] = (200, week(60, now() + 3 * DAY, 100))
    stale(A)
    result = run("watch")
    check("5-hour limit off: the machine stays", marked("a@example.com") and result.stdout == "")
    result = run("auto", "5-hour", "on")
    check("auto 5-hour on: the flag, and to the next in your order at once, and why", (store / ".auto-5-hour").exists()
          and marked("api") and "Switched to api: a@example.com reached its 5-hour limit, until " in result.stdout)
    check("list: a 5-hour limit used up, and until when", any(
        line.startswith("  a@example.com ") and " 5-hour limit until " in line for line in rows(run("list"))))
    # With the 5-hour limit counted too, a switch typed by hand turns automatic switching off. On again, it goes by the
    # 5-hour windows, and back to the first in your order once its 5 hours are back. A hold from before the limit
    # counted goes too.
    result = run("ultra")
    check("5-hour limit on: a switch by hand turns automatic switching off, and says so", marked("ultra")
          and not (store / ".auto").exists() and not (store / ".hold").exists()
          and off.format("ultra") in result.stdout.splitlines())
    (store / ".auto").touch()
    Server.answers[("/api/oauth/usage", "A-token")] = (200, week(60, now() + 3 * DAY, 10))
    stale(A)
    write(store / ".hold", f"{U}.json\n")
    run("watch")
    check("5-hour limit on: back to the first in your order once its 5 hours are back, a hold from before let go",
          marked("a@example.com") and not (store / ".hold").exists())
    result = run("auto", "5-hour", "off")
    check("auto 5-hour off: the flag goes, and back to the first in your order",
          not (store / ".auto-5-hour").exists() and "Only the weekly limit counts now." in result.stdout
          and marked("a@example.com"))
    Server.answers[("/api/oauth/usage", "A-token")] = (200, week(60, now() + 3 * DAY, 10))
    stale(A)
    result = run("order", "a@example.com", "a@example.com")
    check("order: an account twice is refused", result.returncode != 0
          and "a@example.com is twice in the order." in out(result))
    result = run("rename", "gw", "order")
    check("order is no name", result.returncode != 0 and "order is a command of this script" in out(result))
    # An account added later comes last, and delete takes it out of your order again.
    run("key", "add", "gw9", "--base-url", f"http://127.0.0.1:{PORT}/gw9", stdin="G9-secret\n")
    run("order", "a@example.com", "api")
    named = (store / ".order").read_text(encoding="utf-8").split() if (store / ".order").exists() else []
    run("delete", "gw9")
    check("delete: out of your order", named[-1:] == ["key_gw9.json"] and marked("a@example.com")
          and "key_gw9.json" not in (store / ".order").read_text(encoding="utf-8").split())
    result = run("auto", "order", "ultra", "key", "max")
    check("auto order KIND: your order goes, and the kinds rank again at once",
          not (store / ".order").exists() and marked("ultra")
          and "Automatic switching ranks the accounts by kind again" in result.stdout)
    # usage.py reads an order of your own as UTF-8, as claude-switch writes it, whatever the code page of Windows: a
    # key named past ASCII is kept in a file named so.
    cafe = store / "key_café.json"
    write(cafe, {"kind": "key", "name": "café", "env": {"ANTHROPIC_API_KEY": "C-secret"}})
    (store / ".order").write_bytes("key_café.json\n".encode("utf-8"))
    first = subprocess.run([sys.executable, "-I", str(share / "usage.py"), "order", "--saved", str(store / ".order"),
                            *map(str, sorted(store.glob("*.json")))], env=env, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120).stdout.splitlines()[:1]
    check("usage order: an order of your own that names a file past ASCII", first == [str(cafe)])
    cafe.unlink()
    (store / ".order").unlink()

    # A session of Claude Desktop meets the limit: the machine moves on, Desktop keeps its account, and the session
    # isn't woken, since only a restart of Desktop, which would end it, gives it another login.
    subprocess.run([sys.executable, "-I", str(share / "usage.py"), "refuse", str(store / "key_api.json"), "billing_error"],
                   env=env, capture_output=True, timeout=120)
    Server.answers[("/api/oauth/usage", "U-token")] = (200, week(100, now() + 2 * DAY))
    old_switch()
    (state / "desktop").unlink(missing_ok=True)
    (state / "notify").unlink(missing_ok=True)
    result = hook({"session_id": "s8", "error": "rate_limit", "last_assistant_message": "x"},
                  FAKE_DESKTOP_SWITCH="6", FAKE_DESKTOP_INSIDE="0")
    check("a session of Desktop: the machine moves on", marked("a@example.com"))
    check("a session of Desktop: Desktop left alone", calls() == "switch acct-a|inside|")
    check("a session of Desktop: not woken", result.returncode == 0 and result.stderr == ""
          and "it is not woken" in (store / ".auto.log").read_text(encoding="utf-8"))
    check("a session of Desktop: the notification says Desktop follows",
          "Claude Desktop follows within 5 minutes, once none of its sessions is working." in log("notify"))
    # The watch runs outside Desktop and brings it along, once none of its Code sessions is in the middle of a turn:
    # where only Desktop runs, every limit is met inside it, and it stayed on the account at its limit until someone
    # closed it.
    def desktop_session(status):
        write(sessions / f"{os.getpid()}.json", {"pid": os.getpid(), "procStart": started_at_here(), "status": status,
                                                 "kind": "interactive", "entrypoint": "claude-desktop"})

    def watch_desktop(**extra):
        """What the watch asks of the Desktop helper."""
        for name in ("desktop", "notify"):
            (state / name).unlink(missing_ok=True)
        run("watch", **extra)
        return calls()

    # On Windows desktop.py says first whether its sign-in would take.
    restarted = f"switch acct-a|{'ready acct-a|' if WINDOWS else ''}quit|switch acct-a|start|"
    desktop_session("busy")
    check("Desktop left behind: it waits for a session of Desktop in the middle of a turn", watch_desktop() == "")
    desktop_session("idle")
    check("Desktop left behind: the next watch restarts it on the account of the machine",
          watch_desktop(FAKE_DESKTOP_SWITCH="3,0") == restarted
          and "Claude Desktop follows to a@example.com" in log("notify") and marked("a@example.com"))
    check("Desktop left behind: once", watch_desktop() == "")
    # A restart ends its sessions, and none has to be open for the next try.
    (sessions / f"{os.getpid()}.json").unlink()
    (store / ".desktop-left").touch()
    check("Desktop left behind: with no session open too", watch_desktop(FAKE_DESKTOP_SWITCH="3,5") == restarted
          and "Claude Desktop is not on a@example.com" in log("notify"))
    count = len(Server.requests)
    check("no session open, and Desktop where it belongs: the watch does nothing",
          watch_desktop() == "" and len(Server.requests) == count)
    desktop_session("idle")
    # Closed and switched by hand meanwhile: there is nothing to say.
    (store / ".desktop-left").touch()
    check("Desktop left behind: already where it belongs, nothing said",
          watch_desktop() == "switch acct-a|" and log("notify") == "" and not (store / ".desktop-left").exists())
    # One that can't follow then either is said, and not restarted every 5 minutes.
    (store / ".desktop-left").touch()
    check("Desktop left behind: it doesn't close, said", watch_desktop(FAKE_DESKTOP_SWITCH="3", FAKE_DESKTOP_QUIT="1")
          == restarted.split("quit|")[0] + "quit|" and "Claude Desktop is not on a@example.com Close it and run "
          "claude-switch a@example.com to bring it along." in log("notify"))
    check("Desktop left behind: tried once", watch_desktop() == "")
    # A switch typed in a session of Desktop turns automatic switching off, and leaves Desktop to whoever typed it.
    by_hand("ultra")
    run("a@example.com", FAKE_DESKTOP_SWITCH="6")
    check("a switch by hand in a session of Desktop: nothing left for the watch",
          marked("a@example.com") and not (store / ".desktop-left").exists())
    (store / ".auto").touch()
    # A key has no claude.ai account for Desktop to follow to: it waits for one.
    write(store / "key_other.json", {"kind": "key", "name": "other", "env": {"ANTHROPIC_API_KEY": "O-secret"}})
    (store / ".desktop-left").touch()
    by_hand("other")
    (store / ".order").write_text("key_other.json\n", encoding="utf-8")
    check("Desktop left behind: nothing to follow to on a key", watch_desktop() == "" and marked("other")
          and (store / ".desktop-left").exists())
    (store / ".order").unlink()
    (store / ".desktop-left").unlink()
    by_hand("a@example.com")
    (store / "key_other.json").unlink()
    open_session()

    # Adding with automatic switching on: the new account ranks with the others at once, and between two accounts of
    # the same kind the one the machine is on stays until it runs out. The kinds are chosen, which rank the new one too.
    run("order", "--by-kind")
    usage_file(U, refused=True).unlink(missing_ok=True)
    Server.answers[("/api/oauth/usage", "U-token")] = (200, week(30, now() + 2 * DAY))
    stale(U)
    run("watch")
    check("adding: on the Ultra first", marked("ultra"))
    Server.answers[("/api/oauth/usage", "U2-access")] = (200, week(10, now() + DAY))
    count = len(Server.requests)
    (state / "desktop").unlink(missing_ok=True)
    result = run("login", FAKE_EMAIL="u2@example.com", FAKE_TOKEN="U2", FAKE_ACCOUNT="acct-u2", FAKE_ORG="org-u2-0000")
    check("adding: the new account is read at once", result.returncode == 0 and requests_since(count, "U2-access"))
    check("adding: says the machine stays", "Added u2@example.com. Automatic switching ranks it with the others:"
          in result.stdout and "It stays on ultra, the best account with room." in result.stdout)
    check("a tie: the Ultra in use stays before one whose week resets sooner", marked("ultra") and log("desktop") == "")
    Server.answers[("/api/oauth/usage", "U-token")] = (200, week(100, now() + 2 * DAY))
    stale(U)
    run("watch")
    check("a tie: the next Ultra once the one in use runs out", marked("u2@example.com"))
    Server.answers[("/api/oauth/usage", "U-token")] = (200, week(5, now() + DAY // 2))
    week_passed(U)
    result = run("watch")
    check("a tie: the Ultra in use stays, though another resets sooner", marked("u2@example.com") and out(result) == "")

    # An account added with --switch is used at once, and nothing holds it there, not even the account a switch by hand
    # held before: the next check moves the machine on when another account comes first.
    held_before("a@example.com", f"{A}.json")
    check("adding with --switch: a hold before", (store / ".hold").exists())
    Server.answers[("/key/info", "G3-secret")] = (200, budget(1.0, now() + 10 * DAY))
    result = run("key", "add", "gw3", "--base-url", f"http://127.0.0.1:{PORT}/gw3", "--switch", stdin="G3-secret\n")
    check("adding with --switch: on the new key at once", env_token() == "G3-secret"
          and "Kept the gateway key gw3." in result.stdout)
    check("adding with --switch: nothing holds it, nor the account held before", not (store / ".hold").exists())
    check("adding with --switch: says the next check may move on",
          "at its next check it goes to the best account with room, which may be another one." in result.stdout)
    # Neither Ultra is the one in use: the one whose week resets first goes first.
    result = run("watch")
    check("adding with --switch: the next check moves on to the best", marked("ultra") and env_token() == ""
          and "Switched to ultra: " in result.stdout)
    # Added without a switch while an account is held, as an earlier claude-switch held it: it stays held.
    held_before("a@example.com", f"{A}.json")
    result = run("key", "add", "gw4", "--base-url", f"http://127.0.0.1:{PORT}/gw4", stdin="G4-secret\n")
    check("adding while an account is held: it stays", marked("a@example.com")
          and "It stays on a@example.com, chosen by hand, until it runs out." in result.stdout)

    # Remote Control after a switch to another claude.ai account. On Windows the stand-in sessions run in consoles of
    # their own with no window, each showing its prompt: usage.py reads the line of the cursor there and types the keys.
    def put(path, data):
        """DATA in PATH, written aside and renamed over it, so a record is never read half written."""
        temporary = path.with_name(f"{path.name}.test.tmp")
        temporary.write_text(json.dumps(data), encoding="utf-8")
        for _ in range(100):
            try:
                os.replace(temporary, path)
                return
            except PermissionError:
                time.sleep(0.05)
        os.replace(temporary, path)

    def update(path, **fields):
        put(path, dict(read(path), **fields))

    def start_session(name, status="idle", typed="", entrypoint="cli", bridge=True, stuck=False, deaf=False,
                      console=True, asks="", stubborn=False, quoting=False, back_as=None, menu=0):
        """A stand-in session of a terminal in a console of its own with no window, or with no console at all, and the
        path of its record. BACK_AS is the bridgeSessionId it records once Remote Control is back."""
        options = ["--status", status, "--entrypoint", entrypoint, *(["--typed", typed] if typed else []),
                   *([] if bridge else ["--no-bridge"]), *(["--stuck"] if stuck else []), *(["--deaf"] if deaf else []),
                   *([] if console else ["--no-console"]), *(["--asks", asks] if asks else []),
                   *(["--stubborn"] if stubborn else []), *(["--quoting"] if quoting else []),
                   *(["--bridge", back_as] if back_as else []), *(["--menu", str(menu)] if menu else [])]
        process = subprocess.Popen([sys.executable, "-I", str(HERE / "fake-session.py"), str(sessions), name,
                                    str(state / f"keys-{name}"), *options], env=env, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   creationflags=NO_WINDOW if console else subprocess.DETACHED_PROCESS)
        fixtures.append(process)
        record = sessions / f"{process.pid}.json"
        for _ in range(300):
            if record.exists():
                break
            time.sleep(0.1)
        return record

    def keys_of(name):
        path = state / f"keys-{name}"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    def remote(*arguments, **extra):
        """usage.py remote, run as claude-switch runs it."""
        return subprocess.run([sys.executable, "-I", str(share / "usage.py"), "remote", *arguments],
                              env=dict(env, **extra), capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=120, creationflags=NO_WINDOW)

    keybindings = claude_dir / "keybindings.json"
    message = claude_dir / "skills" / "after-switch" / "SKILL.md"
    bound = {"ctrl+x ctrl+q": "command:remote-control", "ctrl+x ctrl+r": "command:after-switch"}
    if WINDOWS:
        # BACK well above a step of the restore, which presses keys in several sessions one after the other and can
        # take 3 seconds under the load of mutants.py -j 4: a try at each step must not pass for tries BACK apart. WAIT
        # leaves room for three tries that far apart.
        timing = {"CLAUDE_SWITCH_REMOTE_DROP": "3", "CLAUDE_SWITCH_REMOTE_BACK": "6", "CLAUDE_SWITCH_REMOTE_WAIT": "35",
                  "CLAUDE_SWITCH_REMOTE_SETTLE": "1", "CLAUDE_SWITCH_REMOTE_OFF": "1"}
        # monitoring waits at its prompt while a command of its own runs in the background, a Monitor say: Claude Code
        # records shell then, not idle.
        records = {name: start_session(name, **options) for name, options in (
            ("idle", {}), ("busy", {"status": "busy"}), ("typing", {"typed": "fix the tests"}),
            ("elsewhere", {"entrypoint": "claude-desktop"}), ("without", {"bridge": False}), ("keeps", {}),
            ("stuck", {"stuck": True}), ("noconsole", {"console": False}), ("deaf", {"deaf": True}),
            ("working", {"bridge": False, "status": "busy"}),
            ("nowhere", {"bridge": False, "entrypoint": "claude-desktop"}),
            ("unread", {"bridge": False, "console": False}), ("monitoring", {"status": "shell"}),
            ("unmoved", {"status": "shell", "deaf": True}),
            # Busy with a turn, where Claude Code runs /remote-control at once and the turn goes on: a turn of 16
            # minutes kept Remote Control off after the switch of 2026-12-07, until the 15 minutes restore waited ran
            # out.
            ("grinding", {"status": "busy", "stuck": True}), ("asking", {"status": "waiting"}))}
        # A permission prompt has the keys until it's answered.
        update(records["asking"], waitingFor="permission prompt")
        check("remote, Windows: the stand-in sessions run", all(path.exists() for path in records.values()))
        # Started as console() in usage.py starts it, with no console of its own to leave.
        x, _, line = subprocess.run([sys.executable, "-I", str(share / "usage.py"), "remote", "console",
                                     str(read(records["idle"])["pid"]), "line"], env=env, capture_output=True,
                                    text=True, encoding="utf-8", errors="replace", timeout=60,
                                    creationflags=subprocess.DETACHED_PROCESS).stdout.partition("\t")
        check("remote console: the line of the cursor, read in the console of a session",
              x == "2" and line.startswith(chr(0x276F) + chr(0xA0)) and not line[2:].strip())
        screen = subprocess.run([sys.executable, "-I", str(share / "usage.py"), "remote", "console",
                                 str(read(records["typing"])["pid"]), "screen"], env=env, capture_output=True,
                                text=True, encoding="utf-8", errors="replace", timeout=60,
                                creationflags=subprocess.DETACHED_PROCESS).stdout.splitlines()
        check("remote console: the lines the console of a session shows, as many as its window has",
              len(screen) > 1 and screen[0] == chr(0x276F) + chr(0xA0) + "fix the tests"
              and not any(text.strip() for text in screen[1:]))
        keybindings.write_text(json.dumps({"bindings": [{"context": "Chat", "bindings": {"ctrl+e": "chat:externalEditor"}}]}),
                               encoding="utf-8")
        # The switches above wrote /after-switch already.
        message.unlink(missing_ok=True)
        Server.writes.clear()
        result = remote("save", **timing)
        saved = read(store / ".remote.json")["sessions"] if (store / ".remote.json").exists() else []
        # The record of the session of this run, which the watch needed, is there too: busy, with no console.
        ours = [entry for entry in saved if entry.get("pid") != os.getpid()]
        check("remote save: every running session", result.returncode == 0
              and sorted(entry["name"] for entry in ours) == sorted(records))
        check("remote save: which of them have Remote Control on", sorted(
            entry["name"] for entry in ours if not entry["remote"]) == ["nowhere", "unread", "without", "working"])
        panes = {entry["name"]: entry["pane"] for entry in saved}
        check("remote save: a session of a terminal has its console, one of Desktop none",
              panes.get("idle") == "console" and "elsewhere" in panes and panes["elsewhere"] is None)
        check("remote save: both keys bound beside the bindings of the user",
              read(keybindings).get("bindings")
              == [{"context": "Chat", "bindings": {"ctrl+e": "chat:externalEditor", **bound}}])
        check("remote save: keybindings.json written as UTF-8 with LF line ends", b"\r" not in keybindings.read_bytes()
              and keybindings.read_bytes().endswith(b"}\n"))
        written = message.read_bytes() if message.exists() else b""
        check("remote save: writes /after-switch, a skill Claude doesn't run on its own",
              b"\ndisable-model-invocation: true\n" in written and b"send that reply again in full" in written)
        check("remote save: /after-switch written as UTF-8 with LF line ends",
              written.startswith(b"---\n") and b"\r" not in written)
        message.write_text("my own words\n", encoding="utf-8")
        result = remote("held", **timing)
        check("remote held: Remote Control a switch would take for good, outside a terminal or its console unread",
              result.returncode == 0 and sorted(result.stdout.split()) == ["elsewhere", "noconsole"])
        # Claude Code drops Remote Control within seconds of the switch, but in a session that keeps it.
        for name in ("idle", "busy", "typing", "elsewhere", "stuck", "noconsole", "deaf", "monitoring", "unmoved",
                     "grinding", "asking"):
            update(records[name], bridgeSessionId=None)
        # Another switch before they're back: the sessions that wait stay as they were, a session with Remote Control
        # on starts again.
        remote("save", **timing)
        waiting = {entry["name"]: entry for entry in read(store / ".remote.json")["sessions"]}
        check("remote save: a session still waiting from a switch before stays as it was",
              {name: entry for name, entry in waiting.items() if name != "keeps"}
              == {entry["name"]: entry for entry in saved if entry["name"] != "keeps"})
        check("remote save: an /after-switch the user changed stays as it is",
              message.read_text(encoding="utf-8") == "my own words\n")
        restore = subprocess.Popen([sys.executable, "-I", str(share / "usage.py"), "remote", "restore"],
                                   env=dict(env, **timing), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                   encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
        time.sleep(2.5)
        check("remote restore: one at a time", remote("restore", **timing).returncode == 1)
        # The permission prompt waits until the restore pressed the key in the others and went past it once more, which
        # it does in a step of its own, saved at its end, however slow the machine is. Then it's answered, and the
        # session goes on with its turn.
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline and not all(
                any(entry["key"] == "\x11" for entry in keys_of(name)) for name in ("idle", "typing")):
            time.sleep(0.1)

        def saved_at():
            try:
                return (store / ".remote.json").stat().st_mtime_ns
            except OSError:
                return None
        mark = saved_at()
        while time.monotonic() < deadline and saved_at() == mark:
            time.sleep(0.1)
        update(records["asking"], status="busy", waitingFor=None)
        said, _ = restore.communicate(timeout=120)
        outcomes = dict(reversed(entry.split("\t")) for entry in said.splitlines())
        check("remote restore: back where the key was pressed and took, with text typed at the prompt or not",
              all(outcomes.get(name) == "back" for name in ("idle", "busy", "typing", "deaf")))
        check("remote restore: back where the session waits at its prompt while a command of its own runs",
              outcomes.get("monitoring") == "back" and outcomes.get("unmoved") == "back")
        check("remote restore: lost where nothing can press it, or it didn't take",
              all(outcomes.get(name) == "lost" for name in ("elsewhere", "stuck", "noconsole")))
        check("remote restore: told where /after-switch took in a session without Remote Control",
              outcomes.get("without") == "told")
        check("remote restore: nothing said of a session that kept it, one in use, or one /after-switch never reached",
              not {"keeps", "working", "nowhere", "unread"} & set(outcomes))
        check("remote restore: a session of Desktop is said first", said.splitlines()[:1] == ["lost\telsewhere"])
        typed = {name: "".join(entry["key"] for entry in keys_of(name)) for name in records}
        check("remote restore: Ctrl+X Ctrl+Q at the prompt of each console, with text typed or not, then Ctrl+X Ctrl+R",
              all(typed[name] == "\x18\x11\x18\x12" for name in ("idle", "typing")))
        check("remote restore: Ctrl+X Ctrl+Q in a busy session, its turn going on, and no /after-switch there",
              outcomes.get("busy") == "back" and typed["busy"] == "\x18\x11"
              and [entry["status"] for entry in keys_of("busy")] == ["busy", "busy"])
        check("remote restore: in a busy session where the key didn't take, the key again, never text and Enter",
              outcomes.get("grinding") == "lost" and typed["grinding"] == "\x18\x11" * 3
              and {entry["status"] for entry in keys_of("grinding")} == {"busy"})
        check("remote restore: nothing while a permission prompt waits, the key once it's answered",
              outcomes.get("asking") == "back" and typed["asking"] == "\x18\x11"
              and [entry["status"] for entry in keys_of("asking")] == ["busy", "busy"])
        check("remote restore: no rename of a session that wasn't given a name", Server.writes == [])
        check("remote restore: both keys where a command of the session runs in the background",
              typed["monitoring"] == "\x18\x11\x18\x12")
        check("remote restore: /after-switch again where it didn't take there, 3 times in all",
              typed["unmoved"] == "\x18\x11" + "\x18\x12" * 3)
        check("remote restore: /remote-control typed at the empty prompt when the key didn't take, 3 tries in all",
              typed["stuck"] == "\x18\x11" + "/remote-control\r" * 2)
        check("remote restore: /after-switch in a session without Remote Control too", typed["without"] == "\x18\x12")
        check("remote restore: /after-switch again where it didn't take, 3 times in all",
              typed["deaf"] == "\x18\x11" + "\x18\x12" * 3)
        check("remote restore: nothing in a session in use", typed["working"] == "")
        check("remote restore: nothing where there's no console to press it in, or it can't be read",
              not any(typed[name] for name in ("elsewhere", "keeps", "noconsole", "nowhere", "unread")))
        check("remote restore: no key in a session that waits on a dialog",
              all(entry["status"] != "waiting" for name in records for entry in keys_of(name)))
        check("remote restore: text typed, Enter and /after-switch only at a prompt",
              all(entry["status"] in ("idle", "shell") for name in records for entry in keys_of(name)
                  if entry["key"] not in ("\x18", "\x11")))
        stuck, deaf, busy = keys_of("stuck"), keys_of("deaf"), keys_of("busy")
        check("remote restore: the second key of a chord a moment after Ctrl+X, Enter a moment after the text, so "
              "neither reads as a paste",
              all(len(keys_of(name)) == 4 and keys_of(name)[1]["at"] - keys_of(name)[0]["at"] >= 0.25
                  and keys_of(name)[3]["at"] - keys_of(name)[2]["at"] >= 0.25 for name in ("idle", "typing"))
              and len(busy) == 2 and busy[1]["at"] - busy[0]["at"] >= 0.25
              and len(stuck) == 34 and stuck[1]["at"] - stuck[0]["at"] >= 0.25
              and all(stuck[at]["at"] - stuck[at - 1]["at"] >= 0.4 for at in (17, 33)))
        check("remote restore: the next try once the last had time to take",
              len(stuck) == 34 and all(stuck[at]["at"] - stuck[at - 1]["at"] >= 5.5 for at in (2, 18)))
        check("remote restore: the next /after-switch once the last had time to take",
              len(deaf) == 8 and all(deaf[at]["at"] - deaf[at - 2]["at"] >= 5.5 for at in (5, 7)))
        check("remote restore: nothing left", not (store / ".remote.json").exists())
        result = remote("held", **timing)
        check("remote held: none once those sessions have it off", result.returncode == 1 and result.stdout == "")
        for process in fixtures:
            process.kill()
            process.wait()
        fixtures.clear()
        for path in records.values():
            path.unlink(missing_ok=True)

        # Without its key: a keybindings.json Claude Code can't read, or one marked read-only, which Windows can't
        # replace, stays as it is with nothing left beside it, and has neither key. A key of the user's in the way
        # leaves the other key. Without its key /remote-control is typed at an empty prompt, never over a draft, and
        # /after-switch goes nowhere.
        message.unlink()
        records = {kind: start_session(kind, **options) for kind, options in (("empty", {}),
                                                                              ("draft", {"typed": "fix the tests"}))}

        def round_of(text, read_only=False, restore=True, **changes):
            """Saves with TEXT in keybindings.json, then with RESTORE restores once the sessions dropped Remote Control:
            the exit of the save, the file after it and what lies beside it, the outcomes, and the keys each session
            got."""
            for path in records.values():
                update(path, bridgeSessionId="session_old")
            keybindings.write_text(text, encoding="utf-8")
            if read_only:
                keybindings.chmod(stat.S_IREAD)
            result = remote("save", **timing)
            saved = keybindings.read_text(encoding="utf-8")
            beside = list(claude_dir.glob("keybindings.json.*"))
            keybindings.chmod(stat.S_IREAD | stat.S_IWRITE)
            if not restore:
                (store / ".remote.json").unlink(missing_ok=True)
                return result.returncode, saved, beside, {}, {}
            for path in records.values():
                update(path, bridgeSessionId=None)
            before = {kind: len(keys_of(kind)) for kind in records}
            # Twice the 6 seconds that were too few once, with nine of these suites at the same time.
            said = remote("restore", **{**timing, "CLAUDE_SWITCH_REMOTE_WAIT": "12", **changes}).stdout
            outcomes = dict(reversed(entry.split("\t")) for entry in said.splitlines())
            return result.returncode, saved, beside, outcomes, {kind: keys_of(kind)[before[kind]:] for kind in records}

        def keys_in(got):
            return "".join(entry["key"] for entry in got)

        returned, saved, beside, outcomes, got = round_of("{ not json")
        check("remote save: a keybindings.json that isn't JSON left as it is, with nothing beside it",
              returned == 0 and saved == "{ not json" and not beside)
        check("remote save: no /after-switch without its key", not message.exists())
        check("remote restore: without the key, /remote-control typed at an empty prompt",
              outcomes.get("empty") == "back" and keys_in(got["empty"]) == "/remote-control\r")
        check("remote restore: without the key, nothing over text typed at the prompt",
              outcomes.get("draft") == "lost" and got["draft"] == [])
        returned, saved, beside, _, _ = round_of(json.dumps({"bindings": []}), read_only=True, restore=False)
        check("remote save: a keybindings.json marked read-only left as it is, with nothing beside it",
              returned == 0 and saved == json.dumps({"bindings": []}) and not beside)
        check("remote save: no /after-switch when its key can't be written", not message.exists())

        theirs = {"context": "Select", "bindings": {"ctrl+q": "select:cancel"}}
        # A longer wait once Remote Control is back, which the next step alone doesn't give.
        returned, saved, beside, outcomes, got = round_of(json.dumps({"bindings": [theirs]}),
                                                          CLAUDE_SWITCH_REMOTE_SETTLE="4")
        check("remote save: with Ctrl+Q the user's, the key of /after-switch alone", json.loads(saved)["bindings"]
              == [theirs, {"context": "Chat", "bindings": {"ctrl+x ctrl+r": "command:after-switch"}}])
        check("remote save: /after-switch written with its key", message.exists())
        empty = got["empty"]
        check("remote restore: /remote-control typed at an empty prompt, then /after-switch by its key",
              outcomes.get("empty") == "back" and keys_in(empty) == "/remote-control\r\x18\x12")
        check("remote restore: /after-switch a few seconds after Remote Control is back",
              len(empty) == 18 and empty[16]["at"] - empty[15]["at"] >= 3.9)
        check("remote restore: without the key of /remote-control, nothing over text typed",
              outcomes.get("draft") == "lost" and got["draft"] == [])

        # /after-switch stays from the round before.
        theirs = {"context": "Chat", "bindings": {"ctrl+x ctrl+r": None}}
        returned, saved, beside, outcomes, got = round_of(json.dumps({"bindings": [theirs]}))
        check("remote save: with Ctrl+X Ctrl+R the user's, the key of /remote-control alone",
              json.loads(saved)["bindings"]
              == [{"context": "Chat", "bindings": {"ctrl+x ctrl+r": None, "ctrl+x ctrl+q": "command:remote-control"}}])
        check("remote restore: no /after-switch when its key is the user's",
              all(outcomes.get(kind) == "back" and keys_in(got[kind]) == "\x18\x11" for kind in records))
        for process in fixtures:
            process.kill()
            process.wait()
        fixtures.clear()
        for path in records.values():
            path.unlink(missing_ok=True)
        keybindings.unlink()
        message.unlink(missing_ok=True)

        # Claude Code keeps Remote Control on for 10 seconds after it dropped it, and /remote-control opens its dialog
        # until then, which the session waits on. The key goes once it's off, counted from the drop, and a dialog the
        # key opened anyway is closed with Escape in the console of the session, as its Continue does, for one more try
        # as long after. One Escape a try at most, never into another dialog, nor at a prompt where the words of the
        # dialog only show. Ctrl+X Ctrl+R is the user's here, so no /after-switch follows.
        keybindings.write_text(json.dumps({"bindings": [{"context": "Chat", "bindings": {"ctrl+x ctrl+r": None}}]}),
                               encoding="utf-8")
        records = {name: start_session(name, **options) for name, options in (
            ("early", {}), ("late", {}), ("enrolling", {"asks": "  Sign in to enroll this device for Remote Control."}),
            ("quoting", {"stuck": True, "quoting": True}), ("stubborn", {"stubborn": True}))}
        remote("save", **timing)
        timings = {**timing, "CLAUDE_SWITCH_REMOTE_OFF": "7", "CLAUDE_SWITCH_REMOTE_BACK": "6",
                   "CLAUDE_SWITCH_REMOTE_DROP": "10", "CLAUDE_SWITCH_REMOTE_WAIT": "40"}
        later = subprocess.Popen([sys.executable, "-I", str(share / "usage.py"), "remote", "restore"],
                                 env=dict(env, **timings), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                 encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
        # Long enough after the switch that a wait counted from it would end before the one counted from the drop.
        time.sleep(4.5)
        dropped = time.time()
        for name, off in (("early", 5.2), ("late", 13), ("stubborn", 3600)):
            (state / f"keys-{name}.off").write_text(str(dropped + off), encoding="utf-8")
        for path in records.values():
            update(path, bridgeSessionId=None)
        said, _ = later.communicate(timeout=180)
        outcomes = dict(reversed(entry.split("\t")) for entry in said.splitlines())
        typed = {name: "".join(entry["key"] for entry in keys_of(name)) for name in records}
        early, late = keys_of("early"), keys_of("late")
        check("remote restore: the key once Claude Code turned Remote Control off, where it takes the first time",
              outcomes.get("early") == "back" and typed["early"] == "\x18\x11")
        check("remote restore: the key that long after the drop, not after the switch",
              bool(early) and early[0]["at"] - dropped >= 6.9)
        check("remote restore: a dialog of Remote Control the key opened closed with Escape in its console, then "
              "/remote-control typed", outcomes.get("late") == "back" and typed["late"] == "\x18\x11\x1b/remote-control\r")
        check("remote restore: the next try as long after Escape as after the drop",
              len(late) == 19 and late[3]["at"] - late[2]["at"] >= 6.9)
        check("remote restore: no Escape into another dialog the key opened",
              outcomes.get("enrolling") == "lost" and typed["enrolling"] == "\x18\x11")
        check("remote restore: no Escape at a prompt where the words of the dialog only show",
              outcomes.get("quoting") == "lost" and typed["quoting"].startswith("\x18\x11")
              and "\x1b" not in typed["quoting"])
        check("remote restore: one Escape a try where the dialog stays",
              outcomes.get("stubborn") == "lost" and typed["stubborn"] == "\x18\x11\x1b")
        for process in fixtures:
            process.kill()
            process.wait()
        fixtures.clear()
        for path in records.values():
            path.unlink(missing_ok=True)

        # The menu Claude Code opens in a terminal at a limit that resets more than 24 hours later: what wakes the
        # session waits behind it. Enter goes on its Stop and wait, then /after-switch, and no key on another row: the
        # user is there.
        users = keybindings.read_bytes()
        keybindings.write_text(json.dumps({"bindings": [{"context": "Chat", "bindings": bound}]}), encoding="utf-8")
        write(message, "---\ndescription: test\n---\n\nCarry on.\n")
        records = {name: start_session(name, status="waiting", bridge=False, menu=row)
                   for name, row in (("at-the-menu", 1), ("on-another-row", 3))}
        transcripts = []
        for number, record in enumerate(records.values()):
            ident = f"cccccccc-0000-4000-8000-00000000000{number}"
            update(record, sessionId=ident, waitingFor="dialog open")
            transcripts.append(claude_dir / "projects" / "-work" / f"{ident}.jsonl")
            write(transcripts[-1], json.dumps({
                "type": "assistant", "timestamp": "2026-12-12T00:00:01Z", "isApiErrorMessage": True,
                "error": "rate_limit", "message": {"content": [{"type": "text", "text": "You have hit your limit"}]}})
                + "\n")
            remote("woken", f"--session={ident}")
        remote("restore", **dict(timing, CLAUDE_SWITCH_REMOTE_BACK="2", CLAUDE_SWITCH_REMOTE_WAIT="10"))
        typed = {name: "".join(entry["key"] for entry in keys_of(name)) for name in records}
        check("remote restore: the menu of a limit left with Enter on Stop and wait, then /after-switch",
              typed["at-the-menu"] == "\r\x18\x12")
        check("remote restore: the menu on another row stays, no key goes there", typed["on-another-row"] == "")
        for process in fixtures:
            process.kill()
            process.wait()
        fixtures.clear()
        for path in (*records.values(), *transcripts, message):
            path.unlink(missing_ok=True)
        keybindings.write_bytes(users)

        # A session given a name, with --name or /rename: after a switch Claude Code takes its conversation for one of
        # another sign-in and names Remote Control itself, so the session of Remote Control is renamed once it's back,
        # through the endpoint Claude Code renames a session with, with the login of the account the machine is on. The
        # name never goes after /remote-control: since Claude Code 2.1.347 what follows it is sent to Claude as a
        # message, which starts a turn. Claude Code keeps no organization in that login on Windows: the one of the
        # account in ~/.claude.json goes. Ctrl+X Ctrl+R is still the user's here.
        kept = {path: path.read_bytes() for path in (credentials, config)}
        write(credentials, {"claudeAiOauth": {"accessToken": "R-token", "refreshToken": "R-refresh",
                                              "expiresAt": now() + 3600000}})
        data = read(config)
        data["oauthAccount"] = dict(data.get("oauthAccount") or {}, organizationUuid="org-live")
        write(config, data)
        Server.writes.clear()
        Server.retired.add("roaming")
        records = {name: start_session(name, **options) for name, options in (
            ("titled", {}), ("drafting", {"typed": "fix the tests"}), ("hurrying", {"status": "busy"}),
            ("garbled @home", {}),
            # The id of the session of Remote Control goes in the path of the rename.
            ("crooked", {"status": "busy", "back_as": "session_new/../../v1/x"}),
            ("unnamed", {"status": "busy"}), ("roaming", {"status": "busy"}), ("\U0001d400stral", {}))}
        for name, path in records.items():
            if name != "unnamed":
                update(path, nameSource="user")
        remote("save", **timing)
        for path in records.values():
            update(path, bridgeSessionId=None)
        said = remote("restore", **timing).stdout
        outcomes = dict(reversed(entry.split("\t")) for entry in said.splitlines())
        typed = {name: "".join(entry["key"] for entry in keys_of(name)) for name in records}
        renamed = [(entry["method"], entry["path"], entry["title"]) for entry in Server.writes]
        check("remote restore: the key, then a rename once back, at an empty prompt",
              outcomes.get("titled") == "back" and typed["titled"] == "\x18\x11"
              and ("PATCH", "/v1/sessions/session_new", "titled") in renamed)
        check("remote restore: the key, then a rename once back, where text is typed at the prompt",
              outcomes.get("drafting") == "back" and typed["drafting"] == "\x18\x11"
              and ("PATCH", "/v1/sessions/session_new", "drafting") in renamed)
        check("remote restore: the key, then a rename once back, in a busy session",
              outcomes.get("hurrying") == "back" and typed["hurrying"] == "\x18\x11"
              and ("PATCH", "/v1/sessions/session_new", "hurrying") in renamed)
        check("remote restore: the key, then a rename, whatever the name holds",
              outcomes.get("garbled @home") == "back" and typed["garbled @home"] == "\x18\x11"
              and ("PATCH", "/v1/sessions/session_new", "garbled @home") in renamed)
        check("remote restore: the key, then a rename, where the name holds a letter past U+FFFF",
              outcomes.get("\U0001d400stral") == "back" and typed["\U0001d400stral"] == "\x18\x11"
              and ("PATCH", "/v1/sessions/session_new", "\U0001d400stral") in renamed)
        check("remote restore: renamed on /v1/code/sessions where /v1/sessions is retired",
              outcomes.get("roaming") == "back"
              and [(method, path) for method, path, title in renamed if title == "roaming"]
              == [("PATCH", "/v1/sessions/session_new"), ("PUT", "/v1/code/sessions/cse_new")])
        check("remote restore: no rename of a session not given a name, nor where the id isn't one of a session",
              outcomes.get("unnamed") == "back" and outcomes.get("crooked") == "back"
              and sorted(title for _, _, title in renamed)
              == sorted(["drafting", "garbled @home", "hurrying", "roaming", "roaming", "titled", "\U0001d400stral"]))
        check("remote restore: renamed with the login of the account the machine is on, in the organization of its "
              "account", renamed != [] and all(entry["headers"].get("authorization") == "Bearer R-token"
                                                and entry["headers"].get("anthropic-version") == "2023-06-01"
                                                for entry in Server.writes)
              and all(entry["headers"].get("x-organization-uuid") == "org-live"
                      and entry["headers"].get("anthropic-beta") == "ccr-byoc-2025-07-29"
                      for entry in Server.writes if entry["method"] == "PATCH"))

        # No access token of claude.ai on the machine, signed out say: nothing to rename with.
        write(credentials, {"claudeAiOauth": {"refreshToken": "R-refresh"}})
        Server.writes.clear()
        update(records["hurrying"], bridgeSessionId="session_old")
        remote("save", **timing)
        update(records["hurrying"], bridgeSessionId=None)
        said = remote("restore", **timing).stdout
        outcomes = dict(reversed(entry.split("\t")) for entry in said.splitlines())
        check("remote restore: no rename without an access token of claude.ai on the machine",
              outcomes.get("hurrying") == "back" and Server.writes == [])
        for process in fixtures:
            process.kill()
            process.wait()
        fixtures.clear()
        for path in records.values():
            path.unlink(missing_ok=True)
        for path, content in kept.items():
            path.write_bytes(content)
        Server.retired.clear()

        # A permission prompt or a question waits on you, as long as you're away maybe: no key goes meanwhile, and the
        # wait for the session to take the key starts again once it's answered. A dialog of its own, one the key opened
        # too early say, holds the wait no longer than the wait.
        records = {name: start_session(name, status="waiting") for name in ("pondering", "lingering")}
        update(records["pondering"], waitingFor="permission prompt")
        update(records["lingering"], waitingFor="dialog open")
        remote("save", **timing)
        for path in records.values():
            update(path, bridgeSessionId=None)
        later = subprocess.Popen([sys.executable, "-I", str(share / "usage.py"), "remote", "restore"],
                                 env=dict(env, **{**timing, "CLAUDE_SWITCH_REMOTE_WAIT": "4"}), stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                                 creationflags=NO_WINDOW)
        time.sleep(7)
        update(records["pondering"], status="busy", waitingFor=None)
        update(records["lingering"], status="idle", waitingFor=None)
        said, _ = later.communicate(timeout=120)
        outcomes = dict(reversed(entry.split("\t")) for entry in said.splitlines())
        typed = {name: "".join(entry["key"] for entry in keys_of(name)) for name in records}
        check("remote restore: no key while a permission prompt waits past the wait, the key once it's answered",
              outcomes.get("pondering") == "back" and typed["pondering"] == "\x18\x11"
              and [entry["status"] for entry in keys_of("pondering")] == ["busy", "busy"])
        check("remote restore: a dialog of the session's own holds the wait no longer than the wait",
              outcomes.get("lingering") == "lost" and typed["lingering"] == "")
        for process in fixtures:
            process.kill()
            process.wait()
        fixtures.clear()
        for path in records.values():
            path.unlink(missing_ok=True)
        keybindings.unlink()
        message.unlink(missing_ok=True)

    # A switch remembers the running sessions, and which have Remote Control on, and claude-switch remote, started
    # apart, presses Ctrl+X Ctrl+Q there, which it binds to /remote-control, once Claude Code dropped it and the session
    # waits idle at its prompt, then Ctrl+X Ctrl+R, which it binds to /after-switch. No root service here.
    timing = {"CLAUDE_SWITCH_REMOTE_DROP": "10", "CLAUDE_SWITCH_REMOTE_BACK": "10", "CLAUDE_SWITCH_REMOTE_WAIT": "20",
              "CLAUDE_SWITCH_REMOTE_SETTLE": "1", "CLAUDE_SWITCH_REMOTE_OFF": "1"}
    if WINDOWS:
        rc_record = start_session("rc-session")

        def typed_keys():
            return "".join(entry["key"] for entry in keys_of("rc-session"))
    else:
        fake_tmux = state / "tmux"
        fake_tmux.mkdir()
        shutil.copy2(HERE.parent.parent / "tests" / "fake-tmux.py", bin_ / "tmux")
        (bin_ / "tmux").chmod(0o755)
        sleeper = subprocess.Popen(["sleep", "300"])
        fixtures.append(sleeper)
        rc_record = sessions / f"{sleeper.pid}.json"
        put(rc_record, {"pid": sleeper.pid, "procStart": pathlib.Path(f"/proc/{sleeper.pid}/stat").read_text()
                        .rpartition(")")[2].split()[19], "kind": "interactive", "status": "idle", "name": "rc-session",
                        "bridgeSessionId": "session_old", "tmux": "claude-rc:@1.%1"})
        put(fake_tmux / "panes.json", {"%1": {"pane_pid": sleeper.pid, "x": 2, "y": 40, "mode": "0",
                                              "line": chr(0x276F) + chr(0xA0), "record": str(rc_record),
                                              "reconnects": True}})
        timing["FAKE_TMUX"] = str(fake_tmux)

        def typed_keys():
            calls = [json.loads(entry)["args"] for entry in (fake_tmux / "log").read_text().splitlines()] \
                if (fake_tmux / "log").exists() else []
            keys = {"Enter": "\r", "C-x": "\x18", "C-q": "\x11", "C-r": "\x12"}
            return "".join(keys.get(args[-1], args[-1]) for args in calls if args[0] == "send-keys")
    (state / "notify").unlink(missing_ok=True)
    result = run("ultra", **timing)
    saved = read(store / ".remote.json")["sessions"] if (store / ".remote.json").exists() else []
    check("remote: the session with Remote Control is remembered at the switch",
          "Switched to ultra." in result.stdout and any(entry.get("name") == "rc-session" for entry in saved))
    try:
        listed = subprocess.run([sys.executable, "-I", str(SCRIPT), "list"], env=dict(env, **timing), cwd=home,
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20)
        free = listed.returncode == 0 and "Waiting" not in listed.stderr
    except subprocess.TimeoutExpired:
        free = False
    check("remote: the store isn't held while it waits", free)
    # Claude Code drops Remote Control within seconds of the switch.
    update(rc_record, bridgeSessionId=None)
    for _ in range(300):
        if "Remote Control is back" in log("notify"):
            break
        time.sleep(0.2)
    check("remote: the key bound to /remote-control", keybindings.exists() and any(
        block.get("context") == "Chat" and block.get("bindings", {}).get("ctrl+x ctrl+q") == "command:remote-control"
        for block in read(keybindings).get("bindings", [])))
    check("remote: the key bound to /after-switch, and /after-switch written", keybindings.exists() and any(
        block.get("context") == "Chat" and block.get("bindings", {}).get("ctrl+x ctrl+r") == "command:after-switch"
        for block in read(keybindings).get("bindings", [])) and message.exists()
        and "\ndisable-model-invocation: true\n" in message.read_text(encoding="utf-8"))
    check("remote: Ctrl+X, then Ctrl+Q, in its terminal, then Ctrl+X Ctrl+R", typed_keys() == "\x18\x11\x18\x12")
    check("remote: says it's back, and under which account",
          "Remote Control is back In 1 session, under ultra: open it on claude.ai or in the Claude app signed in to it."
          in log("notify"))
    check("remote: done with the session", not (store / ".remote.json").exists())
    result = run("rename", "ultra", "remote")
    check("remote is no name", result.returncode != 0 and "remote is a command of this script" in out(result))
    for process in fixtures:
        process.kill()
        process.wait()
    fixtures.clear()
    rc_record.unlink(missing_ok=True)
    # A session with no terminal to type in, one of Claude Desktop on Windows, is named at once.
    if WINDOWS:
        rc_record = start_session("desktop-session", entrypoint="claude-desktop")
    else:
        sleeper = subprocess.Popen(["sleep", "300"])
        fixtures.append(sleeper)
        rc_record = sessions / f"{sleeper.pid}.json"
        put(rc_record, {"pid": sleeper.pid, "procStart": pathlib.Path(f"/proc/{sleeper.pid}/stat").read_text()
                        .rpartition(")")[2].split()[19], "kind": "interactive", "status": "idle",
                        "name": "desktop-session", "bridgeSessionId": "session_old"})
    (state / "notify").unlink(missing_ok=True)
    run("a@example.com", **timing)
    update(rc_record, bridgeSessionId=None)
    for _ in range(300):
        if "Remote Control is off" in log("notify"):
            break
        time.sleep(0.2)
    check("remote: names the session it can't bring back, and says what to do",
          "Remote Control is off in desktop-session Run /remote-control in the session to bring it back on this "
          "account." in log("notify"))
    for process in fixtures:
        process.kill()
        process.wait()
    fixtures.clear()
    rc_record.unlink(missing_ok=True)

    # A session with Remote Control on that nothing can reach, one of Claude Desktop on Windows and one outside tmux
    # without the root service elsewhere: going to a better claude.ai account waits for it while the account in use has
    # room. A switch typed by hand, one a limit forces and one to a key go.
    def plain_session(name):
        if WINDOWS:
            return start_session(name, entrypoint="claude-desktop")
        sleeper = subprocess.Popen(["sleep", "300"])
        fixtures.append(sleeper)
        record = sessions / f"{sleeper.pid}.json"
        put(record, {"pid": sleeper.pid, "procStart": pathlib.Path(f"/proc/{sleeper.pid}/stat").read_text()
                     .rpartition(")")[2].split()[19], "kind": "interactive", "status": "idle", "name": name,
                     "bridgeSessionId": "session_plain"})
        return record

    def end_plain_session(record):
        for process in fixtures:
            process.kill()
            process.wait()
        fixtures.clear()
        record.unlink(missing_ok=True)

    def stale_all():
        for reading in (store / ".usage").glob("*.json"):
            if not reading.name.endswith(".refused.json"):
                stale(reading.stem)

    for path in (store / ".usage").glob("*.refused.json"):
        path.unlink()
    (store / ".hold").unlink(missing_ok=True)
    Server.answers.update({("/api/oauth/usage", "A-token"): (200, week(60, now() + 3 * DAY, 10)),
                           ("/api/oauth/usage", "U-token"): (200, week(30, now() + 2 * DAY)),
                           ("/api/oauth/usage", "U2-access"): (200, week(10, now() + DAY))})
    stale_all()
    run("a@example.com")
    plain = plain_session("plain-terminal")
    (state / "notify").unlink(missing_ok=True)
    result = run("auto", "on")
    check("out of reach:a better account waits", marked("a@example.com") and (
        "It stays on a@example.com while Remote Control is on in plain-terminal, where a switch would take it for "
        "good.") in result.stdout.splitlines())
    watched = out(run("watch")) + out(run("watch"))
    check("out of reach:the watch waits too, quietly", marked("a@example.com") and watched == "")
    check("out of reach:said once a day", log("notify").count(
        "It stays on a@example.com Remote Control is on in plain-terminal, where claude-switch can't bring it "
        "back") == 1)
    check("out of reach:auto says what it waits for",
          "It waits to go there while Remote Control is on in plain-terminal, where a switch would take it for good."
          in run("auto").stdout.splitlines())
    # With the 5-hour limit counted, the better account goes all the same: the machine goes back to an account once its
    # 5 hours are back, even when Remote Control goes with it.
    write(store / ".auto-5-hour", "")
    result = run("watch")
    check("out of reach, the 5-hour limit counted: the better account goes all the same",
          not marked("a@example.com") and re.search(r"^Switched to ", result.stdout, re.MULTILINE) is not None)
    (store / ".auto-5-hour").unlink()
    by_hand("a@example.com")
    end_plain_session(plain)
    result = run("watch")
    check("out of reach:once the session ends, the better account", not marked("a@example.com")
          and re.search(r"^Switched to ", result.stdout, re.MULTILINE) is not None)
    plain = plain_session("plain-terminal-2")
    run("a@example.com")
    check("out of reach:a switch typed by hand goes", marked("a@example.com"))
    (store / ".auto").touch()
    old_switch()
    result = hook({"session_id": "s9", "error": "rate_limit", "last_assistant_message": "You have hit your limit"})
    check("out of reach:a switch the limit forces goes", result.returncode == 2 and not marked("a@example.com"))
    # A key leaves the login, and Remote Control with it, as they are: going to one doesn't wait.
    for path in (store / ".usage").glob("*.refused.json"):
        path.unlink()
    by_hand("a@example.com")
    Server.answers.update({("/api/oauth/usage", "U-token"): (200, week(100, now() + 2 * DAY)),
                           ("/api/oauth/usage", "U2-access"): (200, week(100, now() + DAY)),
                           ("/key/info", "G-secret"): (200, budget(3.2, now() + 10 * DAY))})
    stale_all()
    result = run("watch")
    check("out of reach:going to a key doesn't wait", not marked("a@example.com")
          and re.search(r"^Switched to gw[0-9]*: ", result.stdout, re.MULTILINE) is not None)
    end_plain_session(plain)

    def snapshot():
        """The files of the accounts, their readings and what automatic switching keeps, to put back as they were."""
        return {path: path.read_bytes() for path in kept_files() if path.is_file()}

    def kept_files():
        return [credentials, config, settings, *store.glob("*.json"), *(store / ".usage").glob("*.json"),
                *(store / name for name in (".hold", ".auto", ".auto-order", ".auto-5-hour", ".order", ".switched",
                                            ".notified"))]

    def put_back(saved):
        for path in kept_files():
            if path not in saved:
                path.unlink(missing_ok=True)
        for path, content in saved.items():
            path.write_bytes(content)

    def claude_runs():
        """What claude was asked to do so far, one entry a run, as the stand-in claude logs it."""
        return [json.loads(line) for line in log("calls").splitlines() if line.strip()]

    saved = snapshot()
    # An account signed in again comes back among those automatic switching takes at once, as one added does: here an
    # Ultra was signed out while the machine stayed on the Max.
    by_hand("a@example.com")
    data = read(store / f"{U}.json")
    data["dead"] = "07/12/2026"
    write(store / f"{U}.json", data)
    # A reading that says full is read again only once it's old: the one before this login is.
    Server.answers[("/api/oauth/usage", "U3-access")] = (200, week(20, now() + 2 * DAY))
    stale(U)
    result = run("login", FAKE_EMAIL="u@example.com", FAKE_TOKEN="U3", FAKE_ACCOUNT="acct-u", FAKE_ORG="org-u-0000")
    check("a login renewed: ranked with the others at once", result.returncode == 0 and "ultra was already here, its "
          "login is renewed. Automatic switching ranks it with the others:" in result.stdout)
    check("a login renewed: the machine goes to it when it comes first",
          marked("ultra") and "Switched to ultra: " in result.stdout)

    # The login the machine is on renews itself in the sessions that run on it, and the refresh leaves it to them. Where
    # none runs on it, as where only Claude Desktop runs, which keeps a sign-in of its own, its access token runs out,
    # and what its account has left can't be read anymore: on 2026-12-07 automatic switching kept a machine on an
    # account at its limit that way, with a reading 12 days old. So automatic switching renews it before it reads, with
    # claude plugin list on the live login itself, as a session that starts does. claude auth status, which it ran until
    # 2026-12-31, renews no login once the migrations are done: the machine went back to an account at its limit.
    run("auto", "order", "max")
    by_hand("a@example.com")

    def live_expiry(expires):
        """The access token of the live login good until EXPIRES, or with no end said when None."""
        data = read(credentials)
        data["claudeAiOauth"].pop("expiresAt", None)
        if expires is not None:
            data["claudeAiOauth"]["expiresAt"] = expires
        write(credentials, data)

    live_expiry(now() - 60000)
    renewed = f"acc-{int((state / 'count').read_text()) + 1 if (state / 'count').exists() else 1}"
    Server.answers[("/api/oauth/usage", renewed)] = (200, week(100, now() + 3 * DAY, 10))
    stale(A)
    before = len(claude_runs())
    result = run("auto", "on", ANTHROPIC_API_KEY="leak", CLAUDECODE="1")
    made = claude_runs()[before:]
    check("the login in use ran out: auto on renews it first, with claude plugin list on the live login itself",
          [entry["args"] for entry in made] == [["plugin", "list"]] and made[0]["config"] == ""
          and pathlib.Path(made[0]["cwd"]) == home)
    check("the login in use ran out: nothing of the calling session or of an API key goes to claude",
          bool(made) and made[0]["apiKey"] == "" and not made[0]["session"] and made[0]["noUpdate"] == "1")
    check("the login in use ran out: the renewed login goes to its account",
          read(store / f"{A}.json")["login"]["claudeAiOauth"]["accessToken"] == renewed)
    check("the login in use ran out: read with it, the machine leaves the account at its limit",
          not marked("a@example.com") and "a@example.com: refreshed, access token good for " in result.stdout
          and re.search(r"^Switched to .+: a@example\.com reached its weekly limit", result.stdout, re.MULTILINE)
          is not None)
    # With room again: the machine stays on it while its login has time left.
    Server.answers[("/api/oauth/usage", renewed)] = (200, week(60, now() + 3 * DAY, 10))
    stale(A)
    by_hand("a@example.com")
    open_session()
    live_expiry(now() + 10 * 60000)
    before = len(claude_runs())
    run("watch")
    check("the login in use has time left: not renewed", len(claude_runs()) == before and marked("a@example.com"))
    live_expiry(now() + 2 * 60000)
    before = len(claude_runs())
    result = run("watch")
    check("the login in use has less than 5 minutes left: renewed before the read, said only once renewed",
          [entry["args"] for entry in claude_runs()[before:]] == [["plugin", "list"]]
          and "refreshed" not in out(result) and marked("a@example.com"))
    # A gateway key in use leaves the login beside it as it is.
    by_hand("gw")
    live_expiry(now() - 60000)
    before = len(claude_runs())
    run("auto")
    check("a gateway key in use: the login beside it isn't renewed", len(claude_runs()) == before)
    by_hand("a@example.com")
    live_expiry(None)
    before = len(claude_runs())
    run("auto")
    check("a login that says no end: not renewed", len(claude_runs()) == before)
    live_expiry(now() - 60000)
    before = len(claude_runs())
    result = run("auto")
    check("auto: the login in use renewed before it says the best account",
          [entry["args"] for entry in claude_runs()[before:]] == [["plugin", "list"]]
          and "a@example.com: refreshed, access token good for " in result.stdout)
    # The list the shortcut opens, list and list --json --refresh show what the account has left now, not what it had
    # before its access token ran out: on 2026-12-31 the list gave 17% to an account at its limit.
    def renewed_next():
        """The access token the next renewal gives, whose week is read at 88%."""
        token = f"acc-{int((state / 'count').read_text()) + 1}"
        Server.answers[("/api/oauth/usage", token)] = (200, week(88, now() + 3 * DAY, 10))
        return token

    for name, command in (("list", ["list"]), ("the prompt", None), ("list --json --refresh",
                                                                     ["list", "--json", "--refresh"])):
        live_expiry(now() - 3600000)
        stale(A)
        token = renewed_next()
        before = len(claude_runs())
        shown = run(*command).stdout if command else subprocess.run(
            [sys.executable, "-I", str(prompt), str(SCRIPT)], env=env, cwd=home, input="", capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=300).stdout
        told = "12% left until " if command and "--json" in command else "12% until "
        check(f"{name}: the login in use renewed first, so it shows what the account has left now",
              [entry["args"] for entry in claude_runs()[before:]] == [["plugin", "list"]] and told in shown
              and "refreshed" not in shown
              and read(store / f"{A}.json")["login"]["claudeAiOauth"]["accessToken"] == token)
    before = len(claude_runs())
    run("list")
    check("list: a login in use with time left isn't renewed", len(claude_runs()) == before)
    # One that can't be written back would be used up all the same: claude asks for the new one first.
    live_expiry(now() - 60000)
    credentials.chmod(stat.S_IREAD)
    before = len(claude_runs())
    result = run("list")
    credentials.chmod(stat.S_IREAD | stat.S_IWRITE)
    check("a login that can't be written back isn't renewed",
          len(claude_runs()) == before and "a@example.com: its login wasn't renewed this time" in out(result))
    # Not renewed, offline say: said, and an old reading shows the time it's from, never as if it were read now.
    result = run("watch", FAKE_MODE="offline")
    check("the login in use can't be renewed: the watch says so",
          "a@example.com: its login wasn't renewed this time, what it has left can't be read until it is" in out(result))
    change_reading(A, at=now() - 30 * 3600000)
    shown = next((line for line in rows(run("list", FAKE_MODE="offline")) if line.startswith("* a@example.com ")), "")
    check("list: a reading more than an hour old shows the time it's from",
          re.search(r" 12% until [A-Z][a-z]{2} [0-9]{2}:[0-9]{2}, read [0-9]{2}/[0-9]{2} [0-9]{2}:[0-9]{2}$", shown) is not None)
    change_reading(A, at=now() - 30 * 60000)
    shown = next((line for line in rows(run("list", FAKE_MODE="offline")) if line.startswith("* a@example.com ")), "")
    check("list: a reading of the last hour shows as it is",
          re.search(r" 12% until [A-Z][a-z]{2} [0-9]{2}:[0-9]{2}$", shown) is not None)
    # So the next watch reads it again.
    renewed_next()
    run("list")
    # Refused: claude empties the tokens. The account is marked signed out, said with the command that signs it in
    # again, and automatic switching goes on to another account.
    live_expiry(now() - 60000)
    # What the checks of an ended sign-in above had it say today already.
    for said in (state / "notify", store / ".notified"):
        said.unlink(missing_ok=True)
    result = run("watch", FAKE_MODE="dead")
    check("the login in use refused: its account marked signed out, said with the command",
          "dead" in read(store / f"{A}.json")
          and "a@example.com: the login was refused, sign in again: claude-switch login a@example.com" in result.stdout
          and "Claude account a@example.com is signed out Sign in again: claude-switch login a@example.com"
          in log("notify"))
    check("the login in use refused: the machine goes on to another account", not marked("a@example.com"))
    # A claude that keeps the login elsewhere takes it out of the file: nobody refused it.
    data = read(store / f"{A}.json")
    data.pop("dead", None)
    write(store / f"{A}.json", data)
    by_hand("a@example.com")
    live_expiry(now() - 60000)
    result = run("watch", FAKE_MODE="moved")
    check("the login in use gone from the file: not marked signed out",
          "dead" not in read(store / f"{A}.json") and "refused" not in out(result))
    put_back(saved)

    # A long-lived token: what it has left comes from the headers the Anthropic API answers a request for no output
    # with, a switch to it makes it the login, and going to a better one waits while any session has Remote Control on,
    # which can't run on it, a session claude-switch could bring Remote Control back in after a switch between claude.ai
    # accounts too.
    saved = snapshot()
    for path in (store / ".usage").glob("*.refused.json"):
        path.unlink()
    for name in (".hold", ".auto-5-hour", ".auto-order", ".remote.json"):
        (store / name).unlink(missing_ok=True)
    write(store / ".auto", "")
    by_hand("a@example.com")

    def roomy(stem, percent):
        """The claude.ai account STEM has used PERCENT of its week, whatever token its login holds now."""
        tokens = {read(store / f"{stem}.json")["login"]["claudeAiOauth"]["accessToken"]}
        if stem == A:
            tokens.add(live_access())
        for each in tokens:
            Server.answers[("/api/oauth/usage", each)] = (200, week(percent, now() + 3 * DAY))
        if usage_file(stem).exists():
            stale(stem)

    roomy(A, 60)
    roomy(U, 30)
    TOKEN = "sk-ant-oat01-T1-secret"
    write(store / "key_tok.json", {"kind": "key", "name": "tok", "env": {"CLAUDE_CODE_OAUTH_TOKEN": TOKEN}})
    Server.heads[("/v1/messages", TOKEN)] = (200, unified(0.2, now() + 2 * DAY))
    write(store / ".order", f"key_tok.json\n{A}.json\n{U}.json\n")
    result = run("list")
    check("token: listed with what its subscription has left, read from the headers of the Anthropic API",
          any(re.match(r"^  tok +long-lived token +token +[0-9/]{10} +80% until ", line) for line in rows(result)))
    reachable = start_session("reachable") if WINDOWS else plain_session("reachable")
    open_session()
    result = run("auto")
    check("token: the best account, but it waits while a session has Remote Control on, even one it could bring back",
          "The best account with room now is tok." in result.stdout.splitlines()
          and "It waits to go there while Remote Control is on in reachable, where a switch would take it for good."
          in result.stdout.splitlines())
    run("watch")
    check("token: the watch stays meanwhile", marked("a@example.com") and live_access() != TOKEN)
    end_plain_session(reachable)
    desktop = log("desktop")
    result = run("watch")
    login = read(credentials)["claudeAiOauth"]
    check("token: once no session has Remote Control on, the machine goes to it, as the login",
          marked("tok") and login.get("accessToken") == TOKEN and login.get("refreshToken") is None
          and TOKEN not in settings.read_text(encoding="utf-8")
          and re.search(r"^Switched to tok: ", result.stdout, re.MULTILINE) is not None)
    check("token: nothing to bring Remote Control back there, where it can't run, and Desktop left as it is",
          not (store / ".remote.json").exists() and log("desktop") == desktop)
    check("token: no token printed", TOKEN not in out(result) + log("notify"))
    Server.heads[("/v1/messages", TOKEN)] = (429, unified(1.0, now() + 2 * DAY, "rejected"))
    old_switch()
    result = hook({"session_id": "t1", "error": "rate_limit", "last_assistant_message": "You have hit your limit"})
    check("token: a limit a session meets on it moves the machine on, the login of the next account in its place",
          result.returncode == 2 and marked("a@example.com") and refused("key_tok")
          and read(credentials)["claudeAiOauth"].get("refreshToken"))

    # As the backup of a claude.ai account, the login of the same subscription: it comes right after that account, takes
    # its place while that account can't sign in, and a limit either one meets holds for both.
    usage_file("key_tok", refused=True).unlink(missing_ok=True)
    Server.heads[("/v1/messages", TOKEN)] = (200, unified(0.2, now() + 2 * DAY))
    stale("key_tok")
    (store / ".order").unlink()
    result = run("backup", "tok", "--of", "a@example.com")
    check("backup: kept, and said", "tok backs up a@example.com now: it comes right after it, and takes its place when "
          "its sign-in ends." in result.stdout.splitlines())
    names = [line[2:].split()[0] for line in rows(run("list"))[1:] if len(line) > 2 and line[1] == " "]
    check("backup: listed right after the account it backs up",
          "tok" in names and "a@example.com" in names and names.index("tok") == names.index("a@example.com") + 1)
    # The account signed out is not the one in use: every run saves that one's login again.
    by_hand("ultra")
    write(store / ".order", f"{A}.json\n{U}.json\n")
    data = read(store / f"{A}.json")
    data["dead"] = "10/12/2026"
    write(store / f"{A}.json", data)
    result = run("watch")
    check("backup: while the account it backs up can't sign in, the machine goes to it, before the next account",
          marked("tok") and live_access() == TOKEN)
    data.pop("dead")
    write(store / f"{A}.json", data)
    Server.heads[("/v1/messages", TOKEN)] = (429, unified(1.0, now() + 2 * DAY, "rejected"))
    old_switch()
    result = hook({"session_id": "t2", "error": "rate_limit", "last_assistant_message": "You have hit your limit"})
    check("backup: a limit the token meets holds for the account it backs up, signed in again: the next account",
          result.returncode == 2 and marked("ultra"))
    put_back(saved)
    Server.heads.clear()

    # auto off: the hook and the watch go, the rest stays, with a hook whose program is the claude-switch.
    data = read(settings)
    data["hooks"]["StopFailure"].append({"matcher": "rate_limit", "hooks": [
        {"type": "command", "command": "C:\\old\\claude-switch\\pythonw.exe", "args": ["-I", "C:\\old\\run.py", "hook"]}]})
    write(settings, data)
    run("auto", "off")
    check("auto off: the flag goes", not (store / ".auto").exists())
    check("auto off: only the hook of claude-switch goes",
          [entry["hooks"][0]["command"] for entry in read(settings)["hooks"]["StopFailure"]] == ["other-failure"]
          and read(settings)["hooks"]["Stop"][0]["hooks"][0]["command"] == "other-stop")
    check("auto off: the waiter's hooks go too, and nothing empty is left of them",
          len(read(settings)["hooks"]["Stop"]) == 1 and "SessionStart" not in read(settings)["hooks"])
    check("auto off: the wait at a limit goes with the hooks, the rest of env stays",
          limit_wait() is None and read(settings)["env"]["ENABLE_TOOL_SEARCH"] == "true")
    if WINDOWS:
        check("auto off: the watch task stops", "/Change /TN claude-switch-watch /DISABLE" in log("watch"))
    else:
        check("auto off: the timer stops", "--user disable --now claude-switch-watch.timer" in log("watch").splitlines())
    before = live_access()
    result = hook({"session_id": "s7", "error": "rate_limit", "last_assistant_message": "x"})
    check("auto off: the hook does nothing", result.returncode == 0 and live_access() == before)
    # The Ultra has room again: a watch that ran would switch to it.
    usage_file(U, refused=True).unlink(missing_ok=True)
    Server.answers[("/api/oauth/usage", "U-token")] = (200, week(30, now() + 2 * DAY))
    stale(U)
    result = run("watch")
    check("auto off: the watch does nothing", out(result) == "" and live_access() == before)
    # Not even wait for the store, which a switch can hold for a minute.
    held = lock_of(store / ".lock")
    idle = subprocess.Popen([sys.executable, "-I", str(SCRIPT), "watch"], env=env, cwd=home, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
    try:
        said = idle.communicate(timeout=15)[0]
    except subprocess.TimeoutExpired:
        said = b"it waits"
    check("auto off: the watch doesn't wait for the store another run holds", held is not None and said == b"")
    held.close()
    idle.wait(60)
    run("auto", "off")
    check("auto off twice: settings left alone", len(read(settings)["hooks"]["StopFailure"]) == 1)

    # A settings.json in a folder this user can't write: auto on refuses before anything changes.
    if WINDOWS:
        subprocess.run(["icacls", str(claude_dir), "/deny", f"*{user_sid()}:(WD,AD)"], capture_output=True, check=True)
    else:
        claude_dir.chmod(0o555)
    denied.append(claude_dir)
    result = run("auto", "on")
    check("read-only settings: refused", result.returncode != 0 and "can't write" in out(result))
    check("read-only settings: automatic switching stays off", not (store / ".auto").exists())
finally:
    for process in fixtures:
        process.kill()
        process.wait()
    for folder in denied:
        if WINDOWS:
            subprocess.run(["icacls", str(folder), "/remove:d", f"*{user_sid()}"], capture_output=True)
        else:
            folder.chmod(0o755)
    server.shutdown()
    shutil.rmtree(root, ignore_errors=True)

print(f"{passes} passed, {len(failures)} failed")
sys.exit(1 if failures else 0)
