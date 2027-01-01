#!/usr/bin/env python3
"""Tests of usage.py on a scratch HOME, against a stand-in usage endpoint and a stand-in gateway on this machine.
Usage: test-usage.py USAGE_PY"""
import datetime
import http.server
import json
import os
import pathlib
import pty
import socketserver
import subprocess
import sys
import tempfile
import threading
import time

# usage.py runs with TZ=UTC: the times this test expects are built in the same zone.
os.environ["TZ"] = "UTC"
time.tzset()

HELPER = pathlib.Path(sys.argv[1]).resolve()
DAY = 24 * 3600 * 1000
HOUR = 3600 * 1000
failures = []
passes = 0


def check(name, condition):
    global passes
    if condition:
        passes += 1
    else:
        failures.append(name)
        print("FAIL", name)


def now_ms():
    return int(time.time() * 1000)


# What claude-switch wrote in ~/.claude/skills/after-switch/SKILL.md from 23/11/2026 to 08/12/2026.
EARLIER_MESSAGE = """---
description: What claude-switch sends to each running session once it moved this machine to another Claude account
disable-model-invocation: true
---

claude-switch moved this machine to another Claude account. If Remote Control was on here, it reconnected under
that account, so the Claude app may be missing your last reply.

If your last turn ended with a reply, send that reply again in full, as it was, without running anything. If it
stopped before you could reply, because of an error or a usage limit, carry on from where it stopped. If I
interrupted you, don't carry on: just say where you stopped. If there is nothing to repeat yet, say so in one line.
"""


def iso(ms):
    return datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc).isoformat()


def utc_naive(ms):
    """A time as LiteLLM keeps the end of a temporary budget increase: in UTC, without a zone."""
    return datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


class Server(http.server.BaseHTTPRequestHandler):
    """Answers each token with what ANSWERS holds for it: a status and a body. Logs every request. A PATCH or a PUT,
    which renames a session of Remote Control, goes in WRITES and is answered 200, but a PATCH of a title of RETIRED,
    which is answered as where /v1/sessions is retired."""
    answers = {}
    requests = []
    writes = []
    retired = set()

    def write(self):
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

    do_PATCH = do_PUT = write

    def do_GET(self, body=None):
        token = self.headers.get("Authorization", "").removeprefix("Bearer ") if hasattr(str, "removeprefix") else \
            self.headers.get("Authorization", "")[7:]
        Server.requests.append({"path": self.path, "token": token, "body": body,
                                "headers": {name.lower(): value for name, value in self.headers.items()}})
        model = (body or {}).get("model")
        status, answer, *headers = Server.answers.get((self.path, token, model)) \
            or Server.answers.get((self.path, token), (404, {"error": "not here"}))
        payload = json.dumps(answer).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        for name, value in (headers[0] if headers else {}).items():
            self.send_header(name, str(value))
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self):
        """The Anthropic API a long-lived token is read from: answered as a GET, by model first, with headers."""
        self.do_GET(json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}"))

    def log_message(self, *arguments):
        pass


def usage(limits=None, week=None, window=None, scoped=None, old=False):
    """An answer of the usage endpoint: WEEK and WINDOW are (percent, resets ms), WINDOW None for no 5-hour one."""
    if old:
        return {"five_hour": None if window is None else {"utilization": window[0], "resets_at": iso(window[1])},
                "seven_day": {"utilization": week[0], "resets_at": iso(week[1])}, "extra_usage": {"is_enabled": False}}
    entries = [{"kind": "weekly_all", "group": "weekly", "percent": week[0], "resets_at": iso(week[1])}]
    if window is not None:
        entries.append({"kind": "session", "group": "session", "percent": window[0], "resets_at": iso(window[1])})
    for name, percent, resets in scoped or []:
        entries.append({"kind": "weekly_scoped", "group": "weekly", "percent": percent, "resets_at": iso(resets),
                        "scope": {"model": {"id": None, "display_name": name}}})
    return {"five_hour": None if window is None else {"utilization": window[0], "resets_at": iso(window[1])},
            "seven_day": {"utilization": week[0], "resets_at": iso(week[1])}, "limits": entries}


