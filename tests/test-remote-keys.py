#!/usr/bin/env python3
"""Tests of remote-keys.py, the service of root that presses Ctrl+X Ctrl+Q or Ctrl+X Ctrl+R in a Claude Code session
outside tmux, answers Claude Code's question about the account there, or leaves the menu of a usage limit. A stand-in
Claude Code runs on a pseudo-terminal of its own and logs each read of its terminal; the stand-in of the question draws
its list as Claude Code 2.1.339 does, the one of the menu as 2.1.357 does, and both log what each key did. Every request
goes over a socket, handed to the service as systemd hands
it over. As any user every check runs up to the press, which the kernel refuses without CAP_SYS_ADMIN. As root with
CAP_SYS_ADMIN the keys reach the stand-in, and the checks that need a second user run too, which docker run --user root
--cap-add SYS_ADMIN gives. The question is answered with strace, which reads a process of another user with
CAP_SYS_PTRACE: --cap-add SYS_PTRACE too.
Usage: test-remote-keys.py REMOTE_KEYS_PY"""
import fcntl
import os
import pathlib
import shutil
import socket
import subprocess
import sys
import tempfile
import termios
import time
import tty

HELPER = pathlib.Path(sys.argv[1]).resolve()
ROOT = os.geteuid() == 0
CAPABILITIES = int(next(line.split()[1] for line in open("/proc/self/status") if line.startswith("CapEff:")), 16)
CAPABLE = ROOT and CAPABILITIES >> 21 & 1 == 1
# strace reads what a stand-in of another user draws.
TRACEABLE = CAPABLE and CAPABILITIES >> 19 & 1 == 1 and shutil.which("strace") is not None
# As root, the sessions and the one who asks run as a user of their own.
USER = 4242 if ROOT else os.getuid()
OTHER = 4243
# The first major of Unix98 pseudo-terminals, /dev/pts/N.
PTS_FIRST = 136
failures = []
passes = 0

