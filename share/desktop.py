#!/usr/bin/env -S python3 -I
"""Claude Desktop follows claude-switch.

Claude Desktop keeps its sign-in in ~/.config/Claude, apart from Claude Code: the claude.ai session cookies
in Cookies, and in config.json the tokens of its Code tab (oauth:tokenCacheV2) and the account it saw last
(lastKnownAccountUuid). Those belong to the account, the rest of the folder to the machine. The cookies
and the tokens are encrypted with the one key Desktop keeps in the desktop keyring, the same for every
account, so a sign-in saved here goes back as it is and is never decrypted.

Desktop holds its cookies open and writes config.json as it quits, so it must be closed for a switch.
lastKnownAccountUuid always moves with the rest: when it names the account Desktop finds signed in,
Desktop carries on as before, and otherwise it takes the change for another person and resets
connectors and tool permissions (seen in Desktop 4.4212.0).

The open session is named by its cookies among the saved ones, else by lastKnownAccountUuid. A session
nobody can name is never saved or replaced. The saved sign-ins are in ~/.claude-accounts/.desktop, one
file per account, and only you can read them.

Desktop also keeps a list of Code sessions for each account, in claude-code-sessions, and shows the one of
the account it's on. The sessions it had open, and those active in the last day, go over to the list of the
next account, so the work in them goes on there.

    desktop.py status            what Desktop is on, as JSON
    desktop.py switch ACCOUNT    save the sign-in under its account, put back the one of ACCOUNT
    desktop.py quit [SECONDS]    close Desktop and wait until it is gone, 20 seconds at most
    desktop.py start             start Desktop, without the environment of the calling session, in a systemd
                                 scope of its own when the user's systemd runs
    desktop.py inside            exit 0 when Desktop runs this, through one of its Code sessions for instance

switch exits 3 when Desktop is open and on another account, 4 when its session has no name, 6 when Desktop
runs this, which closing it would end.
"""
import base64
import contextlib
import json
import os
import pathlib
import re
import shlex
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import time

HOME = pathlib.Path.home()
DESKTOP = pathlib.Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config") / "Claude"
COOKIES = DESKTOP / "Cookies"
CONFIG = DESKTOP / "config.json"
STORE = HOME / ".claude-accounts"
SAVED = STORE / ".desktop"
HOSTS = ("claude.ai", ".claude.ai")
# The cookies claude.ai writes at a sign-in, the other names Desktop reads a session from, and the cookie
# claude.ai sets when it registers Desktop for the Remote Control of the account (2026-11-02).
SESSION = ("sessionKey", "sessionKeyLC", "routingHint", "lastActiveOrg", "sessionKeyV2", "sessionKeyV3",
           "sessionKeyV3LC", "__Host-ant_trusted_device")
KEYS = ("sessionKey", "sessionKeyV3")
TOKENS = ("oauth:tokenCacheV2", "oauth:tokenCache")
ACCOUNT = "lastKnownAccountUuid"
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
# How recent a Code session of the account left must be to go over to the next account's list when it wasn't open:
# Desktop continues a turn its quit cut for a day after it. And how many go over at most, the open ones first, then the
# latest.
SESSIONS_WINDOW_MS = 86400000
SESSIONS_CARRIED = 50
# The records Claude Code keeps of its open sessions, one a process, and the sessions Desktop had open as a switch closed
# it, until one took them along.
SESSIONS = HOME / ".claude" / "sessions"
OPEN = SAVED / ".open"
RUNNING, UNNAMED, BROKEN, INSIDE = 3, 4, 5, 6


