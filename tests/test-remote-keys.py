#!/usr/bin/env python3
"""Tests of remote-keys.py, the service of root that presses Ctrl+X Ctrl+Q or Ctrl+X Ctrl+R in a Claude Code session
outside tmux, or answers Claude Code's question about the account there. A stand-in Claude Code runs on a
pseudo-terminal of its own and logs each read of its terminal; the stand-in of the question draws its list as Claude
Code 2.1.339 does, and logs what each key did. Every request goes over a socket, handed to the service as systemd hands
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
if mode in ("raw", "background"):
    tty.setraw(0)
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
        data = os.read(0, 64)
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
# the row that goes on; traced has a tracer already, its parent, which no other can then be. It logs each read of its
# terminal, in ARGV[1].events what each key did, and in ARGV[1].screen a line with the mark for each drawing, as Claude
# Code writes in files beside its terminal.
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

    def program(self, name, source=STANDIN):
        folder = self.root / ("question" if source is QUESTION_STANDIN else "plain")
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

    def session(self, name="claude", mode="raw", owner=USER, under_root=False, source=STANDIN, extra=()):
        """Starts a stand-in on a pseudo-terminal of its own: its pid, its start and its log. UNDER_ROOT puts a root
        process on its terminal, the leader of the terminal's session. SOURCE is the stand-in, EXTRA what it's given
        after its log and MODE."""
        program = self.program(name, source)
        log = self.logs / f"{len(self.processes)}.log"
        log.touch()
        os.chmod(log, 0o666)
        master, slave = os.openpty()
        if ROOT and owner is not None:
            os.chown(os.ttyname(slave), owner, -1)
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
                for fd in (0, 1, 2):
                    os.dup2(slave, fd)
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


if __name__ == "__main__":
    sys.exit(main())