STANDIN = '''
import os, signal, sys, time, tty
mode = sys.argv[2]
# As Claude Code does, which reads its keys from the terminal when its standard input is a pipe.
keyboard = 0 if os.isatty(0) else 1
if mode in ("raw", "background"):
    tty.setraw(keyboard)
if mode == "background":
    child = os.fork()
    if child == 0:
        os.setpgid(0, 0)
        time.sleep(300)
        os._exit(0)
    os.setpgid(child, child)
    signal.signal(signal.SIGTTOU, signal.SIG_IGN)
    os.tcsetpgrp(0, child)
with open(sys.argv[1], "ab", buffering=0) as log:
    log.write(f"ready {os.getpid()}\\n".encode())
    if mode in ("background", "detached"):
        time.sleep(300)
    while True:
        data = os.read(keyboard, 64)
        if not data:
            break
        log.write(f"{data.hex()} {time.monotonic()}\\n".encode())
'''
# Claude Code's question about the account, as 2.1.339 draws it in a terminal of 44 rows: its list starts 38 rows down,
# the row chosen is marked in the colour of the theme, and a move writes the two rows it changes, nothing else. Enter on
# the row that goes on and keeps the answer opens the confirmation, Continue and Go Back, on Go Back. ARGV[2] says what
# it does: question, middle and kept start on the first row, the second and the last; keyed is about a key, with no
# row that keeps the answer; other is another dialog, with rows of its own, and lookalike one with a row of the
# question among them; confirming opens on the confirmation, and continuing opens it on Continue; plain draws the mark
# alone, double a second one, silent nothing; stuck takes no Enter; fidget moves on by itself a moment after it reached
# the row that goes on; busy goes on drawing for 20 seconds once it's answered, as a session at work does; traced has a
# tracer already, its parent, which no other can then be. It logs each read of its terminal, in ARGV[1].events what each
# key did, and in ARGV[1].screen a line with the mark for each drawing, as Claude Code writes in files beside its
# terminal.
QUESTION_STANDIN = r'''
import os, select, sys, time, tty
log, mode, started, logged = sys.argv[1:5]
tty.setraw(0)
if mode == "traced":
    import ctypes
    ctypes.CDLL(None).ptrace(0, 0, None, None)
MARK = chr(0x276F)
TOP = 37
PREFIX = "\x1b(B\x0f\x1b[?2004h\x1b[?1000h\x1b[?1002h\x1b[?1003h\x1b[?1006h\x1b[H"
LISTS = {"first": ["Exit Claude Code", "Change login", f"Copy to {logged} and continue",
                   f"Continue, and don't ask again for {started} → {logged}"],
         "confirm": ["", "", "Continue", "Go Back"],
         "other": ["Yes", "Yes, and don't ask again", "No"]}
if mode == "keyed":
    LISTS["first"] = ["Exit Claude Code", f"Copy to {logged} and continue"]
if mode == "lookalike":
    LISTS["other"] = ["Yes", "Exit Claude Code", "No"]
screen = "other" if mode in ("other", "lookalike") else "confirm" if mode == "confirming" else "first"
chosen = {"middle": 1, "kept": 3, "confirming": 3}.get(mode, 0)
events = open(log + ".events", "a", buffering=1)
written = open(log + ".screen", "ab", buffering=0)
fidget = None


def draw(text):
    if mode != "silent":
        os.write(1, text.encode())
        written.write(f"{time.monotonic()} drew {MARK}\n".encode())


def row(label, marked):
    if mode == "plain":
        return MARK if marked else " "
    return f"\x1b[38;2;177;185;249m{MARK}\x1b[5G{label}\x1b[39m" if marked else f" \x1b[5G{label}"


def move(step):
    global chosen
    labels = LISTS[screen]
    first = 2 if screen == "confirm" else 0
    old = chosen
    chosen = first + (chosen - first + step) % (len(labels) - first)
    upper, lower = sorted((old, chosen))
    text = PREFIX + f"\r\x1b[2C\x1b[{TOP + upper}B" + row(labels[upper], upper == chosen)
    text += f"\r\x1b[2C\x1b[{lower - upper}B" + row(labels[lower], lower == chosen)
    if mode == "double":
        text += f"\x1b[44;1H{MARK} "
    draw(text + f"\x1b[44;1H\x1b[{TOP + chosen + 1};3H")
    events.write(f"chosen {chosen}\n")


with open(log, "ab", buffering=0) as keys:
    keys.write(f"ready {os.getpid()}\n".encode())
    while True:
        wait = None if fidget is None else max(fidget - time.monotonic(), 0)
        if not select.select([0], [], [], wait)[0]:
            fidget = None
            move(1)
            events.write("fidgeted\n")
            continue
        data = os.read(0, 64)
        if not data:
            break
        keys.write(f"{data.hex()} {time.monotonic()}\n".encode())
        for byte in data:
            if screen == "closed":
                events.write(f"astray {byte:02x}\n")
            elif byte in (0x0E, 0x10):
                move(1 if byte == 0x0E else -1)
                if mode == "fidget" and screen == "first" and chosen == 3:
                    fidget = time.monotonic() + 0.6
            elif byte == 0x0D and screen == "first" and chosen == 3:
                if mode == "stuck":
                    events.write("ignored\n")
                    continue
                screen, chosen = "confirm", 2 if mode == "continuing" else 3
                draw(PREFIX + f"\r\x1b[2C\x1b[{TOP - 3}BContinue this session as {logged}?\x1b[44;1H")
                events.write("confirming\n")
            elif byte == 0x0D and screen == "confirm":
                if chosen == 2:
                    screen = "closed"
                    draw(PREFIX + f"\x1b[{TOP}B\x1b[J")
                    events.write("answered\n")
                    for _ in range(200 if mode == "busy" else 0):
                        time.sleep(0.1)
                        draw("\x1b[H*")
                        events.write("drew\n")
                else:
                    screen = "first"
                    events.write("went back\n")
            elif byte == 0x0D:
                events.write("exited\n" if screen == "first" and chosen == 0 else f"picked {chosen}\n")
            elif byte == 0x1B:
                events.write("escaped\n")
            else:
                events.write(f"astray {byte:02x}\n")
'''
# The menu of a usage limit that resets more than 24 hours later, as Claude Code 2.1.357 draws it: a move writes the two
# rows it changes from where the cursor is, on the row chosen, and leaves the cursor on the new one. ARGV[2] says what it
# does: menu opens on its first row, as Claude Code opens it, moved on the second, last on the third, from which the list
# wraps around to the first; short has two rows; other is another dialog; stuck writes no row once it goes back up; fidget
# moves on by itself a moment after it went back up. As on a busy computer, late writes a move 2.5 seconds after its key,
# and pieces its second row 0.6 seconds after the first. busy goes on drawing for 20 seconds once it's left, as a session
# at work does. It logs each read of its terminal, and in ARGV[1].events what each key did.
MENU_STANDIN = r'''
import os, select, sys, time, tty
log, mode = sys.argv[1:3]
tty.setraw(0)
MARK = chr(0x276F)
ROWS = ["Stop and wait for limit to reset", "Wait here, then continue automatically at Dec 26, 12:51pm", "Upgrade your plan"]
if mode == "short":
    ROWS = [ROWS[0], ROWS[2]]
if mode == "other":
    ROWS = ["Yes", "Yes, and don't ask again", "No"]
chosen = {"moved": 1, "last": 2}.get(mode, 0)
events = open(log + ".events", "a", buffering=1)
fidget, closed = None, False


def row(index):
    return f"\x1b[38;5;153m{MARK}\x1b[8G{ROWS[index]}\x1b[39m" if index == chosen else f" \x1b[8G{ROWS[index]}"


def move(step):
    global chosen
    old, chosen = chosen, (chosen + step) % len(ROWS)
    upper, lower = sorted((old, chosen))
    below = len(ROWS) + 2
    text = f"\x1b(B\x0f\x1b[?2004h\x1b[2D\x1b[{below - old}B\r\x1b[2C\x1b[{below - upper}A" + row(upper)
    if mode == "late":
        time.sleep(2.5)
    if mode == "pieces":
        os.write(1, text.encode())
        text = ""
        time.sleep(0.6)
    text += f"\r\x1b[2C\x1b[{lower - upper}B" + row(lower)
    text += "\r" + "\r\n" * (below - lower) + f"\x1b[2C\x1b[{below - chosen}A"
    if not (mode == "stuck" and step < 0):
        os.write(1, text.encode())
    events.write(f"chosen {chosen}\n")


with open(log, "ab", buffering=0) as keys:
    keys.write(f"ready {os.getpid()}\n".encode())
    while True:
        wait = None if fidget is None else max(fidget - time.monotonic(), 0)
        if not select.select([0], [], [], wait)[0]:
            fidget = None
            move(1)
            events.write("fidgeted\n")
            continue
        data = os.read(0, 64)
        if not data:
            break
        keys.write(f"{data.hex()} {time.monotonic()}\n".encode())
        for byte in data:
            if byte in (0x0E, 0x10) and not closed:
                move(1 if byte == 0x0E else -1)
                if mode == "fidget" and byte == 0x10:
                    fidget = time.monotonic() + 0.6
            elif byte == 0x0D and not closed:
                closed = True
                os.write(1, b"\x1b[H\x1b[J")
                events.write("left\n" if mode != "other" and chosen == 0 else f"picked {chosen}\n")
                for _ in range(200 if mode == "busy" else 0):
                    time.sleep(0.1)
                    os.write(1, b"\x1b[H*")
                    events.write("drew\n")
            else:
                events.write(f"astray {byte:02x}\n")
'''
# Claude Code's prompt as 2.1.345 draws it in a terminal of 44 rows, for /model: what is typed goes at the cursor and
# shows from the column after the mark of the prompt, the cursor put after it, with the list of commands above while
# it is the start of one, the first marked, and Backspace takes back the letter before the cursor. Enter on /model and
# an alias says the model is set. ARGV[2] says what else it does: draft holds abc at the prompt, the cursor after it,
# and start the same, the cursor before it; warm asks first whether to switch, its Yes chosen; other opens another
# dialog instead; refusing says the model is not found; shifted shows what is typed further right, as another layout
# would; doubled takes a space for two. It logs each read of its terminal, and in ARGV[1].events what each key did.
MODEL_STANDIN = r'''
import os, sys, tty
log, mode = sys.argv[1:3]
tty.setraw(0)
MARK = chr(0x276F)
ROW = 37
COMMANDS = ["/model", "/auto-mode-setup", "/effort", "/update-config", "/code-review"]
buffer = "abc" if mode in ("draft", "start") else ""
cursor = 0 if mode == "start" else len(buffer)
START = 4 if mode == "shifted" else 2
screen = "prompt"
events = open(log + ".events", "a", buffering=1)


def at(row, column, text):
    return f"\x1b[{row + 1};{column + 1}H{text}"


def prompt():
    shown = [name for name in COMMANDS if name.startswith(buffer)] if buffer.startswith("/") and " " not in buffer else []
    text = at(ROW, START, buffer + "\x1b[7m \x1b[27m") + "\x1b[K"
    for index in range(5):
        line = f"{MARK if index == 0 else ' '} {shown[index]:<28}A command" if index < len(shown) else ""
        text += at(ROW - 6 + index, 2, line) + "\x1b[K"
    return text + at(ROW, START + cursor, "")


def set_model(alias):
    events.write(f"set {alias}\n")
    os.write(1, (at(20, 0, f"{MARK} /model {alias}") + at(21, 2, "⎿  Set  model to Opus 5.5 and saved as your "
                 "default for new sessions")).encode())


with open(log, "ab", buffering=0) as keys:
    keys.write(f"ready {os.getpid()}\n".encode())
    while True:
        data = os.read(0, 64)
        if not data:
            break
        keys.write(f"{data.hex()}\n".encode())
        for byte in data:
            if screen == "dialog" and byte == 0x0D:
                set_model(alias)
                screen = "prompt"
            elif screen != "prompt":
                events.write(f"astray {byte:02x}\n")
            elif byte == 0x7F:
                if cursor:
                    buffer, cursor = buffer[:cursor - 1] + buffer[cursor:], cursor - 1
                events.write("backspace\n")
            elif byte == 0x0D:
                events.write(f"enter {buffer}\n")
                if not buffer.startswith("/model "):
                    continue
                alias, buffer, cursor = buffer[len("/model "):], "", 0
                if mode == "warm":
                    screen = "dialog"
                    # The row below the one marked is written from past the column of the mark, as 2.1.345 does.
                    os.write(1, (at(30, 2, "Switch model?") + at(31, 2, "Your next response will be slower")
                                 + at(35, 2, f"{MARK} 1. Yes, switch to Opus 5.5") + at(36, 4, "2. No, go back")
                                 + at(38, 2, "enter to confirm")).encode())
                elif mode == "other":
                    screen = "other"
                    os.write(1, (at(35, 2, f"{MARK} 1. Use usage credits") + at(36, 2, "  2. Switch to default")).encode())
                elif mode == "refusing":
                    os.write(1, at(21, 2, f"Model {alias} not found").encode())
                else:
                    set_model(alias)
            elif 0x20 <= byte < 0x7F:
                typed = "  " if mode == "doubled" and byte == 0x20 else chr(byte)
                buffer, cursor = buffer[:cursor] + typed + buffer[cursor:], cursor + len(typed)
            else:
                events.write(f"astray {byte:02x}\n")
        if screen == "prompt":
            os.write(1, prompt().encode())
'''
# A process of the user ARGV[2] whose controlling terminal has the number ARGV[1], in a devpts of its own mounted at
# /dev/pts, as a container has. It writes its pid to ARGV[3] once it's there.
FOREIGN = '''
import fcntl, os, sys, termios, time
index, user, ready = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
masters = []
while True:
    master, slave = os.openpty()
    masters.append(master)
    number = int(os.ttyname(slave).rpartition("/")[2])
    if number == index:
        break
    os.close(slave)
    if number > index:
        sys.exit(4)
# Opened before the process drops to the user, who can't write next to the tests.
done = os.open(ready, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
child = os.fork()
if child == 0:
    os.setsid()
    fcntl.ioctl(slave, termios.TIOCSCTTY, 0)
    os.setgroups([])
    os.setgid(user)
    os.setuid(user)
    os.write(done, str(os.getpid()).encode())
    os.close(done)
    time.sleep(300)
    os._exit(0)
os.close(slave)
os.waitpid(child, 0)
'''
CLIENT = '''
import socket, sys
connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
connection.connect(sys.argv[1])
connection.sendall(sys.argv[2].encode())
print(connection.makefile().readline().strip())
'''