class Refused(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def running():
    """The pid of the Desktop holding the folder, None when none does."""
    try:
        holder = os.readlink(DESKTOP / "SingletonLock")
    except OSError:
        return None
    host, _, pid = holder.rpartition("-")
    if host != socket.gethostname():
        # Another computer on a shared home: it can't be checked, so it counts as open.
        return -1
    try:
        program = pathlib.Path(f"/proc/{int(pid)}/cmdline").read_bytes().split(b"\0")[0]
    except (OSError, ValueError):
        return None
    return int(pid) if os.path.basename(program) == b"claude-desktop" else None


def runs_under(pid, ancestor):
    """True when the process PID is ANCESTOR or runs under it."""
    seen = set()
    while pid > 1 and pid not in seen:
        if pid == ancestor:
            return True
        seen.add(pid)
        try:
            stat = pathlib.Path(f"/proc/{pid}/stat").read_text()
        except OSError:
            return False
        # The name between parentheses can hold anything: the fields after the last ")" are the state and the parent.
        pid = int(stat[stat.rindex(")") + 1:].split()[1])
    return False


def inside_desktop():
    """True when the Desktop that is open runs this, through one of its Code sessions or its terminal. Closing
    Desktop would then end this run before the switch is done."""
    desktop = running()
    if desktop is None or desktop < 0:
        return False
    return runs_under(os.getpid(), desktop)


def read_config():
    if not CONFIG.exists():
        return {}
    try:
        config = json.loads(CONFIG.read_text())
    except (OSError, ValueError) as error:
        raise Refused(BROKEN, f"Claude Desktop's config.json can't be read ({error}), nothing changed.")
    if not isinstance(config, dict):
        raise Refused(BROKEN, "Claude Desktop's config.json is not an object, nothing changed.")
    return config


def encode(value):
    return {"base64": base64.b64encode(value).decode()} if isinstance(value, bytes) else value


def decode(value):
    return base64.b64decode(value["base64"]) if isinstance(value, dict) else value


def where():
    return (f"host_key IN ({', '.join('?' * len(HOSTS))}) AND name IN ({', '.join('?' * len(SESSION))})",
            HOSTS + SESSION)


def read_session(readonly=True):
    """The session cookies as saved rows, and the version of the cookie database."""
    if not COOKIES.exists():
        return [], None
    uri = f"file:{COOKIES}?mode=ro&immutable=1" if readonly else f"file:{COOKIES}"
    with contextlib.closing(sqlite3.connect(uri, uri=True)) as db:
        db.row_factory = sqlite3.Row
        version = db.execute("SELECT value FROM meta WHERE key = 'version'").fetchone()[0]
        clause, values = where()
        rows = db.execute(f"SELECT * FROM cookies WHERE {clause} ORDER BY name, host_key", values).fetchall()
    return [{key: encode(row[key]) for key in row.keys()} for row in rows], str(version)


def session_key(rows):
    for row in rows:
        if row["name"] in KEYS and (decode(row["encrypted_value"]) or row["value"]):
            return row["encrypted_value"], row["value"]
    return None


def saved(account):
    try:
        return json.loads((SAVED / f"{account}.json").read_text())
    except (OSError, ValueError):
        return None


def name(rows, config):
    """The account of the open session, None when Desktop is signed out. Raises when nobody can tell."""
    key = session_key(rows)
    if key is None:
        return None
    for path in sorted(SAVED.glob("*.json")):
        other = saved(path.stem)
        if other and session_key(other.get("cookies", [])) == key:
            return other["account"]
    account = config.get(ACCOUNT)
    if isinstance(account, str) and UUID.fullmatch(account):
        return account
    raise Refused(UNNAMED, "Claude Desktop is signed in to an account it doesn't name, so it was left as it is.")


def write_file(path, text):
    """TEXT in PATH, whole or not at all, for you alone."""
    temporary = path.with_name(path.name + ".tmp")
    with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as handle:
        handle.write(text)
    os.replace(temporary, path)


def write_private(path, text):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    write_file(path, text)


def labels():
    """The name or the email claude-switch shows for each account."""
    names = {}
    for path in STORE.glob("*.json"):
        try:
            account = json.loads(path.read_text())
            names[account["oauthAccount"]["accountUuid"]] = account.get("name") or account["oauthAccount"]["emailAddress"]
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return names


def save(rows, version, config, account):
    write_private(SAVED / f"{account}.json", json.dumps(
        {"account": account, "cookieVersion": version, "cookies": rows,
         "config": {key: config[key] for key in TOKENS if key in config}}))


def put_back(account, config, version):
    """Puts the sign-in saved for ACCOUNT in place. True when there was one."""
    copy = saved(account)
    rows = copy["cookies"] if copy and copy.get("cookieVersion") == version else []
    for key in TOKENS:
        config.pop(key, None)
    if rows:
        config.update(copy.get("config", {}))
    config[ACCOUNT] = account
    clause, values = where()
    with contextlib.closing(sqlite3.connect(COOKIES)) as db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(cookies)")}
        db.execute("BEGIN IMMEDIATE")
        db.execute(f"DELETE FROM cookies WHERE {clause}", values)
        for row in rows:
            names = [key for key in row if key in columns]
            db.execute(f"INSERT INTO cookies({', '.join(names)}) VALUES ({', '.join('?' * len(names))})",
                       [decode(row[key]) for key in names])
        if running():
            db.rollback()
            raise Refused(RUNNING, "Claude Desktop started during the switch, nothing changed.")
        temporary = CONFIG.with_name("config.json.switch")
        with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as handle:
            handle.write(json.dumps(config, indent="\t"))
        # A stop between the two writes would leave the cookies of one account under the name of the
        # other, which Desktop takes for another person, so it waits until both are done.
        stops = {signal.SIGTERM, signal.SIGINT, signal.SIGHUP}
        signal.pthread_sigmask(signal.SIG_BLOCK, stops)
        try:
            db.commit()
            os.replace(temporary, CONFIG)
        finally:
            signal.pthread_sigmask(signal.SIG_UNBLOCK, stops)
    return bool(rows)


def organization(account):
    """The organization Desktop keeps the Code sessions of ACCOUNT under, else the one its saved login names. None when
    neither says."""
    folders = [path for path in (DESKTOP / "claude-code-sessions" / account).glob("*")
               if path.is_dir() and UUID.fullmatch(path.name)]
    if folders:
        return max(folders, key=lambda path: path.stat().st_mtime).name
    for path in STORE.glob("*.json"):
        try:
            oauth = json.loads(path.read_text())["oauthAccount"]
            if oauth["accountUuid"] == account and UUID.fullmatch(oauth["organizationUuid"]):
                return oauth["organizationUuid"]
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return None


def session_folder(account):
    """The folder Desktop keeps the Code sessions of ACCOUNT in, under its organization. None when nothing says which."""
    organization_id = organization(account)
    return DESKTOP / "claude-code-sessions" / account / organization_id if organization_id else None


def last_activity(record):
    moments = [record.get(key) for key in ("lastActivityAt", "interruptedByQuitAt", "createdAt")]
    return max((moment for moment in moments if isinstance(moment, (int, float)) and not isinstance(moment, bool)),
               default=0)


def open_sessions():
    """The Code sessions Desktop had open as a switch closed it, by the ids Claude Code gives them."""
    try:
        noted = json.loads(OPEN.read_text())
    except (OSError, ValueError):
        return set()
    return {name for name in noted if isinstance(name, str)} if isinstance(noted, list) else set()


def note_open_sessions(desktop):
    """Keeps which Code sessions the Desktop of pid DESKTOP has open before it's asked to quit, which ends them all, with
    those of a switch before that took none along. A session is open while the process its record names runs under
    Desktop."""
    found = open_sessions()
    for path in SESSIONS.glob("*.json"):
        with contextlib.suppress(OSError, ValueError, AttributeError):
            record = json.loads(path.read_text())
            pid = record.get("pid")
            if isinstance(pid, int) and runs_under(pid, desktop):
                found.add(record.get("sessionId"))
    write_private(OPEN, json.dumps(sorted(name for name in found if isinstance(name, str))))


def goes_on(record, now):
    """RECORD of a Code session as the next account's list takes it. One whose last turn a usage limit of the account left
    stopped gets the mark of a turn a quit cut: Desktop starts such a session by itself at its next start and tells it to
    continue where it left off, for a day, on whatever claude.ai account (read in Desktop 20.3155.2, on Windows). Not one
    whose limit reset since, which the account left can take on, nor one Desktop holds until someone writes in it."""
    mark = record.get("priorErrorMark")
    limit = mark.get("planLimit") if isinstance(mark, dict) else None
    resets = limit.get("resetsAt") if isinstance(limit, dict) else None
    if not record.get("error") or limit is None or record.get("errorAt") != mark.get("at") \
            or isinstance(resets, (int, float)) and resets <= now or record.get("stoppedUntilPersonSends"):
        return record
    return {**record, "interruptedByQuitAt": int(now)}


def carry_sessions(current, target):
    """The Code sessions of the account left that Desktop had open, and those active in the last day, go over to the list
    of TARGET, so the work in them goes on there: the conversation is Claude Code's transcript, which no account owns,
    and Desktop continues a turn its quit cut once it's in the list of the account it starts on, as it does one a limit
    of the account left stopped (goes_on). A copy: the account left keeps its own, and of two copies of a session the one
    active last stays, so the next switch back brings the work back. Archived ones stay. Returns how many went over, how
    many of them a limit had stopped, and the ones that could not be written."""
    source, target_folder = session_folder(current), session_folder(target)
    if source is None or target_folder is None or source == target_folder or not source.is_dir():
        return 0, 0, []
    now = time.time() * 1000
    opened = open_sessions()
    going = []
    for path in source.glob("local_*.json"):
        try:
            text = path.read_text()
            record = json.loads(text)
        except (OSError, ValueError):
            continue
        if not isinstance(record, dict) or record.get("isArchived") is True:
            continue
        was_open = record.get("cliSessionId") in opened
        if was_open or now - last_activity(record) <= SESSIONS_WINDOW_MS:
            going.append((was_open, last_activity(record), path, text, record))
    carried, going_on, failed = 0, 0, []
    for _, activity, path, text, record in sorted(going, key=lambda one: one[:2], reverse=True)[:SESSIONS_CARRIED]:
        there = target_folder / path.name
        try:
            kept = json.loads(there.read_text()) if there.exists() else None
        except (OSError, ValueError):
            # A copy Desktop can't read is Desktop's: left alone.
            continue
        if isinstance(kept, dict) and last_activity(kept) >= activity:
            continue
        copy_there = goes_on(record, now)
        try:
            target_folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            write_file(there, text if copy_there is record else json.dumps(copy_there))
        except OSError as error:
            failed.append(f"Not carried over, left as it was: the Code session {path.stem} ({error}).")
            continue
        carried += 1
        going_on += copy_there is not record
    return carried, going_on, failed


def carry_over(current, target):
    """Has the Code sessions of the account left go over to TARGET, and returns what there is to say of it. The switch is
    done by then: whatever fails here is left as it was, and said."""
    if not isinstance(current, str) or not UUID.fullmatch(current) or current == target:
        return ""
    try:
        sessions, going_on, failed = carry_sessions(current, target)
    except Exception as error:
        return f"Not carried over, left as it was: Desktop's Code sessions ({error})."
    alone = {0: "", 1: ", 1 a limit stopped goes on by itself"}.get(
        going_on, f", {going_on} a limit stopped go on by themselves")
    return "\n".join([f"Claude Desktop's Code sessions: {sessions} carried over{alone}."] * bool(sessions) + failed)


def switch(account):
    if not UUID.fullmatch(account):
        raise Refused(2, f"{account} is not an account id.")
    if not DESKTOP.is_dir() or not COOKIES.exists():
        return ""
    who = labels().get(account, account)
    config = read_config()
    rows, version = read_session()
    current = name(rows, config)
    if current == account:
        return f"Claude Desktop is already on {who}."
    if running():
        if inside_desktop():
            raise Refused(INSIDE, f"This runs inside Claude Desktop, so Desktop stays on its account. Close it and run "
                                  f"claude-switch {shlex.quote(who)} in a terminal to bring it along.")
        raise Refused(RUNNING, "Claude Desktop is open.")
    # Desktop writes config.json through a journal and replays a leftover one at its next start.
    if CONFIG.with_name("config.json.journal").exists():
        raise Refused(BROKEN, "Claude Desktop didn't finish writing its settings. Start it and quit it once, then "
                              "switch again.")
    rows, version = read_session(readonly=False)
    current = name(rows, config)
    if current is not None:
        save(rows, version, config, current)
    # Signed out, Desktop has the list of the account it expects a sign-in to: the sessions a switch took there wait in it.
    listed = current or config.get(ACCOUNT)
    signed_in = put_back(account, config, version)
    carried = carry_over(listed, account)
    OPEN.unlink(missing_ok=True)
    if signed_in:
        return "\n".join(filter(None, [f"Claude Desktop is on {who}.", carried]))
    return "\n".join(filter(None, [f"Claude Desktop is signed out: sign in to it once as {who}, it follows the switch "
                                   "from then on.", carried]))


def status():
    config = read_config() if CONFIG.exists() else {}
    rows, _ = read_session()
    try:
        account = name(rows, config)
    except Refused:
        account = "unknown"
    return {"installed": DESKTOP.is_dir(), "running": running() is not None, "signedIn": session_key(rows) is not None,
            "account": account}


def quit_desktop(seconds):
    pid = running()
    if pid is None:
        return 0
    if pid < 0:
        print("Claude Desktop is open on another computer.", file=sys.stderr)
        return 1
    if inside_desktop():
        print("This runs inside Claude Desktop: close it by hand.", file=sys.stderr)
        return 1
    with contextlib.suppress(OSError):
        note_open_sessions(pid)
    os.kill(pid, signal.SIGTERM)
    deadline = time.monotonic() + seconds
    while running() is not None:
        if time.monotonic() > deadline:
            print(f"Claude Desktop is still open after {seconds:g} seconds.", file=sys.stderr)
            return 1
        time.sleep(0.2)
    return 0


def start():
    environment = {key: value for key, value in os.environ.items()
                   if not key.startswith(("CLAUDE", "ANTHROPIC"))}
    command = ["claude-desktop"]
    # What a systemd service starts goes with it when it ends, the automatic switch of the watch timer for
    # instance, so Desktop gets a scope of its own whenever the user's systemd is there to give one.
    runtime = environment.get("XDG_RUNTIME_DIR")
    if runtime and os.path.exists(os.path.join(runtime, "systemd", "private")) \
            and shutil.which("systemd-run", path=environment.get("PATH")):
        command = ["systemd-run", "--user", "--scope", "--quiet", "--collect", "--"] + command
    subprocess.Popen(command, env=environment, start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=HOME)
    return 0


def main(arguments):
    command = arguments[0] if arguments else ""
    try:
        if command == "status" and len(arguments) == 1:
            print(json.dumps(status()))
            return 0
        if command == "switch" and len(arguments) == 2:
            message = switch(arguments[1])
            if message:
                print(message)
            return 0
        if command == "quit" and len(arguments) <= 2:
            return quit_desktop(float(arguments[1]) if len(arguments) == 2 else 20)
        if command == "start" and len(arguments) == 1:
            return start()
        if command == "inside" and len(arguments) == 1:
            return 0 if inside_desktop() else 1
    except Refused as refusal:
        print(refusal, file=sys.stderr)
        return refusal.status
    except (OSError, sqlite3.Error) as error:
        print(f"Claude Desktop could not be switched: {error}", file=sys.stderr)
        return 1
    print(__doc__.split("\n\n")[-2], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