def unified(week, window=None, scoped=(), rejected=()):
    """The anthropic-ratelimit-unified-* headers the Anthropic API answers a subscription with: WEEK and WINDOW are
    (fraction used, resets ms), WINDOW None for no 5-hour one, SCOPED (window, fraction, resets ms) for the weekly
    limits of models, REJECTED the windows used up."""
    headers = {}
    for window_name, limit in (("7d", week), ("5h", window), *((name, (used, resets)) for name, used, resets in scoped)):
        if limit is None:
            continue
        headers[f"anthropic-ratelimit-unified-{window_name}-utilization"] = str(limit[0])
        headers[f"anthropic-ratelimit-unified-{window_name}-reset"] = str(limit[1] // 1000)
        headers[f"anthropic-ratelimit-unified-{window_name}-status"] = "rejected" if window_name in rejected else "allowed"
    headers["anthropic-ratelimit-unified-status"] = "rejected" if rejected else "allowed"
    headers["anthropic-ratelimit-unified-representative-claim"] = "five_hour" if window else "seven_day"
    headers["anthropic-ratelimit-unified-overage-status"] = "rejected"
    headers["anthropic-ratelimit-unified-fallback-percentage"] = "0.5"
    return headers


class Machine:
    def __init__(self, root, port):
        self.home = root / "home"
        self.store = self.home / ".claude-accounts"
        self.store.mkdir(parents=True, mode=0o700)
        (self.home / ".claude" / "sessions").mkdir(parents=True)
        self.env = {**os.environ, "HOME": str(self.home), "TZ": "UTC",
                    "CLAUDE_SWITCH_ANTHROPIC_URL": f"http://127.0.0.1:{port}"}
        self.env.pop("http_proxy", None)
        self.env.pop("HTTP_PROXY", None)
        self.env["no_proxy"] = "127.0.0.1"
        self.port = port

    def account(self, name, email, tier, token, expires=None, ends=None, **extra):
        path = self.store / f"{email}_x.json"
        path.write_text(json.dumps({
            "name": name, "login": {"claudeAiOauth": {"accessToken": token, "refreshToken": f"{token}-refresh",
                                                      "expiresAt": expires or now_ms() + 8 * HOUR,
                                                      "refreshTokenExpiresAt": ends or now_ms() + 20 * DAY,
                                                      "rateLimitTier": tier}},
            "oauthAccount": {"emailAddress": email, "accountUuid": f"uuid-{name}", "organizationRateLimitTier": tier},
            **extra}))
        return str(path)

    def key(self, name, env):
        path = self.store / f"key_{name}.json"
        path.write_text(json.dumps({"kind": "key", "name": name, "env": env}))
        return str(path)

    def run(self, *arguments):
        result = subprocess.run([sys.executable, "-I", str(HELPER), *arguments], env=self.env, capture_output=True,
                                text=True, timeout=60)
        return result.returncode, result.stdout, result.stderr

    def reading(self, file):
        try:
            return json.loads((self.store / ".usage" / f"{pathlib.Path(file).stem}.json").read_text())
        except OSError:
            return None


def start_of(pid):
    return pathlib.Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[19]


class RootService(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    """Stands in for the claude-switch-remote service: it logs each request with when it came, the status the session
    had then and the letter of the second key. Ctrl+Q turns Remote Control on in the sessions of RECONNECTS, as the
    key does, opens a dialog the session waits on in those of ASKING, and Ctrl+R starts a turn in those of LISTENS, as
    /after-switch does. In those of QUESTIONS, Ctrl+R brings Claude Code's question about the account instead, which
    turns Remote Control off, and a, the question answered, ends it, once. In those of UNKEPT, the question is about an
    account not kept, which a doesn't answer, and a in another session finds another dialog. It keeps the emails each
    a came with, and refuses the others, as for a session that isn't the foreground of its terminal. l leaves the menu
    of a usage limit in those of MENUS, finds another dialog elsewhere, and says nothing to one installed before it. In
    those of LIMITED_AGAIN the session went on and met its next limit by the time it answers: another menu is open. It
    refuses one of TIRED first, with each of the answers there: again, as within 20 seconds, or trace, as where strace
    starts too slowly."""
    daemon_threads = True

    def __init__(self, path, sessions):
        self.sessions = sessions
        self.requests = []
        self.reconnects = set()
        self.asking = set()
        self.listens = set()
        self.questions = set()
        self.unkept = set()
        self.menus = set()
        self.limited_again = set()
        self.tired = {}
        self.knows_menus = True
        self.emails = []
        # m and an alias run /model in the sessions of MOVERS, which writes in their transcript what Claude Code does.
        self.movers = {}
        super().__init__(str(path), RootRequest)


class RootRequest(socketserver.StreamRequestHandler):
    def handle(self):
        pid, start, *letter = self.rfile.readline().decode().split()
        if letter == ["q"]:
            # A service installed before Ctrl+R reads Ctrl+Q only without its letter.
            self.wfile.write(b"refused request\n")
            return
        letter, emails = (letter[0], " ".join(letter[1:])) if letter else ("q", "")
        record = self.server.sessions / f"{pid}.json"
        session = json.loads(record.read_text())
        self.server.requests.append((int(pid), start, session.get("status"), time.time(), letter))
        if letter in "la" and self.server.tired.get(int(pid)):
            self.wfile.write(f"refused {self.server.tired[int(pid)].pop(0)}\n".encode())
            return
        if letter == "l":
            if not self.server.knows_menus:
                self.wfile.write(b"refused request\n")
            elif int(pid) not in self.server.menus:
                self.wfile.write(b"refused dialog\n")
            elif int(pid) in self.server.limited_again:
                self.server.limited_again.discard(int(pid))
                record.write_text(json.dumps({**session, "statusUpdatedAt": now_ms()}))
                self.wfile.write(b"left\n")
            else:
                # The record of a session follows a moment later than its screen.
                session.update(status="idle", waitingFor=None, statusUpdatedAt=now_ms() + 1500)
                threading.Timer(1.5, record.write_text, (json.dumps(session),)).start()
                self.wfile.write(b"left\n")
            return
        if letter == "m":
            self.server.emails.append((int(pid), emails))
            transcript = self.server.movers.get(int(pid))
            if transcript is None:
                self.wfile.write(b"refused prompt\n")
                return
            with open(transcript, "a") as handle:
                for content in (f"<command-name>/model</command-name>\n<command-args>{emails}</command-args>",
                                "<local-command-stdout>Set model to `Opus 5.5` and saved as your default for new "
                                "sessions</local-command-stdout>"):
                    handle.write(json.dumps({"type": "user", "timestamp": iso(now_ms()),
                                             "message": {"role": "user", "content": content}}) + "\n")
            self.wfile.write(b"switched\n")
            return
        if letter == "a":
            self.server.emails.append((int(pid), emails))
            if int(pid) not in self.server.questions:
                self.wfile.write(b"refused accounts\n" if int(pid) in self.server.unkept else b"refused dialog\n")
                return
            self.server.questions.discard(int(pid))
            session.update(status="busy", waitingFor=None, statusUpdatedAt=now_ms())
            record.write_text(json.dumps(session))
            self.wfile.write(b"answered\n")
            return
        if letter == "r" and int(pid) in self.server.questions | self.server.unkept:
            session.update(status="waiting", waitingFor="dialog open", statusUpdatedAt=now_ms(), bridgeSessionId=None)
            record.write_text(json.dumps(session))
            self.wfile.write(b"pressed\n")
            return
        if letter == "q" and int(pid) in self.server.asking:
            session["status"] = "waiting"
            session["waitingFor"] = "dialog open"
            record.write_text(json.dumps(session))
            self.wfile.write(b"pressed\n")
            return
        if int(pid) not in (self.server.reconnects if letter == "q" else self.server.listens):
            self.wfile.write(b"refused foreground\n")
            return
        if letter == "q":
            session["bridgeSessionId"] = "session_new"
        else:
            session["statusUpdatedAt"] = now_ms()
        record.write_text(json.dumps(session))
        self.wfile.write(b"pressed\n")


def remote_checks(m, sessions):
    """After a switch to another claude.ai account: the sessions that had Remote Control get /remote-control run once
    they dropped it and wait idle, then every running session gets /after-switch. Ctrl+X Ctrl+Q and Ctrl+X Ctrl+R,
    which save binds to them, are pressed at the prompt of their tmux pane, or by the root service outside tmux, and
    /remote-control is typed at an empty prompt when its key isn't bound or didn't take."""
    fake = m.home.parent / "tmux"
    fake.mkdir()
    bin_folder = m.home.parent / "bin"
    bin_folder.mkdir()
    (bin_folder / "tmux").write_text((pathlib.Path(__file__).parent / "fake-tmux.py").read_text())
    (bin_folder / "tmux").chmod(0o755)
    service = RootService(m.home.parent / "remote.sock", sessions)
    threading.Thread(target=service.serve_forever, daemon=True).start()
    # The keys go one session after the other, each with its pauses: under load the last try of a session comes late.
    env = {**m.env, "PATH": f"{bin_folder}:{m.env['PATH']}", "FAKE_TMUX": str(fake), "CLAUDE_SWITCH_REMOTE_DROP": "3",
           "CLAUDE_SWITCH_REMOTE_BACK": "2", "CLAUDE_SWITCH_REMOTE_WAIT": "20", "CLAUDE_SWITCH_REMOTE_SETTLE": "1",
           "CLAUDE_SWITCH_REMOTE_OFF": "1", "CLAUDE_SWITCH_REMOTE_SOCKET": str(m.home.parent / "remote.sock")}
    keybindings = m.home / ".claude" / "keybindings.json"
    message = m.home / ".claude" / "skills" / "after-switch" / "SKILL.md"
    # The login of the account the machine is on, which renames a session of Remote Control.
    (m.home / ".claude" / ".credentials.json").write_text(json.dumps({"claudeAiOauth": {
        "accessToken": "R-token", "organizationUuid": "org-live", "expiresAt": now_ms() + HOUR}}))
    Server.writes.clear()
    bound = {"ctrl+x ctrl+q": "command:remote-control", "ctrl+x ctrl+r": "command:after-switch"}
    pressed = [["C-x"], ["C-q"]]
    told = [["C-x"], ["C-r"]]
    typed = [["-l", "/remote-control"], ["Enter"]]

    def run(*arguments, **changes):
        result = subprocess.run([sys.executable, "-I", str(HELPER), "remote", *arguments], env={**env, **changes},
                                capture_output=True, text=True, timeout=90)
        return result.returncode, result.stdout

    names = ("idle", "busy", "typing", "elsewhere", "scrolled", "without", "keeps", "other", "stuck", "shell",
             "working", "deaf", "nowhere", "quoting", "early", "late", "enrolling", "stubborn", "monitoring", "unmoved",
             "grinding", "asking", "titled", "drafting", "hurrying", "garbled @home", "crooked", "unnamed",
             "pondering", "lingering", "questioned", "left open", "foreign", "keyed", "halfway", "stayed", "quiet",
             "ended", "reborn")
    # With no terminal of their own, also when the suite runs from one.
    processes = {name: subprocess.Popen(["sleep", "300"], start_new_session=True) for name in names}
    pids = {name: process.pid for name, process in processes.items()}
    masters = []
    # Outside tmux, on a terminal of their own.
    outside = ("terminal", "frozen", "plain", "unheard", "aside", "watching", "rushing", "roaming", "doubting",
               "torn", "wavering", "hesitant", "parted")
    for name in outside:
        pid, master = pty.fork()
        if pid == 0:
            try:
                os.execvp("sleep", ["sleep", "300"])
            finally:
                os._exit(127)
        pids[name] = pid
        masters.append(master)
    empty = chr(0x276F) + chr(0xA0)
    records, panes = {}, {}

    def session(name, pane=None, bridge="session_old", status="idle", x=2, line=empty, mode="0", reconnects=True,
                listens=True, pane_pid=None):
        pid = pids[name]
        record = {"pid": pid, "procStart": start_of(pid), "kind": "interactive", "status": status, "name": name,
                  "bridgeSessionId": bridge}
        if pane:
            record["tmux"] = f"claude-{name}:@1.{pane}"
            panes[pane] = {"pane_pid": pane_pid or pid, "x": x, "y": 40, "mode": mode, "line": line,
                           "record": str(sessions / f"{pid}.json"), "reconnects": reconnects, "listens": listens}
        records[name] = sessions / f"{pid}.json"
        records[name].write_text(json.dumps(record))

    def update(name, **fields):
        record = json.loads(records[name].read_text())
        record.update(fields)
        records[name].write_text(json.dumps(record))

    def restore(**changes):
        """Runs a restore to its end, the permission prompt a session waits on answered after a moment: what a second
        one at once got, and what came of each session."""
        first = subprocess.Popen([sys.executable, "-I", str(HELPER), "remote", "restore"], env={**env, **changes},
                                 stdout=subprocess.PIPE, text=True)
        time.sleep(2.5)
        rc, _ = run("restore", **changes)
        if records["asking"].exists():
            update("asking", status="busy", waitingFor=None)
        out, _ = first.communicate(timeout=90)
        return rc, out, dict(reversed(line.split("\t")) for line in out.splitlines())

    def sent():
        """The keys sent to each pane, in order, when each went, and each key with its pane and the status of its
        session then."""
        log = [json.loads(line) for line in (fake / "log").read_text().splitlines()] if (fake / "log").exists() else []
        keys, times = {}, {}
        for entry in log:
            if entry["args"][0] == "send-keys":
                keys.setdefault(entry["args"][2], []).append(entry["args"][3:])
                times.setdefault(entry["args"][2], []).append(entry["at"])
        return keys, times, [(entry["args"][2], entry["args"][3:], entry["status"]) for entry in log
                             if entry["args"][0] == "send-keys"]

    def statuses_in(pane, statuses):
        return [status for where, _, status in statuses if where == pane]

    def asked(name):
        """The letters the root service was asked to press in the session NAME, and when."""
        return [(request[4], request[3]) for request in service.requests if request[0] == pids[name]]

    def again(moments, gap):
        return all(later - earlier >= gap for earlier, later in zip(moments, moments[1:]))

    try:
        session("idle", "%1")
        (fake / "panes.json").write_text(json.dumps(panes))
        rc, _ = run("save")
        written = json.loads(keybindings.read_text())
        check("remote save: binds both keys in a new keybindings.json", rc == 0
              and written.get("$schema") == "https://www.schemastore.org/claude-code-keybindings.json"
              and written.get("bindings") == [{"context": "Chat", "bindings": bound}])
        check("remote save: a new keybindings.json is readable, as Claude Code writes it",
              keybindings.stat().st_mode & 0o777 == 0o644)
        text = message.read_text() if message.exists() else ""
        check("remote save: writes /after-switch, a skill Claude doesn't run on its own",
              "\ndisable-model-invocation: true\n" in text and "send that reply again in full" in text
              and "carry on with that work now" in text)
        check("remote save: /after-switch readable, as Claude Code writes its files",
              message.exists() and message.stat().st_mode & 0o777 == 0o644)
        # What save wrote goes out again when claude-switch is removed: the whole file and the skill here.
        remembered = (m.store / ".remote.json").read_text()
        rc, out = run("unbind")
        check("remote unbind: a keybindings.json with nothing else in it goes, and so does /after-switch",
              rc == 0 and not keybindings.exists() and not message.parent.exists())
        check("remote unbind: says what it took out", out.splitlines() == [str(keybindings), str(message)])
        rc, out = run("unbind")
        check("remote unbind: twice, nothing to do", rc == 0 and out == "" and not keybindings.exists())
        check("remote unbind: the running sessions stay remembered",
              (m.store / ".remote.json").read_text() == remembered)
        message.parent.mkdir(parents=True)
        message.write_text("my own words\n")
        (m.store / ".remote.json").unlink()
        keybindings.write_text(json.dumps({"bindings": [{"context": "Chat", "bindings": {"ctrl+e": "chat:externalEditor"}}]}))
        keybindings.chmod(0o600)
        session("busy", "%2", status="busy")
        session("typing", "%3", x=17, line=chr(0x276F) + " fix the tests")
        session("elsewhere")
        session("scrolled", "%5", mode="1")
        session("without", "%6", bridge=None)
        session("keeps", "%7")
        session("other", "%8", pane_pid=pids["shell"])
        session("stuck", "%9", reconnects=False)
        session("working", "%10", bridge=None, status="busy")
        session("deaf", "%11", listens=False)
        session("terminal")
        session("frozen")
        session("plain", bridge=None)
        session("unheard", bridge=None)
        session("nowhere", bridge=None)
        # At their prompt while a command of their own runs in the background, a Monitor say: Claude Code records
        # shell then, not idle.
        session("monitoring", "%17", status="shell")
        session("unmoved", "%18", status="shell", listens=False)
        session("watching", status="shell")
        # Busy with a turn, where Claude Code runs /remote-control at once and the turn goes on: a turn of 16 minutes
        # kept Remote Control off after the switch of 2026-12-07, until the 15 minutes restore waited ran out.
        session("grinding", "%19", status="busy", reconnects=False)
        session("rushing", status="busy")
        # A permission prompt has the keys until it's answered.
        session("asking", "%20", status="waiting")
        update("asking", waitingFor="permission prompt")
        service.reconnects.update((pids["terminal"], pids["watching"], pids["rushing"]))
        service.listens.update((pids["terminal"], pids["plain"], pids["watching"]))
        (fake / "panes.json").write_text(json.dumps(panes))
        rc, _ = run("save")
        state = json.loads((m.store / ".remote.json").read_text())
        check("remote save: every running session", rc == 0
              and sorted(s["name"] for s in state["sessions"]) == sorted(records))
        unplugged = sorted(s["name"] for s in state["sessions"] if not s["remote"])
        check("remote save: which of them have Remote Control on",
              unplugged == ["nowhere", "plain", "unheard", "without", "working"])
        check("remote save: each with its pane", {s["name"]: s["pane"] for s in state["sessions"]}["idle"] == "%1"
              and {s["name"]: s["pane"] for s in state["sessions"]}["elsewhere"] is None)
        check("remote save: private", (m.store / ".remote.json").stat().st_mode & 0o777 == 0o600)
        check("remote save: both keys bound beside the bindings of the user, in a file that keeps its mode",
              json.loads(keybindings.read_text())["bindings"]
              == [{"context": "Chat", "bindings": {"ctrl+e": "chat:externalEditor", **bound}}]
              and keybindings.stat().st_mode & 0o777 == 0o600)
        check("remote save: an /after-switch the user changed stays as it is", message.read_text() == "my own words\n")
        run("unbind")
        check("remote unbind: the bindings of the user stay, in a file that keeps its mode",
              json.loads(keybindings.read_text())
              == {"bindings": [{"context": "Chat", "bindings": {"ctrl+e": "chat:externalEditor"}}]}
              and keybindings.stat().st_mode & 0o777 == 0o600)
        check("remote unbind: an /after-switch the user changed stays", message.read_text() == "my own words\n")
        rebound = {"bindings": [{"context": "Chat", "bindings": {"ctrl+x ctrl+q": "chat:externalEditor",
                                                                "Ctrl+X  Ctrl+R": "command:after-switch"}}]}
        keybindings.write_text(json.dumps(rebound))
        run("unbind")
        check("remote unbind: a key of the two the user bound to something else stays, however the other is spelled",
              json.loads(keybindings.read_text())
              == {"bindings": [{"context": "Chat", "bindings": {"ctrl+x ctrl+q": "chat:externalEditor"}}]})
        keybindings.write_text("{ not json")
        rc, _ = run("unbind")
        check("remote unbind: a keybindings.json Claude Code can't read left as it was",
              rc == 0 and keybindings.read_text() == "{ not json")
        keybindings.write_text(json.dumps({"bindings": [{"context": "Chat", "bindings": {"ctrl+e": "chat:externalEditor",
                                                                                       **bound}}]}))
        # The words of an earlier version give way: they had a session a usage limit stopped send its wrap-up again
        # rather than carry on with the work (08/12/2026). The sessions it remembered stay as the switch above left them.
        remembered = (m.store / ".remote.json").read_text()
        message.write_text(EARLIER_MESSAGE)
        run("save")
        check("remote save: the words of an earlier version give way to these",
              "carry on with that work now" in message.read_text() and message.stat().st_mode & 0o777 == 0o644)
        message.write_text("my own words\n")
        (m.store / ".remote.json").write_text(remembered)
        rc, out = run("held")
        check("remote held: what a switch would take for good, with no terminal of its own or in another pane",
              rc == 0 and sorted(out.split()) == ["elsewhere", "other"])
        rc, out = run("held", CLAUDE_SWITCH_REMOTE_SOCKET=str(m.home.parent / "none.sock"))
        check("remote held: outside tmux without the root service", rc == 0
              and sorted(out.split()) == ["elsewhere", "frozen", "other", "rushing", "terminal", "watching"])
        # Remote Control can't run on a long-lived token: a switch there takes it from each session, in tmux too.
        rc, out = run("held", "--all")
        check("remote held --all: every session with Remote Control on, in tmux too", rc == 0
              and sorted(out.splitlines()) == ["asking", "busy", "deaf", "elsewhere", "frozen", "grinding", "idle",
                                               "keeps", "monitoring", "other", "rushing", "scrolled", "stuck",
                                               "terminal", "typing", "unmoved", "watching"])
        # Claude Code drops Remote Control within seconds of the switch, but in a session that keeps it.
        for name in ("idle", "busy", "typing", "elsewhere", "scrolled", "other", "stuck", "terminal", "frozen", "deaf",
                     "monitoring", "unmoved", "watching", "grinding", "rushing", "asking"):
            update(name, bridgeSessionId=None)
        # Another switch before they're back: the sessions that wait stay as they were, a session with Remote Control
        # on starts again.
        run("save")
        waiting = {s["name"]: s for s in json.loads((m.store / ".remote.json").read_text())["sessions"]}
        check("remote save: a session still waiting from a switch before stays as it was",
              {name: entry for name, entry in waiting.items() if name != "keeps"}
              == {s["name"]: s for s in state["sessions"] if s["name"] != "keeps"})
        rc, out, outcomes = restore()
        check("remote restore: one at a time", rc == 1)
        check("remote restore: back where the key was pressed and took",
              all(outcomes.get(name) == "back" for name in ("idle", "busy", "typing", "terminal", "deaf")))
        check("remote restore: back where the session waits at its prompt while a command of its own runs",
              all(outcomes.get(name) == "back" for name in ("monitoring", "unmoved", "watching")))
        check("remote restore: lost where nothing can press it, or it didn't take",
              all(outcomes.get(name) == "lost" for name in ("elsewhere", "scrolled", "other", "stuck", "frozen")))
        check("remote restore: told where /after-switch took in a session without Remote Control",
              outcomes.get("without") == "told" and outcomes.get("plain") == "told")
        check("remote restore: nothing said of a session that kept it, one in use, or one /after-switch never reached",
              not {"keeps", "working", "unheard", "nowhere"} & set(outcomes))
        check("remote restore: a session nothing can reach is said first", out.splitlines()[0] == "lost\telsewhere")
        keys, times, statuses = sent()
        check("remote restore: Ctrl+X Ctrl+Q at the prompt of each pane, with text typed or not, then Ctrl+X Ctrl+R",
              all(keys.get(pane) == pressed + told for pane in ("%1", "%3")))
        check("remote restore: Ctrl+X Ctrl+Q in a busy session, its turn going on, and no /after-switch there",
              outcomes.get("busy") == "back" and keys.get("%2") == pressed
              and statuses_in("%2", statuses) == ["busy", "busy"])
        check("remote restore: in a busy session where the key didn't take, the key again, never text and Enter",
              outcomes.get("grinding") == "lost" and keys.get("%19") == pressed * 3
              and set(statuses_in("%19", statuses)) == {"busy"})
        check("remote restore: nothing while a permission prompt waits, the key once it's answered",
              outcomes.get("asking") == "back" and keys.get("%20") == pressed
              and statuses_in("%20", statuses) == ["busy", "busy"])
        check("remote restore: no rename of a session that wasn't given a name", Server.writes == [])
        check("remote restore: both keys where a command of the session runs in the background",
              keys.get("%17") == pressed + told)
        check("remote restore: /after-switch again where it didn't take there, 3 times in all",
              keys.get("%18") == pressed + told * 3)
        check("remote restore: /remote-control typed at the empty prompt when the key didn't take, 3 tries in all",
              keys.get("%9") == pressed + typed * 2)
        check("remote restore: nothing in a pane scrolled back or that runs another program",
              "%5" not in keys and "%8" not in keys)
        check("remote restore: /after-switch in a session without Remote Control too", keys.get("%6") == told)
        check("remote restore: nothing in a session in use", "%10" not in keys)
        check("remote restore: /after-switch again where it didn't take, 3 times in all",
              keys.get("%11") == pressed + told * 3)
        check("remote restore: the next /after-switch once the last had time to take",
              again(times.get("%11", [])[3::2], 1.9))
        check("remote restore: no key in a session that waits on a dialog",
              statuses and all(status != "waiting" for _, _, status in statuses))
        check("remote restore: text typed, Enter and /after-switch only at a prompt",
              all(status in ("idle", "shell") for _, key, status in statuses if key not in (["C-x"], ["C-q"])))
        start = start_of(pids["terminal"])
        check("remote restore: outside tmux the root service presses both keys, for the session that started then",
              [(request[1], request[4]) for request in service.requests if request[0] == pids["terminal"]]
              == [(start, "q"), (start, "r")])
        check("remote restore: outside tmux /after-switch in a session without Remote Control too",
              [letter for letter, _ in asked("plain")] == ["r"])
        check("remote restore: 3 tries outside tmux where the service refused, and no /after-switch then",
              [letter for letter, _ in asked("frozen")] == ["q"] * 3)
        check("remote restore: the next try once the last had time to take",
              again([moment for _, moment in asked("frozen")], 1.9))
        check("remote restore: nothing outside tmux in a session with no terminal of its own", asked("nowhere") == [])
        check("remote restore: /after-switch 3 times outside tmux where the service refused it",
              [letter for letter, _ in asked("unheard")] == ["r"] * 3
              and again([moment for _, moment in asked("unheard")], 1.9))
        check("remote restore: outside tmux both keys where a command of the session runs in the background",
              [letter for letter, _ in asked("watching")] == ["q", "r"])
        check("remote restore: outside tmux the key in a busy session too, and no /after-switch there",
              outcomes.get("rushing") == "back"
              and [(request[4], request[2]) for request in service.requests if request[0] == pids["rushing"]]
              == [("q", "busy")])
        check("remote restore: the root service never for a session that waits on a dialog, /after-switch at a prompt",
              all(request[2] in (("idle", "shell", "busy") if request[4] == "q" else ("idle", "shell"))
                  for request in service.requests))
        check("remote restore: nothing left", not (m.store / ".remote.json").exists())
        rc, out = run("held")
        check("remote held: none once those sessions have it off", rc == 1 and out == "")

        # A keybindings.json Claude Code can't read, or a key of the user's in the way: the file stays as it is but for
        # the other key, and a key that isn't bound is never pressed. Without its key /remote-control is typed at an
        # empty prompt in tmux, and /after-switch goes nowhere.
        for name in set(records) - {"idle", "typing", "terminal"}:
            records[name].unlink(missing_ok=True)
        message.unlink()

        def round_of(text, **changes):
            """Saves with TEXT in keybindings.json, then restores once the sessions dropped Remote Control."""
            service.requests.clear()
            (fake / "log").unlink(missing_ok=True)
            for name in ("idle", "typing", "terminal"):
                update(name, bridgeSessionId="session_old")
            keybindings.write_text(text)
            held = run("held")
            run("save")
            saved = keybindings.read_text()
            for name in ("idle", "typing", "terminal"):
                update(name, bridgeSessionId=None)
            outcomes = restore(CLAUDE_SWITCH_REMOTE_WAIT="5", **changes)[2]
            keys, times, _ = sent()
            return held, saved, outcomes, keys, times

        update("idle", nameSource="user")
        held, saved, outcomes, keys, _ = round_of("{ not json")
        check("remote held: outside tmux when the keys can't be bound", held == (0, "terminal\n"))
        check("remote save: a keybindings.json Claude Code can't read left as it was", saved == "{ not json")
        check("remote save: no /after-switch without its key", not message.exists())
        check("remote restore: without the key, /remote-control typed at an empty prompt, and no name after it",
              outcomes.get("idle") == "back" and keys.get("%1") == typed)
        check("remote restore: the name given back by a rename there too",
              [(write["method"], write["title"]) for write in Server.writes] == [("PATCH", "idle")])
        check("remote restore: without the key, nothing over text typed at the prompt",
              outcomes.get("typing") == "lost" and "%3" not in keys)
        check("remote restore: without the key, nothing outside tmux",
              outcomes.get("terminal") == "lost" and service.requests == [])

        theirs = {"context": "Select", "bindings": {"ctrl+q": "select:cancel"}}
        # A longer wait once Remote Control is back, which the next step alone doesn't give.
        held, saved, outcomes, keys, times = round_of(json.dumps({"bindings": [theirs]}),
                                                      CLAUDE_SWITCH_REMOTE_SETTLE="4")
        check("remote held: outside tmux when Ctrl+Q is the user's", held == (0, "terminal\n"))
        check("remote save: with Ctrl+Q the user's, the key of /after-switch alone",
              json.loads(saved)["bindings"]
              == [theirs, {"context": "Chat", "bindings": {"ctrl+x ctrl+r": "command:after-switch"}}])
        check("remote save: /after-switch written with its key", message.exists())
        check("remote restore: /remote-control typed at an empty prompt, then /after-switch by its key",
              outcomes.get("idle") == "back" and keys.get("%1") == typed + told)
        check("remote restore: /after-switch a few seconds after Remote Control is back",
              len(times.get("%1", [])) == 4 and times["%1"][2] - times["%1"][1] >= 3.9)
        check("remote restore: without the key of /remote-control, nothing over text typed, nor outside tmux",
              outcomes.get("typing") == "lost" and "%3" not in keys and outcomes.get("terminal") == "lost"
              and service.requests == [])

        # /after-switch stays from the round before.
        theirs = {"context": "Chat", "bindings": {"ctrl+x ctrl+r": None}}
        held, saved, outcomes, keys, _ = round_of(json.dumps({"bindings": [theirs]}))
        check("remote save: with Ctrl+X Ctrl+R the user's, the key of /remote-control alone",
              json.loads(saved)["bindings"]
              == [{"context": "Chat", "bindings": {"ctrl+x ctrl+r": None, "ctrl+x ctrl+q": "command:remote-control"}}])
        check("remote restore: no /after-switch when its key is the user's",
              all(outcomes.get(name) == "back" for name in ("idle", "typing", "terminal"))
              and keys.get("%1") == pressed and keys.get("%3") == pressed
              and [request[4] for request in service.requests] == ["q"])

        # Claude Code keeps Remote Control on for a few seconds after it dropped it, and /remote-control opens its
        # dialog until then, which the session waits on. The key goes once it's off, counted from the drop, and in tmux
        # a dialog the key opened anyway is closed with Escape, as its Continue does, for one more try as long after.
        # One Escape a try at most, never into another dialog, at a prompt, or outside tmux.
        for name in ("idle", "typing", "terminal"):
            records[name].unlink(missing_ok=True)
        service.requests.clear()
        (fake / "log").unlink(missing_ok=True)
        session("early", "%12")
        session("late", "%13")
        session("enrolling", "%14")
        session("quoting", "%15", reconnects=False)
        session("stubborn", "%16")
        session("aside")
        panes["%14"]["asks"] = "  Sign in to enroll this device for Remote Control."
        # The words of the dialog in what the session showed before, at its prompt.
        panes["%15"]["screen"] = "\n".join(["  × Remote Control isn't connected.", "", empty])
        panes["%16"]["stubborn"] = True
        service.asking.add(pids["aside"])
        (fake / "panes.json").write_text(json.dumps(panes))
        run("save")
        timings = {"CLAUDE_SWITCH_REMOTE_OFF": "7", "CLAUDE_SWITCH_REMOTE_BACK": "6", "CLAUDE_SWITCH_REMOTE_DROP": "10",
                   "CLAUDE_SWITCH_REMOTE_WAIT": "30"}
        later = subprocess.Popen([sys.executable, "-I", str(HELPER), "remote", "restore"], env={**env, **timings},
                                 stdout=subprocess.PIPE, text=True)
        # Long enough after the switch that a wait counted from it would end before the one counted from the drop.
        time.sleep(4.5)
        dropped = time.time()
        for pane, off in (("%12", 5.2), ("%13", 16), ("%16", 3600)):
            panes[pane]["off_at"] = dropped + off
        (fake / "panes.json").write_text(json.dumps(panes))
        for name in ("early", "late", "enrolling", "quoting", "stubborn", "aside"):
            update(name, bridgeSessionId=None)
        out, _ = later.communicate(timeout=120)
        outcomes = dict(reversed(line.split("\t")) for line in out.splitlines())
        keys, times, _ = sent()
        escape = [["Escape"]]
        check("remote restore: the key once Claude Code turned Remote Control off, where it takes the first time",
              outcomes.get("early") == "back" and keys.get("%12") == pressed)
        check("remote restore: the key that long after the drop, not after the switch",
              bool(times.get("%12")) and times["%12"][0] - dropped >= 6.9)
        check("remote restore: a dialog of Remote Control the key opened closed with Escape, then /remote-control typed",
              outcomes.get("late") == "back" and keys.get("%13") == pressed + escape + typed)
        check("remote restore: the next try as long after Escape as after the drop",
              len(times.get("%13", [])) == 5 and times["%13"][3] - times["%13"][2] >= 6.9)
        check("remote restore: no Escape into another dialog the key opened",
              outcomes.get("enrolling") == "lost" and keys.get("%14") == pressed)
        check("remote restore: no Escape at a prompt where the words of the dialog only show",
              outcomes.get("quoting") == "lost" and keys.get("%15", [])[:2] == pressed
              and ["Escape"] not in keys.get("%15", []))
        check("remote restore: one Escape a try where the dialog stays",
              outcomes.get("stubborn") == "lost" and keys.get("%16") == pressed + escape)
        check("remote restore: outside tmux, the key alone where it opened a dialog, looked at once for the question",
              outcomes.get("aside") == "lost" and [letter for letter, _ in asked("aside")] == ["q", "a"])

        # A session given a name, with --name or /rename: after a switch Claude Code takes its conversation for one of
        # another sign-in and names Remote Control itself, so the session of Remote Control is renamed once it's back,
        # through the endpoint Claude Code renames a session with. The name never goes after /remote-control: since
        # Claude Code 2.1.347 what follows it is sent to Claude as a message, which starts a turn. Ctrl+X Ctrl+R is the
        # user's here.
        for name in ("early", "late", "enrolling", "quoting", "stubborn", "aside"):
            records[name].unlink(missing_ok=True)
        service.requests.clear()
        (fake / "log").unlink(missing_ok=True)
        Server.writes.clear()
        session("titled", "%21")
        session("drafting", "%22", x=17, line=chr(0x276F) + " fix the tests")
        session("hurrying", "%23", status="busy")
        session("garbled @home", "%24")
        # The id of the session of Remote Control goes in the path of the rename.
        session("crooked", "%25", status="busy")
        panes["%25"]["bridge"] = "session_new/../../v1/x"
        session("unnamed", "%26", status="busy")
        session("roaming", status="busy")
        for name in ("titled", "drafting", "hurrying", "garbled @home", "crooked", "roaming"):
            update(name, nameSource="user")
        service.reconnects.add(pids["roaming"])
        Server.retired.add("roaming")
        (fake / "panes.json").write_text(json.dumps(panes))
        run("save")
        for name in ("titled", "drafting", "hurrying", "garbled @home", "crooked", "unnamed", "roaming"):
            update(name, bridgeSessionId=None)
        outcomes = restore()[2]
        keys, _, _ = sent()
        renamed = [(write["method"], write["path"], write["title"]) for write in Server.writes]
        check("remote restore: the key, then a rename once back, at an empty prompt",
              outcomes.get("titled") == "back" and keys.get("%21") == pressed
              and ("PATCH", "/v1/sessions/session_new", "titled") in renamed)
        check("remote restore: the key, then a rename once back, where text is typed at the prompt",
              outcomes.get("drafting") == "back" and keys.get("%22") == pressed
              and ("PATCH", "/v1/sessions/session_new", "drafting") in renamed)
        check("remote restore: the key, then a rename once back, in a busy session",
              outcomes.get("hurrying") == "back" and keys.get("%23") == pressed
              and ("PATCH", "/v1/sessions/session_new", "hurrying") in renamed)
        check("remote restore: the key, then a rename, whatever the name holds",
              outcomes.get("garbled @home") == "back" and keys.get("%24") == pressed
              and ("PATCH", "/v1/sessions/session_new", "garbled @home") in renamed)
        check("remote restore: renamed outside tmux, on /v1/code/sessions where /v1/sessions is retired",
              outcomes.get("roaming") == "back"
              and [(method, path) for method, path, title in renamed if title == "roaming"]
              == [("PATCH", "/v1/sessions/session_new"), ("PUT", "/v1/code/sessions/cse_new")])
        check("remote restore: no rename of a session not given a name, nor where the id isn't one of a session",
              outcomes.get("unnamed") == "back" and outcomes.get("crooked") == "back"
              and sorted(title for _, _, title in renamed) == ["drafting", "garbled @home", "hurrying", "roaming",
                                                               "roaming", "titled"])
        check("remote restore: renamed with the login of the account the machine is on, in its organization",
              renamed != [] and all(write["headers"].get("authorization") == "Bearer R-token"
                                    and write["headers"].get("anthropic-version") == "2023-06-01"
                                    for write in Server.writes)
              and all(write["headers"].get("x-organization-uuid") == "org-live"
                      and write["headers"].get("anthropic-beta") == "ccr-byoc-2025-07-29"
                      for write in Server.writes if write["method"] == "PATCH"))

        # No access token of claude.ai on the machine, signed out say: nothing to rename with.
        (m.home / ".claude" / ".credentials.json").write_text(json.dumps({"claudeAiOauth": {
            "organizationUuid": "org-live"}}))
        Server.writes.clear()
        update("hurrying", bridgeSessionId="session_old")
        run("save")
        update("hurrying", bridgeSessionId=None)
        outcomes = restore()[2]
        check("remote restore: no rename without an access token of claude.ai on the machine",
              outcomes.get("hurrying") == "back" and Server.writes == [])

        # A permission prompt or a question waits on you, as long as you're away maybe: no key goes meanwhile, and the
        # wait for the session to take the key starts again once it's answered. A dialog of its own, one the key opened
        # too early say, holds the wait no longer than the wait.
        for name in ("titled", "drafting", "hurrying", "garbled @home", "crooked", "unnamed", "roaming"):
            records[name].unlink(missing_ok=True)
        service.requests.clear()
        (fake / "log").unlink(missing_ok=True)
        session("pondering", "%27", status="waiting")
        update("pondering", waitingFor="permission prompt")
        session("lingering", "%28", status="waiting")
        update("lingering", waitingFor="dialog open")
        (fake / "panes.json").write_text(json.dumps(panes))
        run("save")
        for name in ("pondering", "lingering"):
            update(name, bridgeSessionId=None)
        later = subprocess.Popen([sys.executable, "-I", str(HELPER), "remote", "restore"],
                                 env={**env, "CLAUDE_SWITCH_REMOTE_WAIT": "3"}, stdout=subprocess.PIPE, text=True)
        time.sleep(6)
        update("pondering", status="busy", waitingFor=None)
        update("lingering", status="idle", waitingFor=None)
        out, _ = later.communicate(timeout=60)
        outcomes = dict(reversed(line.split("\t")) for line in out.splitlines())
        keys, _, statuses = sent()
        check("remote restore: no key while a permission prompt waits past the wait, the key once it's answered",
              outcomes.get("pondering") == "back" and keys.get("%27") == pressed
              and statuses_in("%27", statuses) == ["busy", "busy"])
        check("remote restore: a dialog of the session's own holds the wait no longer than the wait",
              outcomes.get("lingering") == "lost" and "%28" not in keys)

        # Claude Code 2.1.339 asks in a session that goes on with another account whether it may, opens on Exit Claude
        # Code, exits on Esc, and turns Remote Control off meanwhile: at /after-switch, or open already from a switch
        # made before. In tmux, when the question names accounts kept here, restore answers as the user would,
        # Continue, and don't ask again, then Continue, one key a step on what the pane shows, and brings Remote
        # Control back. A question about an account it doesn't keep waits on you.
        for name in ("pondering", "lingering"):
            records[name].unlink(missing_ok=True)
        service.requests.clear()
        (fake / "log").unlink(missing_ok=True)
        started, logged = "m@example.com", "u@example.com"
        rows = ["Exit Claude Code", "Change login", f"Copy to {logged} and continue",
                f"Continue, and don't ask again for {started} → {logged}"]
        session("questioned", "%29")
        panes["%29"]["question"] = {"started": started, "logged": logged, "rows": rows}
        session("left open", "%30", bridge=None, status="waiting")
        update("left open", waitingFor="dialog open")
        panes["%30"]["question"] = {"open": True, "started": started, "logged": logged, "rows": rows, "chosen": 1}
        (fake / "panes.json").write_text(json.dumps(panes))
        # Both keys bound again, and /after-switch written by the save.
        keybindings.write_text(json.dumps({"bindings": [{"context": "Chat", "bindings": bound}]}))
        run("save")
        update("questioned", bridgeSessionId=None)
        later = subprocess.Popen([sys.executable, "-I", str(HELPER), "remote", "restore"], env=env,
                                 stdout=subprocess.PIPE, text=True)
        out, _ = later.communicate(timeout=90)
        outcomes = dict(reversed(line.split("\t")) for line in out.splitlines())
        keys, _, _ = sent()
        shown = json.loads((fake / "panes.json").read_text())
        answer = [["C-p"], ["Enter"]]
        check("remote restore: the question /after-switch met answered, Continue and don't ask again, then Remote "
              "Control back", outcomes.get("questioned") == "back"
              and keys.get("%29") == pressed + told + [["C-n"]] * 3 + [["Enter"]] + answer + pressed
              and json.loads(records["questioned"].read_text()).get("bridgeSessionId") == "session_new")
        check("remote restore: a question left open before answered from the row it was on",
              keys.get("%30") == [["C-n"]] * 2 + [["Enter"]] + answer)
        check("remote restore: each question answered once, nothing exited, picked or sent astray",
              all(shown[pane].get("answered") == 1 and not {"exited", "picked", "astray"} & set(shown[pane])
                  for pane in ("%29", "%30")))

        records["questioned"].unlink(missing_ok=True)
        records["left open"].unlink(missing_ok=True)
        (fake / "log").unlink(missing_ok=True)
        session("foreign", "%31", bridge=None, status="waiting")
        update("foreign", waitingFor="dialog open")
        panes["%31"]["question"] = {"open": True, "started": "x@elsewhere.example", "logged": logged,
                                    "rows": rows[:3] + [f"Continue, and don't ask again for x@elsewhere.example "
                                                        f"→ {logged}"]}
        session("keyed", "%32", bridge=None, status="waiting")
        update("keyed", waitingFor="dialog open")
        panes["%32"]["question"] = {"open": True, "started": "a Console API key", "logged": logged,
                                    "rows": ["Exit Claude Code", f"Copy to {logged} and continue"]}
        (fake / "panes.json").write_text(json.dumps(panes))
        run("save")
        later = subprocess.Popen([sys.executable, "-I", str(HELPER), "remote", "restore"], env=env,
                                 stdout=subprocess.PIPE, text=True)
        time.sleep(6)
        waits = later.poll() is None
        later.kill()
        later.communicate(timeout=30)
        keys, _, _ = sent()
        check("remote restore: no key in a question about an account not kept here, nor about a key, which wait on you",
              waits and "%31" not in keys and "%32" not in keys)

        # Outside tmux the root service answers the question, reading what the session draws, once each time the
        # session starts waiting on a dialog of its own, for a move between two of the accounts kept here, which go with
        # the request. Remote Control comes back after, and after a question about an account not kept here, once you
        # answered it. Another dialog, and a permission prompt, wait on you.
        records["foreign"].unlink(missing_ok=True)
        records["keyed"].unlink(missing_ok=True)
        (m.store / ".remote.json").unlink(missing_ok=True)
        service.requests.clear()
        session("doubting")
        session("torn")
        session("wavering", bridge=None, status="waiting")
        update("wavering", waitingFor="dialog open", statusUpdatedAt=now_ms())
        session("hesitant", bridge=None, status="waiting")
        update("hesitant", waitingFor="permission prompt")
        service.reconnects.update((pids["doubting"], pids["torn"]))
        service.listens.update((pids["doubting"], pids["torn"]))
        service.questions.add(pids["doubting"])
        # The service answered another question there a moment ago.
        service.tired[pids["doubting"]] = ["again"]
        service.unkept.add(pids["torn"])
        run("save")
        update("doubting", bridgeSessionId=None)
        update("torn", bridgeSessionId=None)
        later = subprocess.Popen([sys.executable, "-I", str(HELPER), "remote", "restore"], env=env,
                                 stdout=subprocess.PIPE, text=True)
        for _ in range(100):
            if [letter for letter, _ in asked("torn")] == ["q", "r", "a"]:
                break
            time.sleep(0.1)
        time.sleep(2)
        update("torn", status="busy", waitingFor=None)
        out, _ = later.communicate(timeout=90)
        outcomes = dict(reversed(line.split("\t")) for line in out.splitlines())
        kept = sorted(email for email in ((json.loads(path.read_text()).get("oauthAccount") or {}).get("emailAddress")
                                          for path in m.store.glob("*.json")) if email)
        check("remote restore: outside tmux, the question /after-switch met answered by the service, then Remote "
              "Control back", outcomes.get("doubting") == "back"
              and [letter for letter, _ in asked("doubting")] == ["q", "r", "a", "a", "q"]
              and json.loads(records["doubting"].read_text()).get("bridgeSessionId") == "session_new")
        told = [emails for pid, emails in service.emails if pid == pids["doubting"]]
        check("remote restore: the service told the accounts kept here, every one",
              len(kept) >= 2 and told == [",".join(kept)])
        check("remote restore: outside tmux, a question about an account not kept here left to you, Remote Control back "
              "once you answered", outcomes.get("torn") == "back"
              and [letter for letter, _ in asked("torn")] == ["q", "r", "a", "q"])
        check("remote restore: outside tmux, another dialog looked at once, then left to you",
              [letter for letter, _ in asked("wavering")] == ["a"])
        check("remote restore: outside tmux, no look at a permission prompt", asked("hesitant") == [])
        (m.store / ".remote.json").unlink(missing_ok=True)

        # Remote Control can't run on a long-lived token: Claude Code drops it there some hours after the switch, so at
        # the switch back to a claude.ai account nothing tells which sessions had it (18 to 20/12/2026: it came back in
        # none). The switch to the token sets them aside, those a switch just before took it from too, for the next
        # switch to a claude.ai account.
        for name in ("doubting", "torn", "wavering", "hesitant"):
            records[name].unlink(missing_ok=True)
        service.requests.clear()
        (fake / "log").unlink(missing_ok=True)
        both = [["C-x"], ["C-q"], ["C-x"], ["C-r"]]
        session("halfway", "%33")
        (fake / "panes.json").write_text(json.dumps(panes))
        run("save")
        update("halfway", bridgeSessionId=None, status="waiting", waitingFor="permission prompt")
        session("stayed", "%34")
        session("quiet", "%35", bridge=None)
        session("ended", "%36")
        session("reborn", "%37")
        session("parted")
        service.reconnects.add(pids["parted"])
        service.listens.add(pids["parted"])
        (fake / "panes.json").write_text(json.dumps(panes))
        rc, _ = run("aside")
        run("save", "--model=opus")
        outcomes = restore()[2]
        keys, _, _ = sent()
        check("remote aside: on the token no key for Remote Control, and none said to be off",
              rc == 0 and outcomes == {} and ["C-q"] not in sum(keys.values(), []) and service.requests == [])
        aside = m.store / ".remote-aside.json"
        check("remote aside: private", aside.exists() and aside.stat().st_mode & 0o777 == 0o600)
        for name in ("stayed", "ended", "reborn", "parted"):
            update(name, bridgeSessionId=None)
        update("halfway", status="idle", waitingFor=None)
        # From a token to another one, with Remote Control off everywhere.
        run("aside")
        processes["ended"].kill()
        processes["ended"].wait()
        # The pid of a session that ended, taken by another.
        remembered = json.loads(aside.read_text()) if aside.exists() else {"sessions": []}
        for entry in remembered["sessions"]:
            entry.update(start="1" if entry["pid"] == pids["reborn"] else entry["start"])
        aside.write_text(json.dumps(remembered))
        run("save")
        state = json.loads((m.store / ".remote.json").read_text())["sessions"]
        check("remote save: back on a claude.ai account, the sessions that had Remote Control before the token",
              sorted(s["name"] for s in state if s["remote"]) == ["halfway", "parted", "stayed"]
              and sorted(s["name"] for s in state if not s["remote"]) == ["quiet", "reborn"])
        outcomes = restore()[2]
        keys, _, _ = sent()
        check("remote restore: Remote Control back after the token, in tmux and outside it, then /after-switch",
              all(outcomes.get(name) == "back" for name in ("halfway", "stayed", "parted"))
              and keys.get("%33") == both and keys.get("%34") == both
              and [letter for letter, _ in asked("parted")] == ["q", "r"])
        check("remote restore: /after-switch alone in a session that didn't have Remote Control before the token",
              outcomes.get("quiet") == "told" and keys.get("%35") == both[2:])
        for name in ("halfway", "stayed", "parted"):
            update(name, bridgeSessionId=None)
        run("save")
        state = json.loads((m.store / ".remote.json").read_text())["sessions"]
        check("remote save: at the switch after that, only the sessions that have Remote Control on again",
              len(state) == 5 and not any(s["remote"] for s in state))
        (m.store / ".remote.json").unlink(missing_ok=True)
    finally:
        for process in processes.values():
            process.kill()
            process.wait()
        for name in outside:
            try:
                os.kill(pids[name], 9)
                os.waitpid(pids[name], 0)
            except OSError:
                pass
        for master in masters:
            os.close(master)
        for path in records.values():
            path.unlink(missing_ok=True)
        service.shutdown()
        service.server_close()


def model_checks(m, sessions):
    """After a switch that left a gateway for a claude.ai login (Lucas, 2026-12-11: "take the current model running and
    make the best effort conversion and then change the model in runtime ... if the model didn't change, in case of
    Anthropic -> Anthropic then it simply doesn't change it"): each running session on a model only the gateway serves
    gets /model and the alias of its family at its empty prompt, Yes where Claude Code asks first, and settings.json
    gets back the model the switch gave it. One on an alias or on a model of Anthropic's is left as it is."""
    fake = m.home.parent / "tmux-model"
    fake.mkdir()
    bin_folder = m.home.parent / "bin-model"
    bin_folder.mkdir()
    (bin_folder / "tmux").write_text((pathlib.Path(__file__).parent / "fake-tmux.py").read_text())
    (bin_folder / "tmux").chmod(0o755)
    service = RootService(m.home.parent / "remote-model.sock", sessions)
    threading.Thread(target=service.serve_forever, daemon=True).start()
    env = {**m.env, "PATH": f"{bin_folder}:{m.env['PATH']}", "FAKE_TMUX": str(fake), "CLAUDE_SWITCH_REMOTE_DROP": "3",
           "CLAUDE_SWITCH_REMOTE_BACK": "2", "CLAUDE_SWITCH_REMOTE_WAIT": "12", "CLAUDE_SWITCH_REMOTE_SETTLE": "1",
           "CLAUDE_SWITCH_REMOTE_OFF": "1", "CLAUDE_SWITCH_REMOTE_SOCKET": str(m.home.parent / "remote-model.sock")}
    settings = m.home / ".claude" / "settings.json"
    keybindings = m.home / ".claude" / "keybindings.json"
    keybindings.write_text(json.dumps({"bindings": [{"context": "Chat", "bindings": {
        "ctrl+x ctrl+q": "command:remote-control", "ctrl+x ctrl+r": "command:after-switch"}}]}))
    project = m.home / ".claude" / "projects" / "-work"
    project.mkdir(parents=True)
    told = [["C-x"], ["C-r"]]
    names = ("fixed", "anthropic", "drafting", "cornered", "routed", "busy", "nowhere", "older", "fresh", "switched",
             "changed")
    processes = {name: subprocess.Popen(["sleep", "300"], start_new_session=True) for name in names}
    pids = {name: process.pid for name, process in processes.items()}
    outside = ("elsewhere",)
    masters = []
    for name in outside:
        pid, master = pty.fork()
        if pid == 0:
            try:
                os.execvp("sleep", ["sleep", "300"])
            finally:
                os._exit(127)
        pids[name] = pid
        masters.append(master)
    records, panes, transcripts = {}, {}, {}
    empty = chr(0x276F) + chr(0xA0)
    hint = chr(0x276F) + " Once fixed, resend your message"

    def entry(kind, at, **fields):
        return {"type": kind, "timestamp": iso(at), **fields}

    def request(model, at):
        return entry("api-request", at, querySource="repl_main_thread", params={"model": model})

    def failed(at):
        return entry("assistant", at, isApiErrorMessage=True, isSidechain=False,
                     message={"model": "<synthetic>", "content": [{"type": "text", "text": "There's an issue"}]})

    def session(name, model, pane=None, status="idle", line=empty, x=2, warm=False, writes=None, entries=None):
        pid = pids[name]
        identifier = f"{pid:08d}-0000-4000-8000-{name.encode().hex()[:12].ljust(12, '0')}"
        transcripts[name] = project / f"{identifier}.jsonl"
        at = now_ms() - 60000
        lines = entries if entries is not None else [request(model, at), entry("assistant", at + 10, isSidechain=False,
                                                                               requestedModel=model)]
        transcripts[name].write_text("".join(json.dumps(item) + "\n" for item in lines))
        record = {"pid": pid, "procStart": start_of(pid), "kind": "interactive", "status": status, "name": name,
                  "sessionId": identifier, "statusUpdatedAt": now_ms()}
        if pane:
            record["tmux"] = f"claude-{name}:@1.{pane}"
            panes[pane] = {"pane_pid": pid, "x": x, "y": 40, "mode": "0", "line": line, "hint": line == hint,
                           "record": str(sessions / f"{pid}.json"), "listens": True,
                           "model": {"transcript": str(transcripts[name]), "settings": str(settings), "warm": warm,
                                     **({"writes": writes} if writes else {})}}
        records[name] = sessions / f"{pid}.json"
        records[name].write_text(json.dumps(record))

    def update(name, **fields):
        record = json.loads(records[name].read_text())
        record.update(fields)
        records[name].write_text(json.dumps(record))

    def run(*arguments):
        result = subprocess.run([sys.executable, "-I", str(HELPER), "remote", *arguments], env=env,
                                capture_output=True, text=True, timeout=90)
        return result.returncode, result.stdout

    def restore(busy_until=None):
        later = subprocess.Popen([sys.executable, "-I", str(HELPER), "remote", "restore"], env=env,
                                 stdout=subprocess.PIPE, text=True)
        if busy_until is not None:
            time.sleep(busy_until)
            update("busy", status="idle", statusUpdatedAt=now_ms())
        out, _ = later.communicate(timeout=120)
        return out, {}, [line.split("\t") for line in out.splitlines()]

    def sent():
        log = [json.loads(line) for line in (fake / "log").read_text().splitlines()] if (fake / "log").exists() else []
        keys, statuses = {}, {}
        for item in log:
            if item["args"][0] == "send-keys":
                keys.setdefault(item["args"][2], []).append(item["args"][3:])
                statuses.setdefault(item["args"][2], []).append(item["status"])
        return keys, statuses

    def model_of():
        return json.loads(settings.read_text()).get("model", "none")

    typed = [["-l", "/model opus"], ["Enter"]]
    # Anthropic's accounts run the versions of the gateway: a session keeps its model under the alias of its tier there.
    learned = m.store / ".anthropic.json"
    learned.write_text(json.dumps({"opus": "claude-opus-5-5", "sonnet": "claude-sonnet-5-5", "haiku": "claude-haiku-5-5"}))
    try:
        # The switch left the gateway: settings.json has the model of its family already, as the switch gives it.
        settings.write_text(json.dumps({"env": {"ANTHROPIC_BASE_URL": ""}, "model": "opus[1m]"}))
        # On the gateway's model, where the request after the switch failed: the hint Claude Code shows then at its
        # prompt, and the dialog it opens first while the conversation is cached.
        session("fixed", "vertex_ai/claude-opus-5-5", "%41", line=hint, warm=True)
        # Remote Control stays on through a switch that leaves the account as it was.
        session("anthropic", "claude-opus-5-5", "%42")
        update("anthropic", bridgeSessionId="session_live")
        session("drafting", "vertex_ai/claude-opus-5-5", "%43", line=chr(0x276F) + " fix the tests", x=17)
        session("cornered", "vertex_ai/claude-opus-5-5", "%44", line=chr(0x276F) + " abc")
        session("routed", "router/auto", "%45")
        session("busy", "vertex_ai/claude-sonnet-5-5", "%46", status="busy")
        session("nowhere", "vertex_ai/claude-opus-5-5")
        session("elsewhere", "vertex_ai/claude-haiku-5-5")
        service.movers[pids["elsewhere"]] = transcripts["elsewhere"]
        # Its last turn stopped on an error before the switch, a limit of the gateway say.
        session("older", "vertex_ai/claude-opus-5-5", "%48",
                entries=[request("vertex_ai/claude-opus-5-5", now_ms() - 60000), failed(now_ms() - 30000)])
        # It sent nothing yet: the model settings.json had before the switch is its own.
        session("fresh", None, "%49", entries=[])
        # /model picked another model there since its last request.
        session("switched", None, "%50", entries=[
            request("vertex_ai/claude-opus-5-5", now_ms() - 60000),
            entry("user", now_ms() - 50000, message={"content": "<command-name>/model</command-name>\n"
                                                                "<command-args>sonnet</command-args>"}),
            entry("user", now_ms() - 50000, message={"content": "<local-command-stdout>Set model to `Sonnet 5.5` and "
                                                                "saved as your default</local-command-stdout>"})])
        (fake / "panes.json").write_text(json.dumps(panes))
        rc, _ = run("save", "--model=vertex_ai/claude-opus-5-5[1m]")
        state = {item["name"]: item for item in json.loads((m.store / ".remote.json").read_text())["sessions"]}
        check("remote save --model: every running session, to follow, with the model before and the one now",
              rc == 0 and sorted(state) == sorted(records)
              and all(item["model"] == "due" and item["before"] == "vertex_ai/claude-opus-5-5[1m]"
                      and item["target"] == "opus[1m]" for item in state.values()))
        check("remote save --model: no Remote Control to bring back, and /after-switch only after an error",
              all(item["remote"] is False and item["tell"] is False for item in state.values()))
        # The request the hook woke the session for went out after the switch, with the gateway's model.
        with open(transcripts["fixed"], "a") as handle:
            handle.write(json.dumps(request("vertex_ai/claude-opus-5-5", now_ms())) + "\n")
            handle.write(json.dumps(failed(now_ms())) + "\n")
        out, _, lines = restore(busy_until=4)
        keys, statuses = sent()
        shown = json.loads((fake / "panes.json").read_text())
        check("remote restore: /model and its family at the empty prompt, Yes where Claude Code asks first",
              keys.get("%41", [])[:3] == typed + [["Enter"]] and shown["%41"].get("models") == ["opus"])
        check("remote restore: /after-switch once the model moved, where an error stopped the turn after the switch",
              keys.get("%41", [])[3:] == told)
        check("remote restore: settings.json gets back the model the switch gave it, which /model changed",
              model_of() == "opus[1m]")
        check("remote restore: nothing in a session on a model of Anthropic's", "%42" not in keys)
        check("remote restore: nothing over text typed at the prompt", "%43" not in keys
              and shown["%43"]["line"] == chr(0x276F) + " fix the tests")
        check("remote restore: what it typed before text at the prompt taken back, and never sent",
              keys.get("%44", [])[:2] == [["-l", "/model opus"], ["BSpace"] * len("/model opus")]
              and ["Enter"] not in keys.get("%44", []) and shown["%44"]["line"] == chr(0x276F) + " abc")
        check("remote restore: nothing in a session on a model of the gateway that no Claude names: it stops at its "
              "next request (R9')", "%45" not in keys and not shown["%45"].get("models"))
        check("remote restore: a busy session moves once it waits at its prompt",
              keys.get("%46") == [["-l", "/model sonnet"], ["Enter"]] and set(statuses.get("%46", [])) == {"idle"})
        check("remote restore: outside tmux the root service runs /model",
              [(request[4], alias) for request, (_, alias) in zip(
                  [request for request in service.requests if request[0] == pids["elsewhere"]],
                  [item for item in service.emails if item[0] == pids["elsewhere"]])] == [("m", "haiku")])
        check("remote restore: no /after-switch where the turn stopped before the switch",
              keys.get("%48") == typed)
        check("remote restore: a session that sent nothing yet runs on the model settings.json had before, typed "
              "without [1m]", keys.get("%49") == typed)
        check("remote restore: nothing where /model picked a model of the login since", "%50" not in keys)
        stuck = sorted(name for outcome, name in lines if outcome == "stuck")
        check("remote restore: stuck where the gateway's model stays, nothing reaches it or text waits at the prompt",
              stuck == ["cornered", "drafting", "nowhere"])
        check("remote restore: nothing left", not (m.store / ".remote.json").exists())

        # A switch to another claude.ai account: the model first, then /after-switch, which goes to every session.
        for path in records.values():
            path.unlink(missing_ok=True)
        records.clear()
        (fake / "log").unlink(missing_ok=True)
        settings.write_text(json.dumps({"model": "opus[1m]"}))
        session("fixed", "vertex_ai/claude-opus-5-5", "%41")
        session("anthropic", "claude-opus-5-5", "%42")
        (fake / "panes.json").write_text(json.dumps(panes))
        run("save")
        run("save", "--model=")
        state = {item["name"]: item for item in json.loads((m.store / ".remote.json").read_text())["sessions"]}
        check("remote save --model after a save: Remote Control and /after-switch kept, the model to follow too",
              all(item["tell"] is True and item["model"] == "due" and item["before"] is None
                  for item in state.values()))
        for name in ("fixed", "anthropic"):
            update(name, bridgeSessionId=None)
        restore()
        keys, _ = sent()
        check("remote restore: /model before /after-switch", keys.get("%41") == typed + told)
        check("remote restore: /after-switch alone where the model stays", keys.get("%42") == told)
        check("remote restore: settings.json gets back the model the switch gave it", model_of() == "opus[1m]")

        # The model of settings.json changed since /model, by you or another program: it stays.
        for path in records.values():
            path.unlink(missing_ok=True)
        records.clear()
        (fake / "log").unlink(missing_ok=True)
        session("changed", "vertex_ai/claude-opus-5-5", "%47", writes="haiku")
        (fake / "panes.json").write_text(json.dumps(panes))
        run("save", "--model=")
        restore()
        keys, _ = sent()
        check("remote restore: settings.json kept where something else changed it since /model",
              keys.get("%47") == typed and model_of() == "haiku")

        # A switch to a gateway key whose own model is another, by hand as by rotation (Lucas, 2026-12-17: the default is
        # the model new sessions start on, nothing else): no session moves to it, each keeps its model under the key's
        # name for it. What it would do comes first, as --dry-run asks it, while settings.json still has the model before.
        for path in records.values():
            path.unlink(missing_ok=True)
        records.clear()
        (fake / "log").unlink(missing_ok=True)
        key = m.store / "key_proxy.json"
        key.write_text(json.dumps({"kind": "key", "name": "proxy", "id": "kproxy", "env": {
            "ANTHROPIC_AUTH_TOKEN": "sk-proxy-0123456789", "ANTHROPIC_BASE_URL": "https://gateway.example",
            "ANTHROPIC_DEFAULT_MODEL": "openai/gpt-6.2-sol", "ANTHROPIC_DEFAULT_OPUS_MODEL": "vertex_ai/claude-opus-5-5",
            "ANTHROPIC_DEFAULT_HAIKU_MODEL": "vertex_ai/claude-haiku-5-5"}}))
        gpt = "openai/gpt-6.2-sol"
        settings.write_text(json.dumps({"model": "opus"}))
        session("fixed", "claude-opus-5-5", "%41")
        session("anthropic", gpt, "%42")
        session("routed", "bedrock/claude-opus-5-5", "%45")
        session("nowhere", "claude-opus-5-5")
        session("elsewhere", "claude-opus-5-5")
        (fake / "panes.json").write_text(json.dumps(panes))
        rc, out = run("would", f"--account={key}")
        would = {item["name"]: item for item in json.loads(out or "[]")}
        check("remote would: each running session, where it runs, the model it runs and the key's name for it",
              rc == 0 and would.get("fixed") == {"name": "fixed", "where": "terminal", "reached": True,
                                                 "from": "claude-opus-5-5", "to": "opus", "stops": False}
              and would.get("routed", {}).get("to") == "opus")
        check("remote would: no session to the key's own model, one on it already stays too, and none stops",
              all(item["to"] != gpt and item["stops"] is False for item in would.values())
              and would.get("anthropic", {}).get("to", 0) is None)
        rc, out = run("would")
        would = {item["name"]: item for item in json.loads(out or "[]")}
        check("remote would: to a login, a session on GPT stops at its next request, one on Opus goes on",
              rc == 0 and would.get("anthropic", {}).get("to", 0) is None and would["anthropic"]["stops"] is True
              and would.get("fixed", {}).get("to", 0) is None and would["fixed"]["stops"] is False)
        check("remote would: outside tmux, reached through the root service where the session has a terminal",
              would.get("elsewhere", {}).get("reached") is True and would.get("nowhere", {}).get("reached") is False)
        check("remote would: nothing remembered", not (m.store / ".remote.json").exists())
        for name in ("nowhere", "elsewhere"):
            records.pop(name).unlink()
        settings.write_text(json.dumps({"model": gpt}))
        rc, _ = run("save", "--model=opus", f"--account={key}")
        remote = m.store / ".remote.json"
        state = {item["name"]: item for item in json.loads(remote.read_text())["sessions"]} if remote.exists() else {}
        check("remote save: each session to follow, on the key", rc == 0 and len(state) == 3
              and all(item["account"] == str(key) and "move" not in item for item in state.values()))
        restore()
        keys, _ = sent()
        check("remote restore: no session moved to the key's own model, Anthropic's Opus under the key's name",
              keys.get("%41") == [["-l", "/model opus"], ["Enter"]] and "%42" not in keys)
        check("remote restore: a model of another gateway's route under the key's name",
              keys.get("%45") == [["-l", "/model opus"], ["Enter"]])
        check("remote restore: settings.json keeps the key's own model for new sessions", model_of() == gpt)

        # The same model under another name, a gateway's and a login's: each session keeps its own, as between two logins.
        for path in records.values():
            path.unlink(missing_ok=True)
        records.clear()
        (fake / "log").unlink(missing_ok=True)
        settings.write_text(json.dumps({"model": "opus[1m]"}))
        session("busy", "vertex_ai/claude-sonnet-5-5", "%46")
        (fake / "panes.json").write_text(json.dumps(panes))
        run("save", "--model=vertex_ai/claude-opus-5-5[1m]")
        restore()
        keys, _ = sent()
        check("remote restore: a gateway's Sonnet under the login's alias, not the model new sessions start on",
              keys.get("%46") == [["-l", "/model sonnet"], ["Enter"]])

        # Rotation onto the key: a session keeps its model where the key takes that name, and elsewhere takes the key's
        # name for it, from a subscription as from another gateway, whose route is its own (Lucas, 2026-12-17: "if with
        # subscription is claude-sonnet-5.5 it will change to vertex.../claude-sonnet-5.5").
        for path in records.values():
            path.unlink(missing_ok=True)
        records.clear()
        (fake / "log").unlink(missing_ok=True)
        settings.write_text(json.dumps({"model": "vertex_ai/claude-opus-5-5"}))
        session("fixed", "claude-opus-5-5", "%41")
        session("anthropic", "vertex_ai/claude-opus-5-5", "%42")
        session("routed", "bedrock/claude-opus-5-5", "%45")
        (fake / "panes.json").write_text(json.dumps(panes))
        run("save", "--model=opus", f"--account={key}")
        restore()
        keys, _ = sent()
        check("remote restore: rotation onto a key, nothing where the key takes the session's model as it is",
              "%42" not in keys)
        check("remote restore: rotation onto a key, the key's name for Anthropic's Opus of a subscription",
              keys.get("%41") == [["-l", "/model opus"], ["Enter"]])
        check("remote restore: rotation onto a key, the alias of its tier for that model on another gateway's route",
              keys.get("%45") == [["-l", "/model opus"], ["Enter"]])

        # Another version (dev-ai's model sets, R9', Q2): a session keeps its own, under Anthropic's own name for it on
        # a login whose opus is newer, and gets nothing on a key that doesn't serve it: it stops at its next request.
        for path in records.values():
            path.unlink(missing_ok=True)
        records.clear()
        (fake / "log").unlink(missing_ok=True)
        learned.write_text(json.dumps({"opus": "claude-opus-5-6"}))
        settings.write_text(json.dumps({"model": "claude-opus-5-5"}))
        session("fixed", "vertex_ai/claude-opus-5-5", "%41")
        session("routed", "openai/gpt-6.2-sol", "%45")
        (fake / "panes.json").write_text(json.dumps(panes))
        run("save", "--model=vertex_ai/claude-opus-5-5")
        restore()
        keys, _ = sent()
        check("remote restore: rotation to a login whose opus is newer, Anthropic's own name of the session's version",
              keys.get("%41") == [["-l", "/model claude-opus-5-5"], ["Enter"]])
        check("remote restore: rotation to a login, nothing in a session on a model no Claude names", "%45" not in keys)
        for path in records.values():
            path.unlink(missing_ok=True)
        records.clear()
        (fake / "log").unlink(missing_ok=True)
        settings.write_text(json.dumps({"model": "opus"}))
        session("fixed", "claude-opus-5-6", "%41")
        (fake / "panes.json").write_text(json.dumps(panes))
        run("save", "--model=opus", f"--account={key}")
        restore()
        keys, _ = sent()
        check("remote restore: rotation onto a key without the session's version, nothing typed", "%41" not in keys)

        # /model asks the account whether it has the model: typed before the session took in the next key it failed on
        # the one left, "API error: 422 Budget has been exceeded ... model not changed" (2027-01-01).
        for path in records.values():
            path.unlink(missing_ok=True)
        records.clear()
        (fake / "log").unlink(missing_ok=True)
        session("fixed", "vertex_ai/claude-opus-5-5", "%41")
        (fake / "panes.json").write_text(json.dumps(panes))
        took_in = now_ms() + 2500
        run("save", "--model=", "--moved", f"--from={took_in}")
        restore()
        keys, _ = sent()
        first = min((item["at"] * 1000 for item in map(json.loads, (fake / "log").read_text().splitlines())
                     if item["args"][0] == "send-keys"), default=0) if (fake / "log").exists() else 0
        check("remote restore: /model once the session took in the next key",
              keys.get("%41", [])[:2] == [["-l", "/model claude-opus-5-5"], ["Enter"]] and first >= took_in)
    finally:
        for process in processes.values():
            process.kill()
            process.wait()
        for name in outside:
            try:
                os.kill(pids[name], 9)
                os.waitpid(pids[name], 0)
            except OSError:
                pass
        for master in masters:
            os.close(master)
        for path in records.values():
            path.unlink(missing_ok=True)
        service.shutdown()
        service.server_close()


def waiter_checks(m, sessions):
    """The waiter of claude-switch in a session, share/wake.sh, which Claude Code runs at the start of the session and at
    the end of each turn, takes /after-switch in place of Ctrl+X Ctrl+R: the words of its skill, without the frontmatter,
    on the FIFO it waits on, in tmux and outside tmux where no key reaches the session (Lucas, 2026-12-12: "If it works
    then you can implement it. It should work with yepanywhere as well"). A session Claude Code keeps no record of, one of
    Yep Anywhere, is known by its waiter alone, and gets it once an error of the API stopped its last turn. Where no
    waiter waits, the keys as before, and Ctrl+X Ctrl+R taken by the user turns both off."""
    fake = m.home.parent / "tmux-wake"
    fake.mkdir()
    bin_folder = m.home.parent / "bin-wake"
    bin_folder.mkdir()
    (bin_folder / "tmux").write_text((pathlib.Path(__file__).parent / "fake-tmux.py").read_text())
    (bin_folder / "tmux").chmod(0o755)
    service = RootService(m.home.parent / "remote-wake.sock", sessions)
    threading.Thread(target=service.serve_forever, daemon=True).start()
    env = {**m.env, "PATH": f"{bin_folder}:{m.env['PATH']}", "FAKE_TMUX": str(fake), "CLAUDE_SWITCH_REMOTE_DROP": "3",
           "CLAUDE_SWITCH_REMOTE_BACK": "2", "CLAUDE_SWITCH_REMOTE_WAIT": "12", "CLAUDE_SWITCH_REMOTE_SETTLE": "1",
           "CLAUDE_SWITCH_REMOTE_OFF": "1", "CLAUDE_SWITCH_REMOTE_SOCKET": str(m.home.parent / "remote-wake.sock")}
    wake = m.store / ".wake"
    wake.mkdir(mode=0o700, exist_ok=True)
    project = m.home / ".claude" / "projects" / "-wake"
    project.mkdir(parents=True)
    keybindings = m.home / ".claude" / "keybindings.json"
    message = m.home / ".claude" / "skills" / "after-switch" / "SKILL.md"
    bound = {"ctrl+x ctrl+q": "command:remote-control", "ctrl+x ctrl+r": "command:after-switch"}
    keybindings.write_text(json.dumps({"bindings": [{"context": "Chat", "bindings": bound}]}))
    message.parent.mkdir(parents=True, exist_ok=True)
    message.write_text("---\ndescription: my words\ndisable-model-invocation: true\n---\n\nCarry on after the switch."
                       "\nSecond line.\n")
    words = b"tell\nCarry on after the switch.\nSecond line.\0"
    pressed, told = [["C-x"], ["C-q"]], [["C-x"], ["C-r"]]
    recorded = ("paned", "linked", "loose", "keyless", "stale", "busy", "chosen")
    unrecorded = ("stopped", "finished", "fresh", "erred")
    processes = {name: subprocess.Popen(["sleep", "300"], start_new_session=True) for name in recorded + unrecorded}
    pids = {name: process.pid for name, process in processes.items()}
    records, panes, readers, handed = {}, {}, {}, {}
    guard = threading.Lock()
    done = threading.Event()
    empty = chr(0x276F) + chr(0xA0)

    def identifier(name):
        return f"{pids[name]:08d}-0000-4000-8000-{name.encode().hex()[:12].ljust(12, '0')}"

    def transcript(name, *entries):
        with open(project / f"{identifier(name)}.jsonl", "a") as handle:
            for item in entries:
                handle.write(json.dumps(item) + "\n")

    def prompt(at):
        return {"type": "user", "timestamp": iso(at), "isSidechain": False, "message": {"content": "go on"}}

    def reply(at):
        return {"type": "assistant", "timestamp": iso(at), "isSidechain": False,
                "message": {"content": [{"type": "text", "text": "Done."}]}}

    def failed(at):
        return {"type": "assistant", "timestamp": iso(at), "isApiErrorMessage": True, "isSidechain": False,
                "message": {"model": "<synthetic>", "content": [{"type": "text", "text": "You've hit your limit"}]}}

    def session(name, pane=None, bridge=None, status="idle"):
        pid = pids[name]
        record = {"pid": pid, "procStart": start_of(pid), "kind": "interactive", "status": status, "name": name,
                  "sessionId": identifier(name), "bridgeSessionId": bridge, "statusUpdatedAt": now_ms() - 60000}
        if pane:
            record["tmux"] = f"claude-{name}:@1.{pane}"
            panes[pane] = {"pane_pid": pid, "x": 2, "y": 40, "mode": "0", "line": empty,
                           "record": str(sessions / f"{pid}.json"), "reconnects": True, "listens": True}
        records[name] = sessions / f"{pid}.json"
        records[name].write_text(json.dumps(record))

    def update(name, **fields):
        record = json.loads(records[name].read_text())
        record.update(fields)
        records[name].write_text(json.dumps(record))

    def waiter(name, reading=True, pid=None, start=None):
        """The files the waiter of the session NAME keeps: its record and the FIFO it waits on, which this suite reads."""
        pid = pid or pids[name]
        start = start or start_of(pid)
        with guard:
            if name in readers:
                os.close(readers.pop(name)[0])
        (wake / f"{pid}-{start}.fifo").unlink(missing_ok=True)
        (wake / f"{pid}-{start}.json").write_text(json.dumps({
            "pid": pid, "start": start, "sessionId": identifier(name) if name in pids else None,
            "transcript": None, "cwd": f"/work/{name}", "entrypoint": "sdk-ts"}))
        fifo = wake / f"{pid}-{start}.fifo"
        os.mkfifo(fifo, 0o600)
        if reading:
            with guard:
                readers[name] = (os.open(fifo, os.O_RDONLY | os.O_NONBLOCK), fifo)

    def waiters():
        """Does what a waiter does once it read its words: they wake the session, which starts a turn, and it's gone."""
        while not done.is_set():
            with guard:
                for name, (descriptor, fifo) in list(readers.items()):
                    try:
                        data = os.read(descriptor, 65536)
                    except BlockingIOError:
                        continue
                    if not data:
                        continue
                    handed[name] = handed.get(name, b"") + data
                    os.close(descriptor)
                    del readers[name]
                    fifo.unlink(missing_ok=True)
                    fifo.with_suffix(".json").unlink(missing_ok=True)
                    if name in records and records[name].exists():
                        update(name, statusUpdatedAt=now_ms())
            time.sleep(0.05)

    def run(*arguments):
        result = subprocess.run([sys.executable, "-I", str(HELPER), "remote", *arguments], env=env,
                                capture_output=True, text=True, timeout=90)
        return result.returncode, result.stdout

    def restore():
        out = run("restore")[1]
        return {name: outcome for outcome, name in (line.split("\t") for line in out.splitlines())}, out

    def sent():
        log = [json.loads(line) for line in (fake / "log").read_text().splitlines()] if (fake / "log").exists() else []
        keys = {}
        for item in log:
            if item["args"][0] == "send-keys":
                keys.setdefault(item["args"][2], []).append(item["args"][3:])
        return keys

    def remembered():
        return {item["pid"]: item for item in json.loads((m.store / ".remote.json").read_text())["sessions"]}

    watcher = threading.Thread(target=waiters, daemon=True)
    watcher.start()
    try:
        rc, _, _ = m.run("sessions")
        check("sessions: none yet", rc == 1)
        waiter("fresh")
        rc, _, _ = m.run("sessions")
        check("sessions: one Claude Code keeps no record of, open while its waiter waits", rc == 0)
        session("paned", "%61")
        session("linked", "%62", bridge="session_old")
        # No pane, no terminal of its own: no key reaches it.
        session("loose")
        session("keyless", "%63")
        session("stale", "%64")
        session("busy", "%65", status="busy")
        for name in ("paned", "linked", "loose", "busy"):
            waiter(name)
        # Its waiter is gone, its FIFO stayed.
        waiter("stale", reading=False)
        # Sessions of Yep Anywhere: Claude Code keeps no record of them in ~/.claude/sessions.
        transcript("stopped", prompt(now_ms() - 3 * HOUR), failed(now_ms() - 3 * HOUR + 1000))
        transcript("finished", prompt(now_ms() - HOUR), reply(now_ms() - HOUR + 1000))
        for name in ("stopped", "finished"):
            waiter(name)
        # The files of a waiter whose process is gone.
        gone = subprocess.Popen(["true"])
        gone.wait()
        waiter("gone", reading=False, pid=gone.pid, start="1")
        (fake / "panes.json").write_text(json.dumps(panes))
        rc, _ = run("save")
        state = remembered()
        plain = {pids[name] for name in ("stopped", "finished", "fresh")}
        check("remote save: a session Claude Code keeps no record of, known by its waiter, without Remote Control",
              rc == 0 and plain <= set(state) and all(state[pid].get("waiter") is True and state[pid]["remote"] is False
                                                     and state[pid]["pane"] is None for pid in plain))
        check("remote save: nothing of a waiter whose process is gone", gone.pid not in state)
        check("remote save: a session with its record stays as the record says",
              not state[pids["paned"]].get("waiter") and state[pids["paned"]]["pane"] == "%61"
              and state[pids["linked"]]["remote"] is True)
        update("linked", bridgeSessionId=None)
        outcomes, out = restore()
        keys = sent()
        check("remote restore: /after-switch handed to the waiter in tmux, the words of its skill, and no key",
              handed.get("paned") == words and "%61" not in keys and outcomes.get("paned") == "told")
        check("remote restore: Remote Control by its key, then /after-switch handed to the waiter",
              keys.get("%62") == pressed and handed.get("linked") == words and outcomes.get("linked") == "back")
        check("remote restore: outside tmux, where no key reaches the session, handed to its waiter",
              handed.get("loose") == words and outcomes.get("loose") == "told"
              and not [request for request in service.requests if request[0] == pids["loose"]])
        check("remote restore: where no waiter waits, the key as before", keys.get("%63") == told)
        check("remote restore: a FIFO nobody waits on, the key as before, and the waiter's files go",
              keys.get("%64") == told and not list(wake.glob(f"{pids['stale']}-*")))
        check("remote restore: nothing to a session busy with a turn", "busy" not in handed and "%65" not in keys)
        check("remote restore: a session Claude Code keeps no record of, whose last turn an error stopped, gets it",
              handed.get("stopped") == words and outcomes.get(f"/work/stopped") == "told")
        check("remote restore: nothing to one whose last turn ended on a reply, or that has none yet",
              "finished" not in handed and "fresh" not in handed)
        check("remote restore: nothing left", not (m.store / ".remote.json").exists())

        # Ctrl+X Ctrl+R taken by the user turns /after-switch off, through a waiter too.
        handed.clear()
        (fake / "log").unlink(missing_ok=True)
        keybindings.write_text(json.dumps({"bindings": [{"context": "Chat", "bindings": {"ctrl+x ctrl+r": None}}]}))
        session("chosen", "%66")
        waiter("chosen")
        waiter("stopped")
        (fake / "panes.json").write_text(json.dumps(panes))
        run("save")
        restore()
        check("remote restore: with Ctrl+X Ctrl+R the user's, no /after-switch through a waiter either",
              handed == {} and "%66" not in sent())

        # A switch that left a gateway for a login: a session Claude Code keeps no record of gets /after-switch only
        # once an error stopped its turn since the switch, and its model is Yep Anywhere's to move.
        keybindings.write_text(json.dumps({"bindings": [{"context": "Chat", "bindings": bound}]}))
        for name in ("chosen", "stopped"):
            with guard:
                descriptor, fifo = readers.pop(name, (None, None))
            if descriptor is not None:
                os.close(descriptor)
                fifo.unlink(missing_ok=True)
                fifo.with_suffix(".json").unlink(missing_ok=True)
        records.pop("chosen").unlink()
        transcript("erred", prompt(now_ms() - HOUR), reply(now_ms() - HOUR + 1000))
        waiter("erred")
        waiter("stopped")
        run("save", "--model=vertex_ai/claude-opus-5-5")
        erred = remembered().get(pids["erred"], {})
        check("remote save --model: no model to follow in a session Claude Code keeps no record of",
              erred.get("waiter") is True and erred.get("model") is None and erred.get("tell") is False)
        rc, out = run("would")
        would = {item["name"]: item for item in json.loads(out or "[]")}
        check("remote would: a session known by its waiter alone runs in Yep Anywhere, out of claude-switch's reach",
              rc == 0 and would.get("/work/erred", {}).get("where") == "yep-anywhere"
              and would["/work/erred"]["reached"] is False and isinstance(would["/work/erred"]["stops"], bool))
        transcript("erred", prompt(now_ms()), failed(now_ms() + 10))
        outcomes, out = restore()
        check("remote restore: an error after the switch, /after-switch handed over", handed.get("erred") == words)
        check("remote restore: an error before the switch, nothing", "stopped" not in handed)
        check("remote restore: never stuck on a model a session of Yep Anywhere moves itself",
              not {f"stuck\t/work/{name}" for name in ("erred", "stopped")} & set(out.splitlines()))
    finally:
        done.set()
        watcher.join(timeout=5)
        for descriptor, _ in readers.values():
            os.close(descriptor)
        for process in processes.values():
            process.kill()
            process.wait()
        for path in records.values():
            path.unlink(missing_ok=True)
        for path in wake.iterdir():
            path.unlink()
        service.shutdown()
        service.server_close()


def carry_on_checks(m, sessions):
    """Who gets /after-switch where no Remote Control comes back, after a switch to a long-lived token or a key, and once
    the account in use has room again without one (Lucas, 2026-12-23: "I want that claude-switch switch the long live
    token as well, just skip the remote"): the sessions with work to carry on, through their waiters, one of Yep Anywhere
    known by its waiter alone too."""
    fake = m.home.parent / "carry-tmux"
    fake.mkdir()
    env = {**m.env, "PATH": f"{fake}:{os.environ['PATH']}", "FAKE_TMUX": str(fake),
           "CLAUDE_SWITCH_REMOTE_SETTLE": "0.2", "CLAUDE_SWITCH_REMOTE_BACK": "1", "CLAUDE_SWITCH_REMOTE_WAIT": "3",
           "CLAUDE_SWITCH_REMOTE_SOCKET": str(m.home.parent / "carry.sock")}
    service, masters = None, []
    (fake / "tmux").symlink_to(pathlib.Path(__file__).resolve().parent / "fake-tmux.py")
    wake = m.store / ".wake"
    wake.mkdir(mode=0o700, exist_ok=True)
    project = m.home / ".claude" / "projects" / "-carry"
    project.mkdir(parents=True)
    settings = m.home / ".claude" / "settings.json"
    settings.write_text(json.dumps({"model": "opus"}))
    (m.home / ".claude" / "keybindings.json").unlink(missing_ok=True)
    remote = m.store / ".remote.json"
    woken = m.store / ".woken"
    processes, readers, records, panes = {}, {}, [], {}
    stop_and_wait = "Stop and wait for limit to reset"

    def identifier(name):
        return f"{processes[name].pid:08d}-0000-4000-8000-{name.encode().hex()[:12].ljust(12, '0')}"

    def entry(kind, at, text, **fields):
        return {"type": kind, "timestamp": iso(at), "isSidechain": False,
                "message": {"content": [{"type": "text", "text": text}]}, **fields}

    def failed(at, error="rate_limit", text="You've hit your weekly limit", resets=None, limit="seven_day"):
        noted = {"quotaLimits": {"status": "rejected", "resetsAt": resets // 1000, "rateLimitType": limit}} if resets else {}
        return entry("assistant", at, text, isApiErrorMessage=True, error=error, **noted)

    def news(at, text="<task-notification>\n<task-id>a1</task-id>\n<status>failed</status>"):
        return entry("user", at, text, origin={"kind": "task-notification", "producer": "session-task"})

    def asked(at):
        """What Claude Code writes as a request goes out."""
        return {"type": "api-request", "timestamp": iso(at), "querySource": "repl_main_thread"}

    def said(at, text):
        return {"type": "system", "subtype": "informational", "timestamp": iso(at), "content": text}

    def session(name, *entries, status="idle", record=True, pane=None, menu=None, waiting=None):
        """A session of the terminal, or with RECORD False one of Yep Anywhere, whose waiter waits. In a tmux PANE it may
        show the menu of a usage limit, MENU says how. WAITING is what a session that waits waits for."""
        # On a terminal of its own, as every session outside tmux.
        master, slave = os.openpty()
        masters.append(master)
        processes[name] = subprocess.Popen(["setsid", "--ctty", "sleep", "300"], stdin=slave)
        os.close(slave)
        while pathlib.Path(f"/proc/{processes[name].pid}/comm").read_text() != "sleep\n":
            time.sleep(0.01)
        pid, start = processes[name].pid, start_of(processes[name].pid)
        (project / f"{identifier(name)}.jsonl").write_text("".join(json.dumps(item) + "\n" for item in entries))
        if record:
            records.append(sessions / f"{pid}.json")
            records[-1].write_text(json.dumps({
                "pid": pid, "procStart": start, "kind": "interactive", "status": status, "name": name,
                "sessionId": identifier(name), "bridgeSessionId": None, "statusUpdatedAt": now_ms() - 60000,
                **({"waitingFor": waiting} if waiting else {}),
                **({"tmux": f"claude-{name}:@1.{pane}"} if pane else {})}))
        if pane:
            panes[pane] = {"pane_pid": pid, "x": 2, "y": 40, "line": chr(0x276F) + chr(0xA0),
                           "record": str(sessions / f"{pid}.json"),
                           **({"menu": {"open": True, "chosen": 0, "rows": [
                               stop_and_wait, "Wait here, then continue automatically at Dec 26, 12:45pm",
                               "Upgrade your plan"], **menu}} if menu is not None else {})}
            (fake / "panes.json").write_text(json.dumps(panes))
        (wake / f"{pid}-{start}.json").write_text(json.dumps({
            "pid": pid, "start": start, "sessionId": identifier(name), "cwd": f"/work/{name}"}))
        os.mkfifo(wake / f"{pid}-{start}.fifo", 0o600)
        readers[name] = os.open(wake / f"{pid}-{start}.fifo", os.O_RDONLY | os.O_NONBLOCK)

    def run(*arguments):
        result = subprocess.run([sys.executable, "-I", str(HELPER), "remote", *arguments], env=env, capture_output=True,
                                text=True, timeout=90)
        return result.returncode

    def told(**changes):
        """Hands over what was remembered, and says who got the words. What restore printed goes in LINES."""
        lines[:] = []
        if remote.exists():
            result = subprocess.run([sys.executable, "-I", str(HELPER), "remote", "restore"], env={**env, **changes},
                                    text=True, capture_output=True, timeout=90)
            lines[:] = [line for line in result.stdout.splitlines() if not line.startswith("told\t")]
        got = set()
        for name, descriptor in readers.items():
            try:
                if os.read(descriptor, 65536).startswith(b"tell\n"):
                    got.add(name)
            except BlockingIOError:
                pass
        remote.unlink(missing_ok=True)
        return got

    now, lines = now_ms(), []
    left = m.account("left", "left@example.com", "default_claude_max_5x", "L-token")
    active = m.key("carry", {"CLAUDE_CODE_OAUTH_TOKEN": "C-token"})

    def read(file, window=10, week=40, at=None, resets=None):
        path = m.store / ".usage" / f"{pathlib.Path(file).stem}.json"
        path.parent.mkdir(mode=0o700, exist_ok=True)
        path.write_text(json.dumps({"at": at or now_ms(), "source": "headers", "error": None, "scoped": [],
                                    "weekly": {"used": week, "resets": now + 3 * DAY},
                                    "window": {"used": window, "resets": resets or now + 2 * HOUR}}))

    try:
        for path in sessions.glob("*.json"):
            path.unlink()
        old = now - 3 * HOUR
        session("limited", failed(old))
        # The news of a subagent that stopped with it came after, and waits for the next turn.
        session("helped", failed(old), news(old + 50))
        session("spent", failed(old, "unknown", "API Error: 422 Budget has been exceeded! Key=team Max budget: 500.0"))
        session("suspended", failed(old, "account_on_hold", "Your account is on hold"))
        session("finished", entry("assistant", now - 2 * HOUR, "Done."))
        session("wrapped", entry("assistant", now - 3 * 60000, "I stop here. What is left: the tests."))
        session("broken", failed(old, "invalid_request", "thinking.budget_tokens must be lower than max_tokens"))
        session("busy", failed(old), status="busy")
        session("yep", failed(old), news(old + 50), record=False)
        # Its own hook woke it a moment ago: the turn that carries on runs already.
        session("woken", failed(now - 4000), news(now - 1000, "<task-notification>\n<summary>Stop hook feedback</summary>"),
                record=False)
        session("replied", entry("assistant", now - 60000, "Done."), record=False)
        stopped = {"limited", "helped", "spent", "suspended", "yep"}
        read(left, window=100)
        rc = run("save", "--model=opus", "--moved", f"--left={left}")
        check("remote save --moved: a session an error of the account left stopped carries on, however long ago, and one that "
              "may have wrapped up at its 5-hour limit", rc == 0 and told() == stopped | {"wrapped"})
        read(left, window=60)
        run("save", "--model=opus", "--moved", f"--left={left}")
        check("remote save --moved: no wrap-up where the 5 hours of the account left had room", told() == stopped)
        run("save", "--model=opus")
        check("remote save --model: the model changed and not the account, none is told of an older error", told() == set())
        run("save")
        check("remote save: before a switch to a claude.ai account every one at its prompt is told, as before",
              told() == stopped | {"finished", "wrapped", "broken"})

        # The account in use has room again without a switch: its limit reset, or a reset was given back early.
        read(active)
        rc = run("again", f"--account={active}")
        check("remote again: the sessions an error of their account stopped, once it has room", rc == 0 and told() == stopped)
        check("remote again: each wake noted, as the hook does",
              all(len((woken / identifier(name)).read_text().split()) == 1 for name in stopped)
              and not (woken / identifier("finished")).exists())
        read(active, at=old - 1000)
        check("remote again: a reading from before the error says nothing of it", run("again", f"--account={active}") == 1)
        read(active, week=100)
        check("remote again: nothing while the account has no room", run("again", f"--account={active}") == 1)
        read(active, window=100)
        check("remote again: nor while its 5 hours are used up", run("again", f"--account={active}") == 1)
        read(active)
        refused = m.store / ".usage" / f"{pathlib.Path(active).stem}.refused.json"
        refused.write_text(json.dumps({"until": now_ms() + HOUR, "reason": "rate_limit", "at": now_ms(), "limits": []}))
        check("remote again: nor while it is refused", run("again", f"--account={active}") == 1)
        refused.unlink()
        settings.write_text(json.dumps({"model": "opus", "autoContinueAtUsageLimit": False}))
        check("remote again: nothing where the user turned going on at a reset off", run("again", f"--account={active}") == 1)
        settings.write_text(json.dumps({"model": "opus"}))
        check("remote again: nothing without an account", run("again") == 1)
        for name in ("limited", "helped", "spent", "suspended", "yep"):
            (woken / identifier(name)).write_text("".join(f"{now_ms() - hours * HOUR}\n" for hours in (1, 2, 5)))
        check("remote again: a session woken 3 times within 6 hours is left alone", run("again", f"--account={active}") == 1)
        (woken / identifier("limited")).write_text("".join(f"{now_ms() - hours * HOUR}\n" for hours in (1, 2, 7)))
        check("remote again: and taken up once one of them is older", run("again", f"--account={active}") == 0
              and told() == {"limited"})

        # Claude Code opens a menu in a terminal at a limit that resets more than 24 hours later: the session waits there,
        # and what wakes it waits behind it (2026-12-23). Enter on its first row closes it.
        def shown(pane):
            return json.loads((fake / "panes.json").read_text())[pane]

        menus = {"%1": ("menu", {}), "%2": ("menu-moved", {"chosen": 1}),
                 "%3": ("menu-quoted", {"above": "  What do you want to do?\n  " + chr(0x276F) + " 1. " + stop_and_wait})}
        for pane, (name, menu) in menus.items():
            session(name, failed(now_ms() - 5000), status="waiting", waiting="dialog open", pane=pane, menu=menu)
        # Another dialog open below what the conversation says of the menu, and a permission prompt.
        session("other-dialog", failed(now_ms() - 5000), status="waiting", waiting="dialog open", pane="%4", menu={
            "above": "  What do you want to do?\n  " + chr(0x276F) + " 1. " + stop_and_wait, "rows": ["Yes", "No"]})
        session("permission", failed(now_ms() - 5000), status="waiting", waiting="permission prompt", pane="%5",
                menu={})
        # A reply ended its last turn: the user opened the menu.
        session("opened-by-hand", entry("assistant", now_ms() - 5000, "Done."), status="waiting", waiting="dialog open",
                pane="%6", menu={})
        session("menu-outside", failed(now_ms() - 5000), status="waiting", waiting="dialog open")
        (woken / identifier("limited")).write_text("".join(f"{now_ms() - hours * HOUR}\n" for hours in (1, 2, 5)))
        read(active)
        # The menu closes before the words go: a busy computer needs more time for both than the 3 seconds of env.
        patient = {"CLAUDE_SWITCH_REMOTE_WAIT": "15"}
        rc = run("again", f"--account={active}")
        got = told(**patient)
        check("remote again: the menu of a limit left by its Stop and wait, then the session goes on", rc == 0
              and shown("%1").get("picked") == stop_and_wait and "menu" in got)
        check("remote again: also below the same words in the conversation", shown("%3").get("picked") == stop_and_wait
              and "menu-quoted" in got)
        check("remote again: the menu on another row stays, the user is there", "picked" not in shown("%2")
              and "menu-moved" not in got)
        check("remote again: another dialog and a permission prompt stay", "picked" not in shown("%4")
              and "picked" not in shown("%5") and not {"other-dialog", "permission"} & got)
        check("remote again: a menu the user opened stays", "picked" not in shown("%6") and "opened-by-hand" not in got)
        check("remote restore: no key but Enter in a menu", not any("astray" in shown(pane) for pane in panes))
        check("remote restore: names a session at the menu that nothing reaches",
              lines == ["menu\tmenu-outside"] and "menu-outside" not in got)
        # Outside tmux the service of root leaves it, once it's installed. It looks once at a dialog, and says when it is
        # another one.
        service = RootService(m.home.parent / "carry.sock", sessions)
        threading.Thread(target=service.serve_forever, daemon=True).start()

        def letters(name):
            return [request[4] for request in service.requests if request[0] == processes[name].pid]

        session("menu-service", failed(now_ms() - 5000), status="waiting", waiting="dialog open")
        # On a model the account serves under another name: it waits to follow, however long its dialog stays open.
        session("dialog-service", {**asked(now_ms() - 5100), "params": {"model": "vertex_ai/claude-haiku-5-5"}},
                failed(now_ms() - 5000), status="waiting", waiting="dialog open")
        session("menu-twice", failed(now_ms() - 5000), status="waiting", waiting="dialog open")
        session("menu-soon", failed(now_ms() - 5000), status="waiting", waiting="dialog open")
        session("menu-untraced", failed(now_ms() - 5000), status="waiting", waiting="dialog open")
        service.menus.update(processes[name].pid for name in ("menu-service", "menu-twice", "menu-soon", "menu-untraced"))
        service.limited_again.add(processes["menu-twice"].pid)
        service.tired[processes["menu-soon"].pid] = ["again", "trace"]
        service.tired[processes["menu-untraced"].pid] = ["trace"] * 3
        run("save", "--model=opus", "--moved", f"--left={left}")
        got = told(CLAUDE_SWITCH_REMOTE_BACK="4", CLAUDE_SWITCH_REMOTE_AGAIN="1", **patient)
        asked_at = [request[3] for request in service.requests if request[0] == processes["menu-soon"].pid]
        check("remote save --moved: names a session at the menu that strace can't read, after a few tries",
              letters("menu-untraced")[:3] == ["l", "l", "l"] and "menu\tmenu-untraced" in lines
              and "menu-untraced" not in got)
        check("remote save --moved: asked again until the service, which left another one lately, leaves the menu",
              letters("menu-soon") == ["l", "l", "l"] and "menu-soon" in got
              and all(later - sooner >= 1 for sooner, later in zip(asked_at, asked_at[1:])))
        check("remote save --moved: outside tmux the menu left by the root service, then the session goes on",
              letters("menu-service") == ["l"] and "menu-service" in got)
        check("remote save --moved: the menu of the next limit left too, one that opened as the first closed",
              letters("menu-twice") == ["l", "l"] and "menu-twice" in got)
        check("remote save --moved: outside tmux another dialog looked at once for a menu, then for the question, and not "
              "named", letters("dialog-service") == ["l", "a"] and "dialog-service" not in got
              and "menu\tdialog-service" not in lines)
        service.knows_menus = False
        session("menu-older-service", failed(now_ms() - 5000), status="waiting", waiting="dialog open")
        read(active)
        run("again", f"--account={active}")
        told()
        check("remote restore: names a session at the menu where the service was installed before it knew menus",
              "menu\tmenu-older-service" in lines)
        service.knows_menus = True
        rc = run("woken", f"--session={identifier('limited')}")
        state = json.loads(remote.read_text())["sessions"] if remote.exists() else []
        got = told(CLAUDE_SWITCH_REMOTE_HOLD="1")
        check("remote woken: a session at its prompt remembered, and nothing but the words of its hook goes there", rc == 0
              and [(item["name"], item.get("woken")) for item in state] == [("limited", True)] and got == set()
              and letters("limited") == [])
        session("woken-by-hook", failed(now_ms() - 3000), status="waiting", waiting="dialog open", pane="%7", menu={})
        rc = run("woken", f"--session={identifier('woken-by-hook')}")
        state = json.loads(remote.read_text())["sessions"] if remote.exists() else []
        check("remote woken: the session its hook wakes remembered, alone", rc == 0
              and [item["name"] for item in state] == ["woken-by-hook"])
        told()
        check("remote woken: its menu left, for the words that wait behind it",
              shown("%7").get("picked") == stop_and_wait)
        check("remote woken: nothing without a session", run("woken") == 1)
        session("menu-switched", failed(now_ms() - 5000), status="waiting", waiting="dialog open", pane="%8", menu={})
        run("save", "--model=opus", "--moved", f"--left={left}")
        check("remote save --moved: the menu left after a switch too", "menu-switched" in told(**patient)
              and shown("%8").get("picked") == stop_and_wait)
        session("menu-model-only", failed(now_ms() - 60000), status="waiting", waiting="dialog open", pane="%9", menu={})
        run("save", "--model=opus")
        told()
        check("remote save --model: the menu stays where the account didn't change", "picked" not in shown("%9"))
        session("menu-all", failed(now_ms() - 60000), status="waiting", waiting="dialog open", pane="%10", menu={})
        run("save")
        check("remote save: the menu left after a switch between two claude.ai accounts", "menu-all" in told(**patient)
              and shown("%10").get("picked") == stop_and_wait)

        # A wait the user cancelled with Esc, or in that menu: nothing goes on there, as Claude Code says. A restart that
        # ended the wait is none of theirs.
        offered = said(now_ms() - 50000, "Usage limit reached · set to continue automatically at 3:43pm")
        session("cancelled", failed(now_ms() - 60000), offered,
                said(now_ms() - 40000, "Automatic continue cancelled · /rate-limit-options to wait again"))
        session("offered", failed(now_ms() - 60000), offered)
        session("restarted", failed(now_ms() - 60000), said(now_ms() - 40000, "Automatic continue cancelled · Claude Code "
                "relaunched during the wait, so the task will not resume on its own when the usage limit resets (send a "
                "prompt then to continue)"))
        session("cancelled-before", said(now_ms() - 90000, "Automatic continue cancelled · /rate-limit-options to wait again"),
                entry("user", now_ms() - 80000, "go on"), failed(now_ms() - 60000))
        run("again", f"--account={active}")
        got = told()
        check("remote again: nothing where the user cancelled the wait", "cancelled" not in got)
        check("remote again: a wait that goes on, one a restart ended and one cancelled before the last turn",
              {"offered", "restarted", "cancelled-before"} <= got)
        run("save", "--model=opus", "--moved", f"--left={left}")
        got = told()
        check("remote save --moved: nor after a switch", "cancelled" not in got and {"offered", "restarted"} <= got)

        # In a terminal Claude Code holds a turn a hook starts while the account is at its limit: the words stay in the
        # conversation, unanswered, and the session waits at its prompt.
        # After a second limit under the same work it holds every one, on whatever account the machine is, those of a
        # waiter too (2026-12-28), and only a prompt of the user starts a turn: the key of /after-switch is one.
        def words(at):
            return news(at, "<task-notification>\n<summary>Stop hook feedback</summary>\n</task-notification>")

        def listens(name, pane=None):
            """The key of /after-switch starts a turn in the session NAME."""
            service.listens.add(processes[name].pid)
            if pane:
                panes[pane]["listens"] = True
                (fake / "panes.json").write_text(json.dumps(panes))

        def chords(pane):
            log = [json.loads(line)["args"] for line in (fake / "log").read_text().splitlines()]
            return [arguments[3:] for arguments in log if arguments[0] == "send-keys" and arguments[2] == pane]

        def holds(name):
            """Claude Code as it holds what the waiter of the session NAME gives it, once."""
            for _ in range(400):
                try:
                    if os.read(readers[name], 65536):
                        break
                except BlockingIOError:
                    pass
                time.sleep(0.05)
            else:
                return
            handed.append(name)
            with open(project / f"{identifier(name)}.jsonl", "a") as handle:
                handle.write(json.dumps(words(now_ms())) + "\n")
            path = sessions / f"{processes[name].pid}.json"
            path.write_text(json.dumps({**json.loads(path.read_text()), "statusUpdatedAt": now_ms()}))

        after_switch, handed = [["C-x"], ["C-r"]], []
        hook = words(now_ms() - 30000)
        session("held", failed(now_ms() - 60000), hook)
        # The news of a subagent that stopped with it came last.
        session("held-paned", failed(now_ms() - 60000), hook, news(now_ms() - 25000), pane="%11")
        session("held-busy", failed(now_ms() - 60000), hook, status="busy")
        session("answered", failed(now_ms() - 60000), hook, entry("assistant", now_ms() - 20000, "On it."))
        session("asked-since", failed(now_ms() - 60000), hook, asked(now_ms() - 20000), failed(now_ms() - 19000))
        listens("held")
        listens("held-paned", "%11")
        run("save", "--model=opus", "--moved", f"--left={left}")
        got = told()
        check("remote save --moved: a wake Claude Code held at a limit, the session carries on by the key, in tmux and by the "
              "root service outside it", chords("%11") == after_switch and letters("held") == ["r"]
              and not {"held", "held-paned"} & got)
        check("remote save --moved: none where the wake's turn runs, or was answered",
              not {"held-busy", "answered"} & got and letters("held-busy") == letters("answered") == [])
        check("remote save --moved: its waiter as before where a request went out since", "asked-since" in got
              and letters("asked-since") == [])
        run("save", "--model=opus", "--moved", f"--left={left}")
        told(CLAUDE_SWITCH_REMOTE_SOCKET=str(m.home.parent / "none.sock"))
        check("remote restore: names a session held where no key reaches it",
              [line for line in lines if line.startswith("held")] == ["held\theld"])
        # The words of its waiter are held too: the key a moment later. The words of its hook alone, once they're held.
        session("handed", failed(now_ms() - 60000))
        session("held-since", failed(now_ms() - 3000), words(now_ms() + 1000))
        session("starting", failed(now_ms() - 3000), words(now_ms() + 1000))
        for name in ("handed", "held-since", "starting"):
            listens(name)
        run("save", "--model=opus", "--moved", f"--left={left}")
        waits = threading.Thread(target=holds, args=("handed",), daemon=True)
        waits.start()
        # Its turn starts within the time it has.
        starts = threading.Timer(1.5, lambda: (sessions / f"{processes['starting'].pid}.json").write_text(json.dumps(
            {**json.loads((sessions / f"{processes['starting'].pid}.json").read_text()), "status": "busy"})))
        starts.start()
        got = told(CLAUDE_SWITCH_REMOTE_HOLD="2", **patient)
        waits.join(timeout=10)
        check("remote restore: the words of a waiter that Claude Code holds, then the key", handed == ["handed"]
              and letters("handed") == ["r"])
        check("remote restore: words a hook has just given, held, then the key and no others",
              letters("held-since") == ["r"] and "held-since" not in got)
        check("remote restore: neither where their turn starts in time", letters("starting") == [] and "starting" not in got)
        session("woken-held", failed(now_ms() - 3000), words(now_ms() + 500))
        session("woken-paned", failed(now_ms() - 3000), words(now_ms() + 500), pane="%12")
        listens("woken-held")
        listens("woken-paned", "%12")
        run("woken", f"--session={identifier('woken-held')}")
        run("woken", f"--session={identifier('woken-paned')}")
        got = told(CLAUDE_SWITCH_REMOTE_HOLD="2", **patient)
        check("remote woken: the words of its hook held, then the key", letters("woken-held") == ["r"] and got == set())
        check("remote woken: the same in tmux", chords("%12") == after_switch)

        # An error of the account the machine went to is for the hook, which moves on from that one. One of a request that
        # was under way at the switch is of the account left.
        run("save", "--model=opus", "--moved", f"--left={left}")
        moved_at = now_ms()
        session("met-the-next", asked(moved_at + 100), failed(moved_at + 400))
        session("under-way", asked(moved_at - 60000), failed(moved_at + 400))
        session("under-way-older", entry("user", moved_at - 60000, "go on"), failed(moved_at + 400))
        state = json.loads(remote.read_text())
        state["sessions"] += [{"pid": processes[name].pid, "start": start_of(processes[name].pid), "pane": None,
                               "name": name, "since": moved_at, "remote": False, "off": False, "typed": None, "tries": 0,
                               "tell": False, "moved": True, "model_since": moved_at, "model": "kept"}
                              for name in ("met-the-next", "under-way", "under-way-older")]
        remote.write_text(json.dumps(state))
        got = told()
        check("remote restore: a limit of the account the machine went to is for the hook", "met-the-next" not in got)
        check("remote restore: one of a request under way at the switch is of the account left",
              {"under-way", "under-way-older"} <= got)
        # A session takes in another key a while after the switch, and asks the one it had until then.
        took_in = now_ms() + 1500
        session("on-the-key-left", asked(took_in - 600), failed(took_in - 550))
        session("on-the-next-key", asked(took_in + 100), failed(took_in + 150))
        run("save", "--model=opus", "--moved", f"--left={left}", f"--from={took_in}")
        got = told()
        check("remote restore: one from before the session took in the next key is of the account left",
              "on-the-key-left" in got)
        check("remote restore: one from after that is for the hook", "on-the-next-key" not in got)

        # What the error itself says of its limit.
        session("early", failed(old, resets=now + DAY))
        session("model", failed(old, resets=now + DAY, limit="seven_day_opus"))
        session("model-over", failed(old, resets=now - 2 * 60000, limit="seven_day_opus"))
        session("just-reset", failed(old, resets=now_ms() - 20000))
        waits = said(old, "Usage limit reached · set to continue automatically at 3:43pm")
        session("waits-itself", failed(old, resets=now_ms() - 4 * 60000), waits)
        session("waited-in-vain", failed(old, resets=now_ms() - 12 * 60000), waits)
        run("again", f"--account={active}")
        got = told()
        check("remote again: a week given back before its reset, and a model's limit past its own, not before it nor in the "
              "first minute", got & {"early", "model", "model-over", "just-reset"} == {"early", "model-over"})
        check("remote again: a session left to Claude Code for 10 minutes where it waits for the reset itself",
              got & {"waits-itself", "waited-in-vain"} == {"waited-in-vain"})
    finally:
        for descriptor in [*readers.values(), *masters]:
            os.close(descriptor)
        for process in processes.values():
            process.kill()
            process.wait()
        if service is not None:
            service.shutdown()
            service.server_close()
        for path in records:
            path.unlink(missing_ok=True)
        for path in wake.iterdir():
            path.unlink()
        for file in (left, active):
            os.remove(file)
            (m.store / ".usage" / f"{pathlib.Path(file).stem}.json").unlink(missing_ok=True)


def model_set_checks(root, port):
    """Rotation by room (dev-ai's model sets, R8'): best goes to the first account with room, whatever models it
    serves; a move writes the default of the account it goes to, as a switch by hand does, which the switch's own suites
    check, and each running session keeps its model, see model_checks. What list --json says of each account's models,
    and what Claude Code asked Anthropic for, which learn keeps, the newest of each tier."""
    m = Machine(root / "models", port)
    learned = m.store / ".anthropic.json"
    week = now_ms() + 3 * DAY
    sub1 = m.account("sub1", "one@example.com", "default_claude_max_5x", "S1-token")
    sub2 = m.account("sub2", "two@example.com", "default_claude_max_5x", "S2-token")
    tiers = {"ANTHROPIC_DEFAULT_OPUS_MODEL": "vertex_ai/claude-opus-5-5",
             "ANTHROPIC_DEFAULT_SONNET_MODEL": "vertex_ai/claude-sonnet-5-5",
             "ANTHROPIC_DEFAULT_HAIKU_MODEL": "vertex_ai/claude-haiku-5-5"}
    proxy_a = m.key("proxy-a", {"ANTHROPIC_AUTH_TOKEN": "PA-token", "ANTHROPIC_BASE_URL": "https://gw.example", **tiers,
                                "ANTHROPIC_DEFAULT_MODEL": "openai/gpt-6.2-sol"})
    data = json.loads(pathlib.Path(proxy_a).read_text())
    data["models"] = ["vertex_ai/claude-opus-5-5", "vertex_ai/claude-sonnet-5-5", "vertex_ai/claude-haiku-5-5",
                      "openai/gpt-6.2-sol"]
    pathlib.Path(proxy_a).write_text(json.dumps(data))
    proxy_b = m.key("proxy-b", {"ANTHROPIC_AUTH_TOKEN": "PB-token", "ANTHROPIC_BASE_URL": "https://gw.example", **tiers,
                                "ANTHROPIC_DEFAULT_MODEL": "vertex_ai/claude-sonnet-5-5"})
    other = m.key("other", {"ANTHROPIC_AUTH_TOKEN": "O-token", "ANTHROPIC_BASE_URL": "https://other.example",
                            "ANTHROPIC_DEFAULT_OPUS_MODEL": "other/claude-opus-5-5"})
    files = [sub1, sub2, proxy_a, proxy_b, other]
    order = m.store / ".order"

    def ordered(*chosen):
        order.write_text("".join(pathlib.Path(file).name + "\n" for file in chosen))

    def best(*extra):
        rc, out, _ = m.run("best", *extra, "--saved", str(order), *files)
        return out.strip() if rc == 0 else None

    # Rotation goes to the first account with room, whatever models it serves.
    ordered(*files)
    check("best: the first with room, a subscription", best() == sub1)
    for file in (sub1, sub2):
        path = m.store / ".usage" / f"{pathlib.Path(file).stem}.json"
        path.parent.mkdir(mode=0o700, exist_ok=True)
        path.write_text(json.dumps({"at": now_ms(), "source": "endpoint", "error": None, "scoped": [],
                                    "weekly": {"used": 100, "resets": week}, "window": None}))
    ordered(*files)
    check("best: past the subscriptions used up, the first key", best() == proxy_a)
    refused = m.store / ".usage"
    for file in (proxy_a, proxy_b):
        (refused / f"{pathlib.Path(file).stem}.refused.json").write_text(json.dumps(
            {"until": now_ms() + HOUR, "reason": "budget", "at": now_ms()}))
    check("best: the next with room, a key that doesn't serve Opus", best() == other)
    for file in (proxy_a, proxy_b):
        (refused / f"{pathlib.Path(file).stem}.refused.json").unlink()

    # What list --json says of each account.
    rc, out, _ = m.run("accounts", sub1, proxy_a, other)
    answers = json.loads(out) if rc == 0 else []
    check("accounts: a subscription offers the aliases of /model, and has no default",
          answers and answers[0]["models"][:4] == ["opus", "sonnet", "haiku", "fable"]
          and answers[0]["default_model"] is None)
    check("accounts: a key its models and its default model", len(answers) == 3
          and answers[1]["models"] == data["models"] and answers[1]["default_model"] == "openai/gpt-6.2-sol")
    check("accounts: a key without models its model names", len(answers) == 3
          and answers[2]["models"] == ["other/claude-opus-5-5"])

    # learn: the newest model of each tier the main thread asked for since the last switch, under Anthropic's name.
    learned.unlink(missing_ok=True)
    sessions = m.home / ".claude" / "sessions"
    project = m.home / ".claude" / "projects" / "-work"
    project.mkdir(parents=True)
    process = subprocess.Popen(["sleep", "60"], start_new_session=True)
    identifier = f"{process.pid:08d}-0000-4000-8000-000000000001"
    since = now_ms() - 60000

    def request(model, at, source="repl_main_thread"):
        return {"type": "api-request", "timestamp": iso(at), "querySource": source, "params": {"model": model}}

    (project / f"{identifier}.jsonl").write_text("".join(json.dumps(item) + "\n" for item in (
        request("claude-opus-5-7", since - 1000), request("claude-opus-5-5", since + 1000),
        request("claude-opus-5-6[1m]", since + 2000), request("vertex_ai/claude-opus-5-8", since + 3000),
        request("opus", since + 4000), request("claude-haiku-5-9", since + 5000, "sdk"),
        request("claude-sonnet-5-5", since + 6000), request("openai/gpt-6.2-sol", since + 7000))))
    (sessions / f"{process.pid}.json").write_text(json.dumps({
        "pid": process.pid, "procStart": start_of(process.pid), "kind": "interactive", "sessionId": identifier}))
    rc, _, _ = m.run("learn", "--since", str(since))
    kept = json.loads(learned.read_text()) if learned.exists() else {}
    check("learn: the newest Opus since the switch, without [1m]", rc == 0 and kept.get("opus") == "claude-opus-5-6")
    check("learn: Sonnet too, never a gateway's name, an alias, another thread's or an older one",
          kept.get("sonnet") == "claude-sonnet-5-5" and "haiku" not in kept)
    check("learn: private", learned.exists() and learned.stat().st_mode & 0o777 == 0o600)
    process.kill()
    process.wait()


def main():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    with tempfile.TemporaryDirectory(prefix="claude-switch-usage.") as folder:
        m = Machine(pathlib.Path(folder), port)
        now = now_ms()
        ultra = m.account("ultra", "u@example.com", "default_claude_max_20x", "U-token")
        maxed = m.account("max", "m@example.com", "default_claude_max_5x", "M-token")
        pro = m.account("pro", "p@example.com", "default_claude_pro", "P-token")
        gw = m.key("gw", {"ANTHROPIC_AUTH_TOKEN": "G-token", "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{port}/gw",
                          "ANTHROPIC_DEFAULT_SONNET_MODEL": "x/sonnet"})
        api = m.key("api", {"ANTHROPIC_API_KEY": "K-token"})
        headers_only = m.key("hdr", {"ANTHROPIC_BASE_URL": "https://hdr.example",
                                     "ANTHROPIC_CUSTOM_HEADERS": "x-portkey-api-key: H-token"})
        everyone = [ultra, maxed, pro, gw, api, headers_only]
        routable = [ultra, maxed, pro, gw, api]
        week_ends = now + 2 * DAY
        Server.answers = {
            ("/api/oauth/usage", "U-token"): (200, usage(week=(30, week_ends))),
            ("/api/oauth/usage", "M-token"): (200, usage(week=(51, now + 3 * DAY), window=(48, now + 2 * HOUR))),
            ("/api/oauth/usage", "P-token"): (200, usage(week=(10, now + DAY), window=(5, now + HOUR), old=True)),
            ("/key/info", "G-token"): (200, {"key": "hashed", "info": {"key_alias": "me", "spend": 3.2,
                                                                     "max_budget": 25.0, "budget_duration": "30d",
                                                                     "budget_reset_at": iso(now + 10 * DAY)}}),
        }

        # Reading.
        rc, out, err = m.run("read", *everyone)
        check("read: exit 0", rc == 0)
        check("read: says nothing", out == "" and err == "")
        u = m.reading(ultra)
        check("read: the week of a subscription", u and u["weekly"]["used"] == 30 and abs(u["weekly"]["resets"] - week_ends) < 1000)
        check("read: no 5-hour window", u and u["window"] is None)
        mx = m.reading(maxed)
        check("read: a 5-hour window", mx and mx["window"]["used"] == 48)
        check("read: from the endpoint", mx and mx["source"] == "endpoint")
        p = m.reading(pro)
        check("read: the older answer, without limits", p and p["weekly"]["used"] == 10 and p["window"]["used"] == 5)
        g = m.reading(gw)
        check("read: a gateway budget", g and g["budget"]["spend"] == 3.2 and g["budget"]["max"] == 25.0)
        check("read: the gateway at its origin after a 404 under its URL",
              [r["path"] for r in Server.requests if r["token"] == "G-token"] == ["/gw/key/info", "/key/info"])
        check("read: nothing for an Anthropic API key", m.reading(api) is None)
        check("read: nothing for a key in headers", m.reading(headers_only) is None)
        usage_requests = [r for r in Server.requests if r["path"] == "/api/oauth/usage"]
        check("read: the beta header", all(r["headers"].get("anthropic-beta") == "oauth-2025-04-20" for r in usage_requests))
        check("read: says who reads", all(r["headers"].get("user-agent") == "claude-switch" for r in Server.requests))
        check("read: each login to its own reading only", {r["token"] for r in usage_requests} == {"U-token", "M-token", "P-token"})
        check("read: no API key goes anywhere", not any(r["token"] == "K-token" for r in Server.requests))
        mode = (m.store / ".usage").stat().st_mode & 0o777
        check("read: the folder is private", mode == 0o700)
        check("read: the files are private",
              all(path.stat().st_mode & 0o777 == 0o600 for path in (m.store / ".usage").glob("*.json")))

        count = len(Server.requests)
        m.run("read", *everyone)
        check("read: fresh readings are not read again", len(Server.requests) == count)
        m.run("read", "--max-age", "0", *everyone)
        check("read: --max-age 0 reads again", len(Server.requests) > count)
        path = m.store / ".usage" / f"{pathlib.Path(ultra).stem}.json"
        old = json.loads(path.read_text())
        path.write_text(json.dumps({**old, "at": now_ms() - 2000, "weekly": {"used": 100, "resets": now_ms() - 1000}}))
        Server.requests.clear()
        m.run("read", ultra)
        check("read: a week that reset since is read again at once", [r["token"] for r in Server.requests] == ["U-token"])

        # A login never goes to a gateway, ANTHROPIC_BASE_URL included.
        Server.requests.clear()
        environment = dict(m.env)
        m.env = {**{k: v for k, v in environment.items() if k != "CLAUDE_SWITCH_ANTHROPIC_URL"},
                 "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{port}", "https_proxy": "http://127.0.0.1:9",
                 "HTTPS_PROXY": "http://127.0.0.1:9"}
        m.run("read", "--max-age", "0", "--timeout", "2", ultra, maxed)
        m.env = environment
        check("a login never goes to ANTHROPIC_BASE_URL", not any(r["path"] == "/api/oauth/usage" for r in Server.requests))
        m.run("read", "--max-age", "0", *everyone)

        # Claude Code's own reading of the account it is on goes first while it's the newer one.
        Server.requests.clear()
        (m.home / ".claude.json").write_text(json.dumps({"cachedUsageUtilization": {
            "fetchedAtMs": now_ms(), "accountUuid": "uuid-max",
            "utilization": usage(week=(77, now + 3 * DAY), window=(10, now + HOUR))}}))
        m.run("read", "--max-age", "60", maxed)
        check("Claude Code's reading: taken", m.reading(maxed)["weekly"]["used"] == 77)
        check("Claude Code's reading: no call", not Server.requests)
        (m.home / ".claude.json").write_text(json.dumps({"cachedUsageUtilization": {
            "fetchedAtMs": now_ms(), "accountUuid": "uuid-other", "utilization": usage(week=(99, now + DAY))}}))
        m.run("read", "--max-age", "0", maxed)
        check("Claude Code's reading of another account: not taken", m.reading(maxed)["weekly"]["used"] == 51)

        # A refused reading keeps what was known, and isn't tried again at once.
        Server.answers[("/api/oauth/usage", "M-token")] = (429, {"error": {"type": "rate_limit_error"}})
        m.run("read", "--max-age", "0", maxed)
        mx = m.reading(maxed)
        check("429: the last values stay", mx["weekly"]["used"] == 51)
        check("429: said in the reading", mx["error"] == "HTTP 429")
        # The values are an hour old, the refusal is new: no new call before the max age.
        path = m.store / ".usage" / f"{pathlib.Path(maxed).stem}.json"
        path.write_text(json.dumps({**mx, "at": now_ms() - HOUR}))
        Server.requests.clear()
        m.run("read", maxed)
        check("429: not tried again within the max age", not Server.requests)
        Server.answers[("/api/oauth/usage", "M-token")] = (200, usage(week=(51, now + 3 * DAY), window=(48, now + 2 * HOUR)))

        # An access token that ran out is left to the refresh.
        stale = m.account("stale", "s@example.com", "default_claude_max_5x", "S-token", expires=now - HOUR)
        Server.requests.clear()
        m.run("read", stale)
        check("expired token: no call", not Server.requests)
        check("expired token: said", "ran out" in (m.reading(stale) or {}).get("error", ""))
        os.remove(stale)

        # What each account has left, for list and the prompt.
        rc, out, _ = m.run("left", *everyone)
        left = dict(line.split("\t", 1) for line in out.splitlines())
        when = datetime.datetime.fromtimestamp(week_ends / 1000).strftime("%a %H:%M")
        check("left: the week of a subscription", left.get(ultra) == f"70% until {when}")
        check("left: a gateway budget", left.get(gw, "").startswith("$21.80 until "))
        check("left: an Anthropic API key is not readable", left.get(api) == "not readable")
        check("left: a gateway key in headers only, nothing read", left.get(headers_only) == "-")
        direct = m.key("direct", {"ANTHROPIC_API_KEY": "D-token", "ANTHROPIC_BASE_URL": "https://api.anthropic.com"})
        rc, out, _ = m.run("left", direct)
        check("left: a key whose URL is the Anthropic API is not readable", out.strip().endswith("\tnot readable"))
        os.remove(direct)
        check("left: one line per account", len(left) == len(everyone))

        # The best account with room: Ultra, then a key, then a plan with a 5-hour window.
        rc, out, _ = m.run("best", *routable)
        check("best: Ultra first", out.strip() == ultra)
        # Between two accounts of the same kind, the one the machine is on stays while it has room.
        ultra2 = m.account("ultra2", "u2@example.com", "default_claude_max_20x", "U2-token")
        Server.answers[("/api/oauth/usage", "U2-token")] = (200, usage(week=(60, now + DAY)))
        m.run("read", "--max-age", "0", ultra2)
        rc, out, _ = m.run("best", ultra, ultra2, maxed)
        check("best: of two Ultras, the week that resets first", out.strip() == ultra2)
        rc, out, _ = m.run("best", "--active", ultra, ultra, ultra2, maxed)
        check("best: of two Ultras, the one the machine is on", out.strip() == ultra)
        rc, out, _ = m.run("best", "--active", maxed, ultra, ultra2, maxed)
        check("best: on an account of another kind, the kinds keep their order", out.strip() == ultra2)
        os.remove(ultra2)
        os.remove(m.store / ".usage" / f"{pathlib.Path(ultra2).stem}.json")
        full = (200, usage(week=(100, week_ends)))
        Server.answers[("/api/oauth/usage", "U-token")] = full
        m.run("read", "--max-age", "0", ultra)
        rc, out, _ = m.run("best", *routable)
        check("best: a full Ultra, the gateway key with a budget that resets", out.strip() == gw)
        rc, out, _ = m.run("left", ultra)
        check("left: a full week", out.strip().endswith(f"none until {when}"))
        rc, out, _ = m.run("why", ultra)
        check("why: a full week", rc == 0 and out.strip() == f"reached its weekly limit, until {when}")
        # An hour old: a full account is read again, since a limit reset can give its room back before its reset.
        path = m.store / ".usage" / f"{pathlib.Path(ultra).stem}.json"
        old = json.loads(path.read_text())
        old.pop("errorAt", None)
        path.write_text(json.dumps({**old, "at": now_ms() - HOUR}))
        Server.requests.clear()
        m.run("read", ultra)
        check("read: a full account is read again", [r["token"] for r in Server.requests] == ["U-token"])
        Server.answers[("/key/info", "G-token")] = (200, {"info": {"spend": 25.5, "max_budget": 25.0,
                                                                  "budget_reset_at": iso(now + 10 * DAY)}})
        m.run("read", "--max-age", "0", gw)
        rc, out, _ = m.run("best", *routable)
        check("best: a spent budget, the next key", out.strip() == api)
        rc, out, _ = m.run("why", gw)
        check("why: a spent budget", out.startswith("spent its budget, until "))

        def left_of(file):
            return m.run("left", file)[1].split("\t", 1)[-1].strip()

        # A temporary increase of the budget counts until it ends. LiteLLM keeps it in the key's metadata, and
        # /key/info goes on giving max_budget without it.
        spent_answer = Server.answers[("/key/info", "G-token")]
        increase_ends = now + 2 * DAY
        increased = (200, {"info": {"spend": 25.5, "max_budget": 25.0, "budget_reset_at": iso(now + 10 * DAY),
                                    "metadata": {"temp_budget_increase": 25.0,
                                                 "temp_budget_expiry": utc_naive(increase_ends)}}})
        Server.answers[("/key/info", "G-token")] = increased
        m.run("read", "--max-age", "0", gw)
        g = m.reading(gw)
        check("read: a temporary increase and its end", g["budget"]["increase"] == 25.0
              and abs(g["budget"]["increaseEnds"] - increase_ends) < 1000)
        check("left: a temporary increase counts while it lasts", left_of(gw).startswith("$24.50 until "))
        rc, out, _ = m.run("best", *routable)
        check("best: a key over its budget with an increase has room", out.strip() == gw)
        rc, out, _ = m.run("why", gw)
        check("why: an increase gives room", rc == 1 and out == "")
        # Once it ends, the budget alone counts again, from the reading kept.
        path = m.store / ".usage" / f"{pathlib.Path(gw).stem}.json"
        kept = json.loads(path.read_text())
        kept["budget"]["increaseEnds"] = now_ms() - 1000
        path.write_text(json.dumps(kept))
        check("left: an increase that ended counts no more", left_of(gw).startswith("none until "))
        rc, out, _ = m.run("best", *routable)
        check("best: an increase that ended, the next key", out.strip() == api)
        # One that ended before the reading, or without its amount or its end, counts no more either: LiteLLM's rule.
        for name, metadata in (("ended", {"temp_budget_increase": 25.0, "temp_budget_expiry": utc_naive(now - HOUR)}),
                               ("without its end", {"temp_budget_increase": 25.0}),
                               ("without its amount", {"temp_budget_expiry": utc_naive(increase_ends)})):
            Server.answers[("/key/info", "G-token")] = (200, {"info": {**increased[1]["info"], "metadata": metadata}})
            m.run("read", "--max-age", "0", gw)
            rc, out, _ = m.run("best", *routable)
            check(f"best: an increase {name}, the next key", out.strip() == api)

        # A key refused for its own budget has room again once a reading taken since shows it under its budget: an
        # increase gives it back before the reset. Another budget, its team's, holds until the reset.
        Server.answers[("/key/info", "G-token")] = spent_answer
        refused = m.store / ".usage" / f"{pathlib.Path(gw).stem}.refused.json"
        m.run("refuse", gw, "budget", "Budget has been exceeded!")
        check("refuse: a key over its own budget names its budget",
              json.loads(refused.read_text()).get("limits") == ["budget"])
        Server.answers[("/key/info", "G-token")] = increased
        check("refuse: its budget, until a reading shows room", left_of(gw).startswith("refused until "))
        m.run("read", "--max-age", "0", gw)
        check("refuse: an increase read since ends it", left_of(gw).startswith("$24.50 until "))
        rc, out, _ = m.run("best", *routable)
        check("best: a key refused for its budget, back with an increase", out.strip() == gw)
        Server.answers[("/key/info", "G-token")] = spent_answer
        m.run("refuse", gw, "budget", "Budget has been exceeded!")
        m.run("read", "--max-age", "0", gw)
        check("refuse: still spent at the next reading, it holds", left_of(gw).startswith("refused until "))
        Server.answers[("/key/info", "G-token")] = (200, {"info": {"spend": 3.2, "max_budget": 25.0,
                                                                  "budget_reset_at": iso(now + 10 * DAY)}})
        m.run("refuse", gw, "budget", "Budget has been exceeded! Team=t1 Current cost: 500.0, Max budget: 500.0")
        check("refuse: another budget than the key's names none",
              json.loads(refused.read_text()).get("limits") == [])
        m.run("read", "--max-age", "0", gw)
        check("refuse: another budget holds while the key has room", left_of(gw).startswith("refused until "))
        # One an earlier claude-switch wrote names nothing: the key's own budget, most likely, so a reading taken since
        # that shows the key under it ends the wait too.
        refused.write_text(json.dumps({"until": now + 10 * DAY, "reason": "budget", "phrase": "spent its budget",
                                       "at": now_ms() - 60000}))
        Server.answers[("/key/info", "G-token")] = spent_answer
        m.run("read", "--max-age", "0", gw)
        check("refuse: of an earlier claude-switch, still spent, it holds", left_of(gw).startswith("refused until "))
        Server.answers[("/key/info", "G-token")] = increased
        m.run("read", "--max-age", "0", gw)
        check("refuse: of an earlier claude-switch, an increase read since ends it",
              left_of(gw).startswith("$24.50 until "))
        os.remove(refused)
        Server.answers[("/key/info", "G-token")] = spent_answer
        m.run("read", "--max-age", "0", gw)
        m.run("refuse", api, "billing_error", "Credit balance is too low")
        rc, out, _ = m.run("best", *routable)
        check("best: keys out, the plans with a 5-hour window, the week that resets first", out.strip() == pro)
        rc, out, _ = m.run("why", api)
        check("why: no credit, for a day", out.startswith("ran out of credit, until "))
        rc, out, _ = m.run("best", "--hold", maxed, *routable)
        check("best: a hold with room wins", out.strip() == maxed)
        rc, out, _ = m.run("best", "--hold", ultra, *routable)
        check("best: a hold without room doesn't", out.strip() == pro)

        # A refusal holds until the limit that stopped the session resets.
        Server.answers[("/api/oauth/usage", "P-token")] = (200, usage(week=(40, now + DAY), window=(100, now + HOUR)))
        rc, out, _ = m.run("refuse", pro, "rate_limit", "You've hit your 5-hour limit")
        # An hour from now is tomorrow in the last hour of the day: then it shows with its day.
        moment = datetime.datetime.fromtimestamp((now + HOUR) / 1000)
        hour = moment.strftime("%H:%M" if moment.date() == datetime.date.today() else "%a %H:%M")
        check("refuse: names the 5-hour window and its end", rc == 0 and out.strip() == f"reached its 5-hour limit, until {hour}")
        refusal = json.loads((m.store / ".usage" / f"{pathlib.Path(pro).stem}.refused.json").read_text())
        check("refuse: held until the window resets", abs(refusal["until"] - (now + HOUR)) < 1000)
        check("refuse: the file is private", (m.store / ".usage" / f"{pathlib.Path(pro).stem}.refused.json").stat().st_mode & 0o777 == 0o600)
        rc, out, _ = m.run("left", pro)
        check("left: a refusal", out.strip().endswith(f"refused until {hour}"))
        rc, out, _ = m.run("best", *routable)
        check("best: past the refused one", out.strip() == maxed)
        # A limit reset gives the 5 hours back before they reset: once a reading taken since shows every limit that
        # stopped the account with room, the refusal ends.
        check("refuse: names the limits that stopped the account", refusal.get("limits") == ["window"])
        taken_path = m.store / ".usage" / f"{pathlib.Path(pro).stem}.json"
        taken = json.loads(taken_path.read_text())
        taken_path.write_text(json.dumps({**taken, "at": refusal["at"] - 1000, "window": {"used": 0, "resets": now + HOUR}}))
        rc, out, _ = m.run("left", pro)
        check("refuse: a reading from before it doesn't end it", out.strip().endswith(f"refused until {hour}"))
        (m.store / ".usage" / f"{pathlib.Path(pro).stem}.refused.json").write_text(
            json.dumps({**refusal, "limits": ["weekly", "window"]}))
        Server.answers[("/api/oauth/usage", "P-token")] = (200, usage(week=(100, now + DAY), window=(0, now + HOUR)))
        m.run("read", "--max-age", "0", pro)
        rc, out, _ = m.run("left", pro)
        check("refuse: one limit back, another still used up, it holds", out.strip().endswith(f"refused until {hour}"))
        Server.answers[("/api/oauth/usage", "P-token")] = (200, usage(week=(3, now + DAY), window=(0, now + HOUR)))
        m.run("read", "--max-age", "0", pro)
        rc, out, _ = m.run("best", *routable)
        check("refuse: a limit reset gives them all back, it ends before its time", out.strip() == pro)
        Server.answers[("/api/oauth/usage", "P-token")] = (200, usage(week=(40, now + DAY), window=(100, now + HOUR)))
        m.run("refuse", pro, "rate_limit", "")
        Server.answers[("/api/oauth/usage", "M-token")] = (200, usage(
            week=(60, now + 3 * DAY), window=(10, now + HOUR), scoped=[("Fable", 100, now + 3 * DAY)]))
        rc, out, _ = m.run("refuse", maxed, "rate_limit", "")
        check("refuse: a model's weekly limit", out.startswith("reached its Fable limit, until "))
        Server.answers[("/api/oauth/usage", "M-token")] = (500, {})
        os.remove(m.store / ".usage" / f"{pathlib.Path(maxed).stem}.refused.json")
        os.remove(m.store / ".usage" / f"{pathlib.Path(maxed).stem}.json")
        rc, out, _ = m.run("refuse", maxed, "rate_limit", "")
        refusal = json.loads((m.store / ".usage" / f"{pathlib.Path(maxed).stem}.refused.json").read_text())
        check("refuse: no reading, a quarter of an hour", out.strip().startswith("hit a usage limit")
              and abs(refusal["until"] - (now_ms() + 15 * 60000)) < 60000)

        # Where the account can't be read, the error the transcript of the session ends on says when the limit resets. A
        # quarter of an hour alone would send the machine back to an account at its limit, by its last reading.
        def met(age=2000, path=m.home / "transcript.jsonl", **noted):
            """The refusal of max by a session whose request failed AGE ms ago with NOTED beside the error."""
            at = now_ms() - age
            path.write_text("".join(json.dumps(line) + "\n" for line in (
                {"type": "api-request", "timestamp": iso(at - 1000)},
                {"type": "assistant", "isApiErrorMessage": True, "error": "rate_limit", "timestamp": iso(at), **noted})))
            m.run("refuse", "--transcript", str(path), maxed, "rate_limit", "")
            return json.loads((m.store / ".usage" / f"{pathlib.Path(maxed).stem}.refused.json").read_text())

        def quarter(refusal):
            return abs(refusal["until"] - (now_ms() + 15 * 60000)) < 60000 and "limits" not in refusal

        resets = (now_ms() + 2 * DAY) // 1000
        weekly = {"quotaLimits": {"resetsAt": resets, "rateLimitType": "seven_day"}}
        refusal = met(apiErrorParams={"rate_limit_info": {"resetsAt": resets, "rateLimitType": "five_hour"}})
        check("refuse: not read, the 5 hours the error names", refusal["until"] == resets * 1000
              and refusal.get("limits") == ["window"] and refusal["phrase"] == "reached its 5-hour limit")
        refusal = met(quotaLimits={"resetsAt": resets, "rateLimitType": "seven_day_fable"})
        check("refuse: not read, the limit of a model alone, under no name", refusal["until"] == resets * 1000
              and "limits" not in refusal and refusal["phrase"] == "hit a usage limit")
        refusal = met(**weekly)
        check("refuse: not read, the week the error names, until it resets", refusal["until"] == resets * 1000
              and refusal.get("limits") == ["weekly"] and refusal["phrase"] == "reached its weekly limit")
        Server.answers[("/api/oauth/usage", "M-token")] = (200, usage(week=(60, now + 3 * DAY)))
        m.run("read", "--max-age", "0", maxed)
        rc, _, _ = m.run("why", maxed)
        check("refuse: not read, a later reading with room ends the wait", rc == 1)
        check("refuse: read with room, a quarter of an hour whatever the error names", quarter(met(**weekly)))
        Server.answers[("/api/oauth/usage", "M-token")] = (500, {})
        os.remove(m.store / ".usage" / f"{pathlib.Path(maxed).stem}.json")
        check("refuse: not read, a reset that passed, a quarter of an hour",
              quarter(met(quotaLimits={"resetsAt": now_ms() // 1000 - 60, "rateLimitType": "seven_day"})))
        check("refuse: not read, an error an hour old, a quarter of an hour", quarter(met(age=HOUR, **weekly)))
        check("refuse: not read, an error that names no reset, a quarter of an hour", quarter(met()))
        rc, out, _ = m.run("refuse", gw, "rate_limit", "")
        check("refuse: a key's rate limit, a few minutes", out.startswith("hit a rate limit"))
        rc, out, _ = m.run("refuse", gw, "budget", "Budget has been exceeded!")
        check("refuse: a budget, until it resets", out.startswith("spent its budget, until ")
              and json.loads((m.store / ".usage" / "key_gw.refused.json").read_text())["until"] > now + 9 * DAY)
        rc, _, err = m.run("refuse", gw, "made_up")
        check("refuse: an unknown reason", rc == 2)
        rc, out, _ = m.run("best", *routable)
        check("best: nothing has room", rc == 1 and out == "")
        rc, out, _ = m.run("first", *routable)
        check("first: the account that has room again first", rc == 0 and out.startswith("max, "))

        # Signed out or ended: never chosen.
        for path in everyone:
            for suffix in (".json", ".refused.json"):
                target = m.store / ".usage" / f"{pathlib.Path(path).stem}{suffix}"
                if target.exists():
                    os.remove(target)
        dead = m.account("dead", "d@example.com", "default_claude_max_20x", "D-token", dead="01/11/2026")
        ended = m.account("ended", "e@example.com", "default_claude_max_20x", "E-token", ends=now - DAY)
        rc, out, _ = m.run("best", dead, ended, pro)
        check("best: a signed out or ended Ultra is never chosen", out.strip() == pro)
        rc, out, _ = m.run("left", dead)
        check("left: signed out", out.strip().endswith("signed out"))
        rc, out, _ = m.run("best", ultra, gw, pro)
        check("best: no readings, Ultra by its plan", out.strip() == ultra)
        rc, out, _ = m.run("best", gw, api, pro)
        check("best: no readings, a key before a plan with a window", out.strip() == gw)
        rc, out, _ = m.run("best", "--order", "max,key,ultra", ultra, gw, pro)
        check("best: an order that puts the plans with a window first", out.strip() == pro)
        rc, out, _ = m.run("best", "--order", "key", ultra, gw, pro)
        check("best: a key first, the rest in their own order", out.strip() == gw)
        rc, out, _ = m.run("best", "--order", "key", ultra, pro)
        check("best: no key, Ultra next", out.strip() == ultra)

        # An order of your own: the accounts it names first, in its order, whatever their kind and whichever the
        # machine is on, the others after them as they rank.
        saved = m.home.parent / "order"
        rc, out, _ = m.run("order", ultra, gw, pro)
        check("order: without an order of your own, as best ranks them", rc == 0 and out.split() == [ultra, gw, pro])
        rc, out, _ = m.run("order", "--order", "max", ultra, gw, pro)
        check("order: the kinds in the order given", out.split() == [pro, ultra, gw])
        saved.write_text(f"gone.json\n{pathlib.Path(pro).name}\n\n{pathlib.Path(ultra).name}\n")
        rc, out, _ = m.run("order", "--saved", str(saved), ultra, gw, pro)
        check("order: the accounts it names first, in its order, the others after", out.split() == [pro, ultra, gw])
        rc, out, _ = m.run("best", "--saved", str(saved), ultra, gw, pro)
        check("best: the first with room in your order", rc == 0 and out.strip() == pro)
        rc, out, _ = m.run("best", "--saved", str(saved), "--active", ultra, ultra, gw, pro)
        check("best: your order before the account the machine is on", out.strip() == pro)
        rc, out, _ = m.run("best", "--saved", str(saved), "--hold", gw, ultra, gw, pro)
        check("best: a hold with room before your order", out.strip() == gw)
        m.run("refuse", pro, "billing_error", "")
        rc, out, _ = m.run("best", "--saved", str(saved), ultra, gw, pro)
        check("best: the next in your order once the first has no room", out.strip() == ultra)
        os.remove(m.store / ".usage" / f"{pathlib.Path(pro).stem}.refused.json")
        saved.write_text(f"{pathlib.Path(gw).name}\n")
        rc, out, _ = m.run("order", "--saved", str(saved), ultra, pro, gw)
        check("order: the accounts it doesn't name as they rank", out.split() == [gw, ultra, pro])
        rc, out, _ = m.run("order", "--saved", str(saved), "--order", "max", ultra, pro, gw)
        check("order: the accounts it doesn't name in the order of the kinds", out.split() == [gw, pro, ultra])
        saved.write_text("\n")
        rc, out, _ = m.run("best", "--saved", str(saved), gw, pro, ultra)
        check("best: an order that names nothing, as without one", out.strip() == ultra)
        rc, out, _ = m.run("best", "--saved", str(m.home.parent / "none"), gw, pro, ultra)
        check("best: no order, as without one", out.strip() == ultra)
        # A key another program adds as a fallback, last: after every account an order of your own doesn't name,
        # whatever the kinds, until such an order names it.
        fallback = m.key("fallback", {"ANTHROPIC_AUTH_TOKEN": "FB-token", "ANTHROPIC_BASE_URL": "https://fb.example"})
        pathlib.Path(fallback).write_text(json.dumps({**json.loads(pathlib.Path(fallback).read_text()), "last": True}))
        rc, out, _ = m.run("order", fallback, ultra, gw, pro)
        check("order: a key added last after the others, a plan with a window too", out.split() == [ultra, gw, pro, fallback])
        rc, out, _ = m.run("best", fallback, pro)
        check("best: a key added last after a plan with a window that has room", out.strip() == pro)
        saved.write_text(f"{pathlib.Path(gw).name}\n")
        rc, out, _ = m.run("order", "--saved", str(saved), fallback, ultra, pro, gw)
        check("order: a key added last after the ones your order doesn't name too", out.split() == [gw, ultra, pro, fallback])
        saved.write_text(f"{pathlib.Path(fallback).name}\n")
        rc, out, _ = m.run("order", "--saved", str(saved), ultra, gw, pro, fallback)
        check("order: a key added last where your order puts it", out.split() == [fallback, ultra, gw, pro])
        rc, out, _ = m.run("accounts", fallback, gw)
        check("accounts: a key added last says so, another doesn't",
              [entry.get("last") for entry in json.loads(out or "[]")] == [True, False])
        os.remove(fallback)
        # A long-lived token kept as the backup of a claude.ai account is that account's subscription: it ranks right
        # after the account, takes its place when its sign-in ends, and a limit either one meets holds for both.
        max1 = m.account("max1", "max1@example.com", "default_claude_max_5x", "MX-token", id="0000000000a1")
        ultra2 = m.account("ultra2", "ultra2@example.com", "default_claude_max_20x", "UX-token", id="0000000000a2")
        tok3 = m.key("tok3", {"CLAUDE_CODE_OAUTH_TOKEN": "T3-token"})
        tok4 = m.key("tok4", {"CLAUDE_CODE_OAUTH_TOKEN": "T4-token"})
        for token, of in ((tok3, "0000000000a1"), (tok4, "0000000000a2")):
            pathlib.Path(token).write_text(json.dumps({**json.loads(pathlib.Path(token).read_text()), "backup_of": of}))
        four = (max1, ultra2, tok3, tok4)
        saved.write_text("".join(f"{pathlib.Path(file).name}\n" for file in four))

        def refusal_of(file):
            return m.store / ".usage" / f"{pathlib.Path(file).stem}.refused.json"

        def best():
            return m.run("best", "--saved", str(saved), *four)[1].strip()

        rc, out, _ = m.run("order", "--saved", str(saved), *four)
        check("order: a backup right after the account it backs up, wherever your order puts it",
              out.split() == [max1, tok3, ultra2, tok4])
        rc, out, _ = m.run("order", *four)
        check("order by kind: a backup right after its account too", out.split() == [ultra2, tok4, max1, tok3])
        check("best: the account itself before its backup", best() == max1)
        m.run("refuse", max1, "billing_error", "")
        check("best: a limit the account met holds for its backup, the next subscription goes", best() == ultra2)
        rc, out, _ = m.run("best", "--saved", str(saved), "--hold", tok3, *four)
        check("best: a hold on the backup ends with the room of its account", out.strip() == ultra2)
        rc, out, _ = m.run("accounts", tok3, ultra2, max1)
        entries = json.loads(out or "[]")
        check("accounts: a backup names its account, and has no room while the account met a limit",
              [(entry.get("backup_of"), entry.get("room")) for entry in entries[:2]] == [("0000000000a1", False),
                                                                                            (None, True)])
        os.remove(refusal_of(max1))
        week_used = m.store / ".usage" / f"{pathlib.Path(max1).stem}.json"
        week_used.write_text(json.dumps({"at": now_ms(), "weekly": {"used": 100, "resets": now_ms() + DAY}}))
        check("best: the account's week read used up holds for its backup too", best() == ultra2)
        os.remove(week_used)
        m.run("refuse", tok3, "billing_error", "")
        check("best: a limit the backup met holds for its account too", best() == ultra2)
        os.remove(refusal_of(tok3))
        m.run("refuse", max1, "authentication_failed", "")
        check("best: a sign-in refused on the account, its backup takes its place", best() == tok3)
        os.remove(refusal_of(max1))
        # The account itself closed, by its organization or by Anthropic: its backup is closed too, for a day.
        closed = {"oauth_org_not_allowed": "may not run Claude Code, by its organization", "account_on_hold": "is on hold at Anthropic"}
        for reason, words in closed.items():
            rc, out, _ = m.run("refuse", max1, reason, "")
            until = json.loads(refusal_of(max1).read_text())["until"]
            check(f"refuse {reason}: said, for a day, and for its backup too", rc == 0 and out.startswith(f"{words}, until ")
                  and abs(until - now_ms() - DAY) < 60000 and best() == ultra2)
        os.remove(refusal_of(max1))
        pathlib.Path(max1).write_text(json.dumps({**json.loads(pathlib.Path(max1).read_text()), "dead": True}))
        check("best: the account signed out, its backup before the next subscription", best() == tok3)
        rc, out, _ = m.run("best", "--hold", tok3, *four)
        check("best: a hold on the backup while its account can't sign in stays", out.strip() == tok3)
        m.run("refuse", tok3, "billing_error", "")
        check("best: the backup used up too, the next subscription", best() == ultra2)
        os.remove(refusal_of(tok3))
        pathlib.Path(max1).write_text(json.dumps({**json.loads(pathlib.Path(max1).read_text()), "dead": False}))
        check("best: the account signed in again, back to it, the top of the order", best() == max1)
        rc, out, _ = m.run("best", "--hold", tok3, *four)
        check("best: a hold on the backup goes to its account once it can take requests, before the order",
              out.strip() == max1)
        for file in four:
            os.remove(file)

        # With --five-hour the 5 hours of a plan count too: a window used up is no room until it resets.
        window_ends = now_ms() + 2 * HOUR
        Server.answers[("/api/oauth/usage", "M-token")] = (200, usage(week=(40, now + 3 * DAY), window=(100, window_ends)))
        m.run("read", "--max-age", "0", maxed)
        moment = datetime.datetime.fromtimestamp(window_ends / 1000)
        hours = moment.strftime("%H:%M" if moment.date() == datetime.date.today() else "%a %H:%M")
        week_when = datetime.datetime.fromtimestamp((now + 3 * DAY) / 1000).strftime("%a %H:%M")
        rc, out, _ = m.run("best", maxed, pro)
        check("best: without --five-hour, a window used up has room", out.strip() == maxed)
        rc, out, _ = m.run("best", "--five-hour", maxed, pro)
        check("best --five-hour: a window used up has no room", out.strip() == pro)
        rc, out, _ = m.run("best", "--five-hour", "--hold", maxed, maxed, pro)
        check("best --five-hour: nor when a switch by hand holds it", out.strip() == pro)
        rc, out, _ = m.run("left", "--five-hour", maxed)
        check("left --five-hour: the 5-hour limit, and when it resets", out.strip().endswith(f"\t5-hour limit until {hours}"))
        rc, out, _ = m.run("left", maxed)
        check("left: without --five-hour, the week", out.strip().endswith(f"\t60% until {week_when}"))
        rc, out, _ = m.run("why", "--five-hour", maxed)
        check("why --five-hour: the 5-hour limit", rc == 0 and out.strip() == f"reached its 5-hour limit, until {hours}")
        rc, out, _ = m.run("why", maxed)
        check("why: without --five-hour, nothing stops it", rc == 1 and out == "")
        rc, out, _ = m.run("first", "--five-hour", maxed, pro)
        check("first --five-hour: when the 5 hours reset", rc == 0 and out.strip() == f"max, {hours}")
        rc, out, _ = m.run("first", maxed, pro)
        check("first: without --five-hour, nothing to wait for", rc == 1)
        # An hour old: a window used up is read again too, since a limit reset can give it back before it resets.
        path = m.store / ".usage" / f"{pathlib.Path(maxed).stem}.json"
        old = json.loads(path.read_text())
        old.pop("errorAt", None)
        path.write_text(json.dumps({**old, "at": now_ms() - HOUR}))
        Server.requests.clear()
        m.run("read", maxed)
        check("read: a window used up is read again", [r["token"] for r in Server.requests] == ["M-token"])
        old = json.loads(path.read_text())
        path.write_text(json.dumps({**old, "window": {"used": 100, "resets": now_ms() - 1000}}))
        rc, out, _ = m.run("best", "--five-hour", maxed, pro)
        check("best --five-hour: a window that reset since the reading has room", out.strip() == maxed)
        rc, out, _ = m.run("left", "--five-hour", maxed)
        check("left --five-hour: a window that reset since, the week", out.strip().endswith(f"\t60% until {week_when}"))
        path.write_text(json.dumps({**old, "weekly": {"used": 100, "resets": now_ms() + HOUR},
                                    "window": {"used": 100, "resets": window_ends}}))
        rc, out, _ = m.run("why", "--five-hour", maxed)
        check("why --five-hour: the week and the 5 hours used up, the week named, the later reset",
              out.strip() == f"reached its weekly limit, until {hours}")
        rc, out, _ = m.run("left", "--five-hour", maxed)
        check("left --five-hour: no week left, the week", "\tnone until " in out)
        os.remove(path)

        # A long-lived token can't read the usage endpoint: it's read from the headers the Anthropic API answers the
        # smallest request with, one that asks for no output, and it ranks as the plan it was made on.
        token = m.key("tok", {"CLAUDE_CODE_OAUTH_TOKEN": "T-token"})
        token_ends, token_window_ends = now_ms() + 4 * DAY, now_ms() + 2 * HOUR
        Server.answers[("/v1/messages", "T-token")] = (200, {"type": "message"},
                                                       {**unified((0.25, token_ends), (0.5, token_window_ends)),
                                                        "anthropic-organization-id": "org-of-the-token"})
        Server.requests.clear()
        rc, out, err = m.run("read", token)
        t = m.reading(token)
        check("token: the organization the API answers it belongs to", t.get("organization") == "org-of-the-token")
        check("token: the week and the 5 hours, from the headers", rc == 0 and t and t["weekly"]["used"] == 25
              and abs(t["weekly"]["resets"] - token_ends) < 1000 and t["window"]["used"] == 50
              and abs(t["window"]["resets"] - token_window_ends) < 1000 and t["source"] == "headers")
        asked = [r for r in Server.requests if r["token"] == "T-token"]
        body = asked[0]["body"] if asked else {}
        check("token: one request, for no output, of the smallest model, as Claude Code makes it", len(asked) == 1
              and asked[0]["path"] == "/v1/messages" and body.get("max_tokens") == 0
              and body.get("model") == "claude-haiku-5-5"
              and body.get("system") == [{"type": "text", "text": "You are Claude Code, Anthropic's official CLI for Claude."}]
              and asked[0]["headers"].get("anthropic-beta") == "oauth-2025-04-20"
              and asked[0]["headers"].get("anthropic-version") == "2023-06-01")
        check("token: no usage endpoint, nothing said", out == "" and err == ""
              and not any(r["path"] == "/api/oauth/usage" for r in asked))
        rc, out, _ = m.run("left", token)
        token_when = datetime.datetime.fromtimestamp(token_ends / 1000).strftime("%a %H:%M")
        check("token: what it has left", out.strip().endswith(f"\t75% until {token_when}"))
        Server.requests.clear()
        m.run("read", token)
        check("token: a fresh reading is not read again", not Server.requests)
        rc, out, _ = m.run("order", "--order", "ultra,max,key", gw, token)
        check("token: with a 5-hour window, it ranks as max, not as a key", out.split() == [token, gw])
        rc, out, _ = m.run("order", "--order", "ultra,key,max", gw, token)
        check("token: after the keys when max comes after them", out.split() == [gw, token])
        weekly_only = m.key("tokw", {"CLAUDE_CODE_OAUTH_TOKEN": "TW-token"})
        Server.answers[("/v1/messages", "TW-token")] = (200, {}, unified((0.1, token_ends)))
        m.run("read", weekly_only)
        rc, out, _ = m.run("order", "--order", "ultra,max,key", token, weekly_only)
        check("token: without a 5-hour window, it ranks as ultra", out.split() == [weekly_only, token])
        # A token never goes to a gateway, its own URL included: only to the API that issued it.
        routed = m.key("tokg", {"CLAUDE_CODE_OAUTH_TOKEN": "TG-token", "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{port}/gw"})
        Server.answers[("/v1/messages", "TG-token")] = (200, {}, unified((0.1, token_ends)))
        Server.requests.clear()
        m.run("read", routed)
        check("token: read from the Anthropic API alone, never its gateway",
              [r["path"] for r in Server.requests] == ["/v1/messages"] and m.reading(routed)["weekly"]["used"] == 10)
        # A model the API retired gives way to the next one.
        Server.answers[("/v1/messages", "T-token", "claude-haiku-5-5")] = (404, {"type": "error",
                                                                              "error": {"type": "not_found_error"}})
        Server.answers[("/v1/messages", "T-token")] = (200, {}, unified((0.3, token_ends), (0.1, token_window_ends)))
        Server.requests.clear()
        m.run("read", "--max-age", "0", token)
        check("token: a retired model, the next one", [r["body"]["model"] for r in Server.requests]
              == ["claude-haiku-5-5", "claude-haiku-4-5"] and m.reading(token)["weekly"]["used"] == 30)
        del Server.answers[("/v1/messages", "T-token", "claude-haiku-5-5")]
        # A limit used up answers 429, with the same headers. Its status says it's used up, whatever its utilization.
        Server.answers[("/v1/messages", "T-token")] = (
            429, {"type": "error", "error": {"type": "rate_limit_error"}},
            unified((0.6, token_ends), (0.99, token_window_ends), rejected=("5h",)))
        m.run("read", "--max-age", "0", token)
        t = m.reading(token) or {}
        check("token: a 429 is read too", (t.get("window") or {}).get("used") == 100
              and (t.get("weekly") or {}).get("used") == 60 and not t.get("error"))
        window_moment = datetime.datetime.fromtimestamp(token_window_ends / 1000)
        window_when = window_moment.strftime("%H:%M" if window_moment.date() == datetime.date.today() else "%a %H:%M")
        rc, out, _ = m.run("why", "--five-hour", token)
        check("token: its 5 hours used up", out.strip() == f"reached its 5-hour limit, until {window_when}")
        rc, out, _ = m.run("best", "--five-hour", token, pro)
        check("token: no room while its 5 hours count", out.strip() == pro)
        rc, out, _ = m.run("best", token, pro)
        check("token: room for the week alone", out.strip() == token)
        rc, out, _ = m.run("refuse", token, "rate_limit", "You've hit your limit")
        check("token: a refusal holds until the limit its headers name resets",
              out.strip() == f"reached its 5-hour limit, until {window_when}")
        os.remove(m.store / ".usage" / "key_tok.refused.json")
        Server.answers[("/v1/messages", "T-token")] = (
            429, {}, unified((0.2, token_ends), (0.1, token_window_ends), scoped=(("7d_opus", 1.0, token_ends),),
                             rejected=("7d_opus",)))
        rc, out, _ = m.run("refuse", token, "rate_limit", "")
        check("token: a model's weekly limit", out.startswith("reached its Opus limit, until "))
        os.remove(m.store / ".usage" / "key_tok.refused.json")
        # A 429 without the headers says so, and keeps what was known.
        Server.answers[("/v1/messages", "T-token")] = (429, {"type": "error", "error": {"type": "rate_limit_error"}})
        m.run("read", "--max-age", "0", token)
        t = m.reading(token) or {}
        check("token: a 429 without headers, said, the last values stay", t.get("error") == "HTTP 429"
              and (t.get("weekly") or {}).get("used") == 20)
        # The API refuses a token revoked, past its year or whose plan ended: never chosen until a reading takes it.
        Server.answers[("/v1/messages", "T-token")] = (401, {"type": "error", "error": {"type": "authentication_error"}})
        m.run("read", "--max-age", "0", token)
        rc, out, _ = m.run("left", token)
        check("token: refused, said", out.strip().endswith("\ttoken refused"))
        rc, out, _ = m.run("why", token)
        check("token: refused, why", rc == 0 and out.strip() == "had its token refused")
        rc, out, _ = m.run("best", token, pro)
        check("token: refused, never chosen", out.strip() == pro)
        rc, out, _ = m.run("first", token)
        check("token: refused, no time it has room again", rc == 1)
        Server.answers[("/v1/messages", "T-token")] = (200, {}, unified((0.25, token_ends), (0.5, token_window_ends)))
        m.run("read", "--max-age", "0", token)
        rc, out, _ = m.run("best", token, pro)
        check("token: taken again once a reading takes it", out.strip() == token)
        rc, out, _ = m.run("refuse", gw, "rate_limit", "")
        check("a gateway key's rate limit stays a few minutes beside a token", out.startswith("hit a rate limit"))
        for stem in ("key_tok", "key_tokw", "key_tokg", "key_gw"):
            for suffix in (".json", ".refused.json"):
                if (m.store / ".usage" / f"{stem}{suffix}").exists():
                    os.remove(m.store / ".usage" / f"{stem}{suffix}")
        for path in (weekly_only, routed):
            os.remove(path)
        everyone.append(token)

        # A session is open while its process runs, started at the moment the session file says.
        sessions = m.home / ".claude" / "sessions"
        rc, _, _ = m.run("sessions")
        check("sessions: none", rc == 1)
        stat = pathlib.Path(f"/proc/{os.getpid()}/stat").read_text().rpartition(")")[2].split()
        (sessions / f"{os.getpid()}.json").write_text(json.dumps({"pid": os.getpid(), "procStart": stat[19]}))
        rc, _, _ = m.run("sessions")
        check("sessions: a running one", rc == 0)

        # The Code sessions of Claude Desktop in the middle of a turn, which a restart of Desktop would cut.
        def busy(**fields):
            (sessions / f"{os.getpid()}.json").write_text(json.dumps(
                {"pid": os.getpid(), "procStart": stat[19], "name": "desk", "status": "busy",
                 "entrypoint": "claude-desktop", **fields}))
            return m.run("busy")[:2]

        check("busy: a session of Desktop in the middle of a turn", busy() == (0, "desk\n"))
        check("busy: not one at its prompt", busy(status="idle") == (1, ""))
        check("busy: not one of a terminal", busy(entrypoint="cli") == (1, ""))
        check("busy: not one whose process is gone", busy(procStart="1") == (1, ""))
        (sessions / f"{os.getpid()}.json").write_text(json.dumps({"pid": os.getpid(), "procStart": "1"}))
        rc, _, _ = m.run("sessions")
        check("sessions: a pid taken by another process", rc == 1)
        gone = subprocess.Popen(["true"])
        gone.wait()
        (sessions / "gone.json").write_text(json.dumps({"pid": gone.pid, "procStart": "1"}))
        (sessions / "junk.json").write_text("not json")
        rc, _, _ = m.run("sessions")
        check("sessions: a process that ended, a broken file", rc == 1)
        for path in sessions.glob("*.json"):
            path.unlink()
        remote_checks(m, sessions)
        model_checks(m, sessions)
        waiter_checks(m, sessions)
        carry_on_checks(m, sessions)
        model_set_checks(pathlib.Path(folder), port)

        # No token ever reaches the output.
        everything = "".join(m.run(*command)[1] + m.run(*command)[2] for command in
                             (("read", "--max-age", "0", *everyone), ("left", *everyone), ("best", *everyone)))
        check("no token in the output", not any(token in everything for token in ("U-token", "M-token", "G-token", "K-token",
                                                                                "T-token")))
    server.shutdown()
    print(f"{passes} passed, {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