def check(name, condition):
    global passes
    if condition:
        passes += 1
    else:
        failures.append(name)
        print("FAIL", name)


def as_user(user):
    return {"user": user, "group": user, "extra_groups": []} if ROOT else {}


class Bench:
    def __init__(self, root):
        self.root = root
        os.chmod(root, 0o755)
        self.state = root / "state"
        self.logs = root / "logs"
        self.logs.mkdir()
        os.chmod(self.logs, 0o777)
        self.processes = []
        self.masters = []
        self.mounts = []

    def program(self, name, source=STANDIN):
        folder = self.root / ("question" if source is QUESTION_STANDIN else "model" if source is MODEL_STANDIN
                              else "menu" if source is MENU_STANDIN else "plain")
        folder.mkdir(exist_ok=True)
        os.chmod(folder, 0o755)
        path = folder / name
        if not path.exists():
            path.write_text(f"#!{sys.executable} -I\n{source}", encoding="utf-8")
            path.chmod(0o755)
        return path

    def wait_ready(self, log):
        for _ in range(100):
            lines = log.read_text().splitlines() if log.exists() else []
            if lines and lines[0].startswith("ready "):
                pid = int(lines[0].split()[1])
                return pid, pathlib.Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[19]
            time.sleep(0.05)
        raise RuntimeError("the stand-in didn't start")

    def session(self, name="claude", mode="raw", owner=USER, under_root=False, source=STANDIN, extra=(),
                terminal=None, piped=False):
        """Starts a stand-in on a pseudo-terminal of its own: its pid, its start and its log. UNDER_ROOT puts a root
        process on its terminal, the leader of the terminal's session. SOURCE is the stand-in, EXTRA what it's given
        after its log and MODE. TERMINAL gives both ends of the terminal to use, PIPED a pipe as the standard input."""
        program = self.program(name, source)
        log = self.logs / f"{len(self.processes)}.log"
        log.touch()
        os.chmod(log, 0o666)
        master, slave = terminal or os.openpty()
        if ROOT and owner is not None:
            os.fchown(slave, owner, -1)
        pid = os.fork()
        if pid == 0:
            try:
                os.setsid()
                fcntl.ioctl(slave, termios.TIOCSCTTY, 0)
                if under_root:
                    child = os.fork()
                    if child:
                        os.setpgid(child, child)
                        os.tcsetpgrp(slave, child)
                        os.waitpid(child, 0)
                        os._exit(0)
                    os.setpgid(0, 0)
                    # It says it's ready as soon as it runs: the terminal is its by then.
                    while os.tcgetpgrp(slave) != os.getpid():
                        time.sleep(0.01)
                for fd in (0, 1, 2):
                    os.dup2(slave, fd)
                if piped:
                    os.dup2(os.pipe()[0], 0)
                os.close(slave)
                os.close(master)
                if ROOT:
                    os.setgroups([])
                    os.setgid(USER)
                    os.setuid(USER)
                os.execv(str(program), [str(program), str(log), mode, *extra])
            finally:
                os._exit(127)
        os.close(slave)
        self.masters.append(master)
        self.processes.append(pid)
        return (*self.wait_ready(log), log)

    def foreign(self, terminal):
        """Starts a process of OTHER on a pseudo-terminal numbered as TERMINAL, a device number, in a devpts of its own,
        as a container has. False where the kernel lets no devpts be mounted here."""
        script = self.root / "foreign.py"
        script.write_text(FOREIGN)
        ready = self.root / f"foreign-{len(self.processes)}"
        index = (os.major(terminal) - PTS_FIRST) * 256 + os.minor(terminal)
        process = subprocess.Popen(["unshare", "--mount", "--propagation", "private", "sh", "-c",
                                    'mount -t devpts -o newinstance,ptmxmode=0666 devpts /dev/pts && exec "$@"', "sh",
                                    sys.executable, "-I", str(script), str(index), str(OTHER), str(ready)],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        self.processes.append(process.pid)
        for _ in range(100):
            if ready.exists() and ready.read_text():
                self.processes.append(int(ready.read_text()))
                return True
            if process.poll() is not None:
                return False
            time.sleep(0.05)
        return False

    def same_number(self):
        """Both ends of a terminal in a devpts of its own, as a container has, and one of USER's here under the same number,
        to read from without waiting. None where the kernel lets no devpts be mounted here."""
        place = self.root / "pts"
        place.mkdir()
        if subprocess.run(["mount", "-t", "devpts", "-o", "newinstance,ptmxmode=0666", "devpts", str(place)],
                          capture_output=True).returncode:
            return None
        self.mounts.append(place)
        mine, here = os.openpty()
        number = int(os.ttyname(here).rpartition("/")[2])
        self.masters += [mine, here]
        os.fchown(here, USER, -1)
        tty.setraw(here)
        os.set_blocking(here, False)
        while True:
            master = os.open(place / "ptmx", os.O_RDWR | os.O_NOCTTY)
            # TIOCGPTN, the number it got: one after the other from 0. TIOCSPTLCK unlocks it.
            if int.from_bytes(fcntl.ioctl(master, 0x80045430, b"\0\0\0\0"), "little") == number:
                break
            self.masters.append(master)
        fcntl.ioctl(master, 0x40045431, b"\0\0\0\0")
        return (master, os.open(place / str(number), os.O_RDWR | os.O_NOCTTY)), here

    def detached(self):
        """A stand-in with no terminal."""
        log = self.logs / f"{len(self.processes)}.log"
        log.touch()
        os.chmod(log, 0o666)
        process = subprocess.Popen([str(self.program("claude")), str(log), "detached"], start_new_session=True,
                                   stdin=subprocess.DEVNULL, **as_user(USER))
        self.processes.append(process.pid)
        return (*self.wait_ready(log), log)

    def ask(self, request, user=USER, programs=None):
        """Hands one connection to the service, as systemd does: its answer, and what it logged. PROGRAMS is where it
        finds its programs, the PATH of the tests by default."""
        with tempfile.TemporaryDirectory() as folder:
            os.chmod(folder, 0o755)
            path = os.path.join(folder, "socket")
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            server.bind(path)
            os.chmod(path, 0o666)
            server.listen(1)
            client = subprocess.Popen([sys.executable, "-I", "-c", CLIENT, path, request], stdout=subprocess.PIPE,
                                      text=True, **as_user(user))
            connection, _ = server.accept()
            helper = subprocess.run([sys.executable, "-I", "-S", str(HELPER)], stdin=connection.fileno(),
                                    stdout=connection.fileno(), stderr=subprocess.PIPE, text=True, timeout=30,
                                    env={"RUNTIME_DIRECTORY": str(self.state),
                                         "PATH": os.environ.get("PATH", "") if programs is None else programs})
            connection.close()
            server.close()
            answer, _ = client.communicate(timeout=30)
        return answer.strip(), helper.stderr

    def close(self):
        for pid in self.processes:
            try:
                os.killpg(os.getpgid(pid), 9)
            except OSError:
                pass
            try:
                os.kill(pid, 9)
            except OSError:
                pass
        for master in self.masters:
            os.close(master)
        for place in self.mounts:
            subprocess.run(["umount", "-l", str(place)], check=False)
        for pid in self.processes:
            try:
                os.waitpid(pid, 0)
            except OSError:
                pass


def keys(log):
    """What the stand-in read, one read a line."""
    return [line.split()[0] for line in log.read_text().splitlines()[1:]]


def read_at(log):
    return [float(line.split()[1]) for line in log.read_text().splitlines()[1:]]


def events(log):
    """What each key did in the stand-in of the question, one thing a line."""
    path = pathlib.Path(f"{log}.events")
    return path.read_text().splitlines() if path.exists() else []


def main():
    with tempfile.TemporaryDirectory(prefix="claude-switch-remote-keys.") as folder:
        bench = Bench(pathlib.Path(folder))
        try:
            run(bench)
            run_question(bench)
            run_menu(bench)
            run_model(bench)
        finally:
            bench.close()
    if not CAPABLE:
        print("The presses themselves ran only up to the kernel: run this as root with CAP_SYS_ADMIN for the rest.")
    elif not TRACEABLE:
        print("The question ran only up to strace: run this as root with CAP_SYS_PTRACE too, and strace, for the rest.")
    print(f"{passes} passed, {len(failures)} failed")
    return 1 if failures else 0


def run(bench):
    answer, said = bench.ask("not a request\n")
    check("a request it can't read: refused", answer == "refused request")
    check("the journal says what it refused", "refused (request)" in said)
    answer, _ = bench.ask(f"{os.getpid()} 1 x\n")
    check("a key it doesn't press: refused", answer == "refused request")

    pid, start, log = bench.session()
    answer, _ = bench.ask(f"{pid} 1\n")
    check("a process that started at another time: refused", answer == "refused process")

    pid, start, log = bench.session(name="vim")
    answer, _ = bench.ask(f"{pid} {start}\n")
    check("a program that isn't claude: refused", answer == "refused claude")

    pid, start, log = bench.detached()
    answer, _ = bench.ask(f"{pid} {start}\n")
    check("a session with no terminal: refused", answer == "refused terminal")

    pid, start, log = bench.session(mode="background")
    answer, _ = bench.ask(f"{pid} {start}\n")
    check("a session that isn't the foreground of its terminal: refused", answer == "refused foreground")
    answer, _ = bench.ask(f"{pid} {start}\n")
    check("refused before its terminal is even opened, so the next ask isn't held back", answer == "refused foreground")

    pid, start, log = bench.session(mode="cooked")
    answer, _ = bench.ask(f"{pid} {start}\n")
    check("a terminal in line mode, not a program that reads keys: refused", answer == "refused mode")
    time.sleep(0.5)
    check("nothing reaches a session it refused", keys(log) == [])

    pid, start, log = bench.session()
    answer, said = bench.ask(f"{pid} {start}\n")
    if CAPABLE:
        check("the session of the user who asks: pressed", answer == "pressed")
        for _ in range(40):
            if len(keys(log)) >= 2:
                break
            time.sleep(0.05)
        check("Ctrl+X, then Ctrl+Q, each on its own, and nothing else", keys(log) == ["18", "11"])
        times = read_at(log)
        check("the second key a moment after the first, so they don't read as a paste",
              len(times) == 2 and times[1] - times[0] >= 0.25)
        check("the journal says where it pressed", f"pressed Ctrl+X Ctrl+Q for uid {USER}, pid {pid}" in said)
    else:
        check("every check passes up to the press, which the kernel refuses", answer == "refused kernel")
    answer, _ = bench.ask(f"{pid} {start}\n")
    check("the same session again at once: refused", answer == "refused again")
    answer, _ = bench.ask(f"{pid} {start} q\n")
    check("Ctrl+Q spelled out, the same keys again at once: refused", answer == "refused again")
    answer, said = bench.ask(f"{pid} {start} r\n")
    if CAPABLE:
        check("Ctrl+R right after Ctrl+Q in the same session: pressed", answer == "pressed")
        for _ in range(40):
            if len(keys(log)) >= 4:
                break
            time.sleep(0.05)
        check("then Ctrl+X, then Ctrl+R, each on its own, and nothing else", keys(log) == ["18", "11", "18", "12"])
        check("the journal says which keys it pressed", f"pressed Ctrl+X Ctrl+R for uid {USER}, pid {pid}" in said)
    else:
        check("Ctrl+R: every check passes up to the press, which the kernel refuses", answer == "refused kernel")
    answer, _ = bench.ask(f"{pid} {start} r\n")
    check("Ctrl+R again at once: refused", answer == "refused again")

    pid, start, log = bench.session(piped=True)
    answer, _ = bench.ask(f"{pid} {start}\n")
    check("a session whose standard input is a pipe gets its keys on its terminal too",
          answer == ("pressed" if CAPABLE else "refused kernel"))

    if not ROOT:
        print("Skipped as another user than root: a session of another user, a terminal of another user, a root "
              "process on the terminal.")
        return
    pid, start, log = bench.session()
    answer, _ = bench.ask(f"{pid} {start}\n", user=OTHER)
    check("a session of another user: refused", answer == "refused user")
    pid, start, log = bench.session(owner=None)
    answer, _ = bench.ask(f"{pid} {start}\n")
    check("a terminal that isn't the user's: refused", answer == "refused terminal")
    pid, start, log = bench.session(under_root=True)
    answer, _ = bench.ask(f"{pid} {start}\n")
    check("a root process on the terminal, which would read the keys once the session ends: refused",
          answer == "refused others")
    time.sleep(0.5)
    check("nothing reaches the terminal of a root process", keys(log) == [])

    pid, start, log = bench.session()
    terminal = int(pathlib.Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[4])
    if not bench.foreign(terminal):
        print("Skipped where no devpts of its own can be mounted: a terminal of the same number in a container, which "
              "docker run --security-opt apparmor=unconfined allows.")
        return
    answer, _ = bench.ask(f"{pid} {start}\n")
    check("another user's process on a terminal of the same number in a container, another terminal: pressed",
          answer == "pressed")
    for _ in range(40):
        if len(keys(log)) >= 2:
            break
        time.sleep(0.05)
    check("the keys reach the session past a container's terminal of the same number", keys(log) == ["18", "11"])

    terminal, here = bench.same_number()
    pid, start, log = bench.session(terminal=terminal)
    answer, _ = bench.ask(f"{pid} {start}\n")
    check("a session in a container that shares the home, on a terminal of the container's: pressed", answer == "pressed")
    for _ in range(40):
        if len(keys(log)) >= 2:
            break
        time.sleep(0.05)
    check("the keys reach that session", keys(log) == ["18", "11"])
    try:
        got = os.read(here, 64)
    except BlockingIOError:
        got = b""
    check("and not the terminal here that has the same number", got == b"")


def run_question(bench):
    """Claude Code's question about the account, answered as the user would when it's about a move between two of the
    accounts kept: Continue, and don't ask again, then Continue, each key on what the key before drew."""
    started, logged = "m@example.com", "u@example.com"
    kept = f"{started},{logged},x@example.com"
    answer, _ = bench.ask(f"{os.getpid()} 1 a {started},not an email\n")
    check("the question, with a list of emails it can't read: refused", answer == "refused request")
    answer, _ = bench.ask(f"{os.getpid()} 1 a\n")
    check("the question, with no email: refused", answer == "refused request")

    def ask(mode, emails=kept, programs=None):
        pid, start, log = bench.session(mode=mode, source=QUESTION_STANDIN, extra=(started, logged))
        answer, said = bench.ask(f"{pid} {start} a {emails}\n", programs=programs)
        return answer, said, keys(log), events(log), pid

    if not TRACEABLE:
        answer, _, pressed, _, _ = ask("question")
        check("the question: refused before a key where strace can't read the session",
              answer in ("refused trace", "refused kernel", "refused strace") and pressed == [])
        return
    seen = []
    answer, said, pressed, done, pid = ask("question")
    seen += done
    check("the question: answered", answer == "answered")
    check("Ctrl+N down to Continue, and don't ask again, Enter, Ctrl+P to Continue, Enter, one key at a time",
          pressed == ["0e", "0e", "0e", "0d", "10", "0d"])
    check("each key on the row the one before chose",
          done == ["chosen 1", "chosen 2", "chosen 3", "confirming", "chosen 2", "answered"])
    check("the journal says where it answered", f"answered the question about the account for uid {USER}, pid {pid}"
          in said)
    answer, _, pressed, done, _ = ask("busy")
    seen += done
    check("a question answered, whose session is at work since: left at once, strace with it",
          answer == "answered" and done.count("drew") < 20)
    answer, _, pressed, done, _ = ask("middle")
    seen += done
    check("a question left on a row of its list: answered from there",
          answer == "answered" and pressed == ["0e", "0e", "0d", "10", "0d"] and done[-1:] == ["answered"])
    answer, _, pressed, done, _ = ask("kept")
    seen += done
    check("a question left on the row that goes on: down the list around to it again, answered",
          answer == "answered" and pressed == ["0e"] * 4 + ["0d", "10", "0d"] and done[-1:] == ["answered"])
    answer, _, pressed, done, _ = ask("continuing")
    seen += done
    check("a confirmation that opens on Continue: Ctrl+P around to it again, answered",
          answer == "answered" and pressed == ["0e", "0e", "0e", "0d", "10", "10", "0d"] and done[-1:] == ["answered"])
    answer, _, pressed, done, _ = ask("question", f"{logged},x@example.com")
    seen += done
    check("a move from an account not kept: refused, no Enter",
          answer == "refused accounts" and pressed == ["0e", "0e", "0e"])
    answer, _, pressed, done, _ = ask("keyed")
    seen += done
    check("a question about a key, with no row that keeps the answer: refused once down the list, no Enter",
          answer == "refused accounts" and pressed == ["0e"] * 7)
    answer, _, pressed, done, _ = ask("other")
    seen += done
    check("another dialog: refused, its choice put back",
          answer == "refused dialog" and pressed == ["0e", "10"] and done == ["chosen 1", "chosen 0"])
    answer, _, pressed, done, _ = ask("lookalike")
    seen += done
    check("another dialog with a row like one of the question: refused, its choice put back",
          answer == "refused dialog" and pressed == ["0e", "10"] and done == ["chosen 1", "chosen 0"])
    answer, _, pressed, done, _ = ask("confirming")
    seen += done
    check("the confirmation alone, which names no move: refused, its choice put back",
          answer == "refused dialog" and pressed == ["0e", "10"] and done == ["chosen 2", "chosen 3"])
    answer, _, pressed, done, _ = ask("plain")
    seen += done
    check("a list whose rows it can't read: refused, its choice put back",
          answer == "refused dialog" and pressed == ["0e", "10"])
    answer, _, pressed, done, _ = ask("double")
    seen += done
    check("two rows marked: refused, the choice put back", answer == "refused dialog" and pressed == ["0e", "10"])
    answer, _, pressed, done, _ = ask("silent")
    seen += done
    check("nothing drawn: refused after the one key", answer == "refused dialog" and pressed == ["0e"])
    answer, _, pressed, done, _ = ask("stuck")
    seen += done
    check("no confirmation after Enter: refused, no second Enter",
          answer == "refused screen" and pressed == ["0e", "0e", "0e", "0d", "10"])
    answer, _, pressed, done, _ = ask("fidget")
    seen += done
    check("a choice that moved since it was read: refused, no Enter",
          answer == "refused screen" and pressed == ["0e", "0e", "0e"] and "fidgeted" in done)
    answer, _, pressed, done, _ = ask("question", programs=str(bench.root / "nowhere"))
    seen += done
    check("without strace: refused, no key", answer == "refused strace" and pressed == [])
    answer, _, pressed, done, _ = ask("traced")
    seen += done
    check("a session strace can't trace, another program tracing it: refused, no key",
          answer == "refused trace" and pressed == [])
    check("never Esc, Exit Claude Code or another row chosen, nothing astray",
          not [event for event in seen if event.split()[0] in ("exited", "escaped", "picked", "astray", "went")])
    pid, start, log = bench.session(mode="question", source=QUESTION_STANDIN, extra=(started, logged))
    bench.ask(f"{pid} {start} a {kept}\n")
    answer, _ = bench.ask(f"{pid} {start} a {kept}\n")
    check("the question again at once: refused", answer == "refused again")


def run_menu(bench):
    """The menu Claude Code opens at a usage limit, left by the row it opens on, which only closes it: never by another
    one, which signs in again for a higher plan, nor where the user went to another one."""
    def ask(mode):
        pid, start, log = bench.session(mode=mode, source=MENU_STANDIN)
        answer, said = bench.ask(f"{pid} {start} l\n")
        return answer, said, keys(log), events(log), pid

    if not TRACEABLE:
        answer, _, pressed, _, _ = ask("menu")
        check("the menu of a limit: refused before a key where strace can't read the session",
              answer in ("refused trace", "refused kernel", "refused strace") and pressed == [])
        return
    seen = []
    answer, said, pressed, done, pid = ask("menu")
    seen += done
    check("the menu of a limit: left", answer == "left" and done[-1:] == ["left"])
    check("the menu of a limit: Ctrl+N to know it, Ctrl+P back, Enter on Stop and wait", pressed == ["0e", "10", "0d"])
    check("the menu of a limit: the journal says where it was left",
          f"left the menu of a usage limit for uid {USER}, pid {pid}" in said)
    answer, _, pressed, done, _ = ask("short")
    seen += done
    check("the menu of a limit with two rows: left", answer == "left" and pressed == ["0e", "10", "0d"])
    answer, _, pressed, done, _ = ask("busy")
    seen += done
    check("the menu of a limit left, whose session is at work since: left at once, strace with it",
          answer == "left" and pressed == ["0e", "10", "0d"] and done.count("drew") < 20)
    for mode, name in (("late", "seconds after its key"), ("pieces", "in pieces")):
        answer, _, pressed, done, _ = ask(mode)
        seen += done
        check(f"the menu of a limit, a move drawn {name}: left", answer == "left" and pressed == ["0e", "10", "0d"])
    for mode, name, moves in (("moved", "the menu on a row the user went to", ["chosen 2", "chosen 1"]),
                              ("other", "another dialog", ["chosen 1", "chosen 0"])):
        answer, _, pressed, done, _ = ask(mode)
        seen += done
        check(f"{name}: refused, its choice put back",
              answer == "refused dialog" and pressed == ["0e", "10"] and done == moves)
    answer, _, pressed, done, _ = ask("last")
    seen += done
    check("the menu on its last row, from which it wraps around to the first: refused, its choice put back",
          answer == "refused dialog" and pressed == ["0e", "10"] and done == ["chosen 0", "chosen 2"])
    for mode, name in (("stuck", "no row read once back up"), ("fidget", "a choice that moved since it was read")):
        answer, _, pressed, done, _ = ask(mode)
        seen += done
        check(f"the menu of a limit, {name}: refused, no Enter", answer == "refused screen" and pressed == ["0e", "10"])
    check("the menu of a limit: no other row taken, nothing astray",
          not [event for event in seen if event.split()[0] in ("picked", "astray")])
    pid, start, log = bench.session(mode="menu", source=MENU_STANDIN)
    bench.ask(f"{pid} {start} l\n")
    answer, _ = bench.ask(f"{pid} {start} l\n")
    check("the menu of a limit again at once: refused", answer == "refused again")


def run_model(bench):
    """/model and the alias of claude.ai's model, once a switch left a gateway: typed at an empty prompt only, each part
    on what the one before drew, taken back where the prompt held text, and Yes where Claude Code asks first."""
    for alias in ("opus[1m]", "vertex_ai/claude-opus-5-5", "Opus", "opus haiku"):
        answer, _ = bench.ask(f"{os.getpid()} 1 m {alias}\n")
        check(f"/model {alias}: refused, letters of an alias of claude.ai alone", answer == "refused request")

    def ask(mode, alias="opus"):
        pid, start, log = bench.session(mode=mode, source=MODEL_STANDIN)
        answer, said = bench.ask(f"{pid} {start} m {alias}\n")
        return answer, said, bytes.fromhex("".join(keys(log))), events(log), pid

    if not TRACEABLE:
        answer, _, typed, _, _ = ask("empty")
        check("/model: refused before a key where strace can't read the session",
              answer in ("refused trace", "refused kernel", "refused strace") and typed == b"")
        return
    seen = []
    answer, said, typed, done, pid = ask("empty")
    seen += done
    check("/model: set at an empty prompt", answer == "switched" and typed == b"/model opus\r"
          and done[-1:] == ["set opus"])
    check("/model: the journal says where it ran", f"ran /model opus for uid {USER}, pid {pid}" in said)
    answer, _, typed, done, _ = ask("warm", "default")
    seen += done
    check("/model: Yes where Claude Code asks first, while the conversation is cached",
          answer == "switched" and typed == b"/model default\r\r" and done[-1:] == ["set default"])
    answer, _, typed, done, _ = ask("draft")
    seen += done
    check("/model: over text at the prompt, what it typed taken back, nothing sent",
          answer == "refused prompt" and typed == b"/model" + b"\x7f" * 6 and not any("enter" in e for e in done))
    answer, _, typed, done, _ = ask("start")
    seen += done
    check("/model: before text at the prompt, what it typed taken back, nothing sent",
          answer == "refused prompt" and typed == b"/model" + b"\x7f" * 6 and not any("enter" in e for e in done))
    answer, _, typed, done, _ = ask("shifted")
    seen += done
    check("/model: where it doesn't show at the start of the prompt, taken back, nothing sent",
          answer == "refused prompt" and typed == b"/model" + b"\x7f" * 6 and not any("enter" in e for e in done))
    answer, _, typed, done, _ = ask("doubled")
    seen += done
    check("/model: where the alias doesn't show right after it, taken back, nothing sent",
          answer == "refused prompt" and typed == b"/model opus" + b"\x7f" * 11
          and not any("enter" in e for e in done))
    answer, _, typed, done, _ = ask("other")
    seen += done
    check("/model: no Enter into another dialog it opened", answer == "refused screen" and typed == b"/model opus\r")
    answer, _, typed, done, _ = ask("refusing")
    seen += done
    check("/model that doesn't take: refused", answer == "refused screen" and typed == b"/model opus\r")
    check("/model: nothing astray", not [event for event in seen if event.startswith("astray")])
    pid, start, log = bench.session(mode="empty", source=MODEL_STANDIN)
    bench.ask(f"{pid} {start} m opus\n")
    answer, _ = bench.ask(f"{pid} {start} m opus\n")
    check("/model again at once: refused", answer == "refused again")


if __name__ == "__main__":
    sys.exit(main())
