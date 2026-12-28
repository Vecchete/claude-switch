#!/usr/bin/env -S python3 -I -S
"""Presses Ctrl+X then Ctrl+Q, or Ctrl+X then Ctrl+R, in the terminal of a Claude Code session, for the user the
session belongs to, or answers Claude Code's question about the account there. claude-switch binds Ctrl+X Ctrl+Q to
/remote-control and Ctrl+X Ctrl+R to /after-switch, and has them pressed in a session outside tmux once it switched to
another claude.ai account: the first where the switch took Remote Control, then the second. Claude Code 2.1.337 and
later can then ask, in a session that started on another account, whether it goes on with this one. Once a switch
left a gateway, it runs /model and an alias of claude.ai's models there, for a session on a model only the gateway
serves. And it leaves the menu Claude Code opens at a usage limit, once the session goes on, on another account say.
Only CAP_SYS_ADMIN can put keys in a terminal that isn't one's own (TIOCSTI), and only CAP_SYS_PTRACE can
read what a program of another user draws there, so this runs as root: systemd starts it for each connection to the
claude-switch-remote socket, with the connection as its standard input and output.

The request is one line, PID, START and a letter: the pid of the session, its start time, field 22 of /proc/PID/stat,
and r for Ctrl+R, nothing or q for Ctrl+Q, a and the emails of the accounts kept, separated by commas, for the
question, m and opus, fable, sonnet, haiku or default for /model, or l for the menu of a usage limit. The answer is one
line: pressed, answered, switched, left, or refused and why. It presses those keys and nothing else, and only when
- the process runs as the user who asks, read from the socket, is called claude and started at START,
- its controlling terminal is a pseudo-terminal of that user, which it holds as its standard input, output or error,
  and where it is the foreground,
- the terminal is in raw mode, as Claude Code keeps it while it reads keys,
- every process on that terminal runs as that user, so no program of another user, a root shell the session runs
  under for one, ever reads a key it presses. A container's terminal of the same number, in a devpts of its own, is
  another terminal, of another session,
- it didn't do the same in that session in the last 20 seconds.

It answers the question as the user would, when it's about a move between two of the accounts kept: Continue, and
don't ask again, then Continue. strace reads what the session draws on its terminal, and each key goes on what the
one before drew: Ctrl+N down the list, which wraps around, until it marks the row that goes on and keeps the answer,
Enter there, Ctrl+P in the confirmation that row opens until it marks Continue beside Go Back, and Enter there. An
Enter goes only once the screen stayed as it was read. The first Ctrl+N shows which dialog is open: in another one,
Ctrl+P puts its choice back, and nothing more goes. It never presses Escape, which exits Claude Code.

The menu of a usage limit goes the same way, as Claude Code 2.1.357 draws it: it opens on Stop and wait for limit to
reset, which only closes it, and another of its rows signs in again for a higher plan. Ctrl+N must mark the row below
that one, Ctrl+P that one again, and Enter goes on it once the screen stayed as it was read. In another dialog, and in
the menu on another row, where the user moved, Ctrl+P puts the choice back and nothing more goes.

/model goes the same way, as Claude Code 2.1.345 draws it: /model typed, which must show at the start of an empty
prompt with /model chosen in the list of commands, then a space and the alias, which must follow it there, then Enter
once the screen stayed as it was read. Where the prompt held text, what was typed is taken back, one Backspace a
letter, and nothing is sent. Claude Code then says it set the model, or first asks whether to switch, while the
conversation is cached for the model it leaves, on a list whose Yes is chosen, where Enter goes once that is what it
drew.
"""
import contextlib
import fcntl
import os
import re
import select
import shutil
import signal
import socket
import stat
import struct
import subprocess
import sys
import termios
import time
import unicodedata

FIRST = b"\x18"
SECOND = {"q": b"\x11", "r": b"\x12"}
# Keys that arrive together read as a paste. Claude Code waits 3 seconds for the second key of a chord.
GAP = 0.3
AGAIN = 20
# The majors of Unix98 pseudo-terminals, /dev/pts/N.
PTS = range(136, 144)
STATE = os.environ.get("RUNTIME_DIRECTORY") or "/run/claude-switch-remote"
REQUEST = re.compile(rb"([0-9]{1,10}) ([0-9]{1,20})(?: ([qrl]))?\n?")
# The question, answered for a move between two of the emails the request ends with, the accounts kept.
QUESTION = re.compile(rb"([0-9]{1,10}) ([0-9]{1,20}) a ([!-~]{1,4000})\n?")
# /model and the alias of claude.ai's model a session moves to off a gateway's: letters alone, which no dialog takes
# for an answer.
MODEL = re.compile(rb"([0-9]{1,10}) ([0-9]{1,20}) m (opus|fable|sonnet|haiku|default)\n?")
# Where the text of an empty prompt starts, after its mark and a space, what Claude Code says once /model set the
# model, and the dialog it opens first: its title, its row that goes on, chosen, and the one that goes back.
PROMPT_TEXT = 2
MODEL_SET = "Set model to"
MODEL_QUESTION = "Switch model?"
MODEL_YES = re.compile(r"(?:\d+\. )?Yes, switch to \S")
MODEL_NO = re.compile(r"(?:\d+\. )?No, go back")
BACKSPACE = b"\x7f"
LONGEST = 4096
EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\w", re.ASCII)
# Claude Code's question when a session goes on with another account than the one it started on, 2.1.337 and later,
# as its rows read: the one that goes on and keeps the answer, the others of its list, and those of the confirmation
# that row opens. The mark before the row chosen, and the keys that move along a list and choose.
KEEP_ANSWER = "Continue, and don't ask again for "
QUESTION_ROWS = ("Exit Claude Code", "Change login")
GO_ON, GO_BACK = "Continue", "Go Back"
# The row the menu of a usage limit opens on, which only closes it, with the number Claude Code draws before it once.
MENU_STOP = re.compile(r"(?:\d+\. )?Stop and wait for limit to reset")
MARK = chr(0x276F)
NEXT, PREVIOUS, ENTER = b"\x0e", b"\x10", b"\r"
# How many rows down the list it goes at most, how long the drawing of a key is waited for, how long the screen stays
# as it is once it came, how long a move along the list is waited for until it's drawn whole, which comes late and in
# pieces on a busy computer, how long the screen stays as it is before an Enter, and how long strace may take to trace
# every thread of the session.
MOVES = 6
DRAWN = 2.0
STILL = 0.3
LATE = 6.0
STEADY = 1.0
ATTACH = 15.0
# strace on every thread of the session: its writes, each in full, every byte as \xNN, and nothing else.
TRACE = ("-f", "-qq", "-xx", "-s", "1048576", "-e", "trace=write,writev", "-e", "signal=none", "-p")
CALL = re.compile(r"(?:\[pid +\d+\] |\d+ +)?writev?\((\d+), ")
WRITTEN = re.compile(r'"((?:\\x[0-9a-f]{2})*)"')
CSI = re.compile(r"\x1b\[([0-?]*)[ -/]*([@-~])")
ESCAPE = re.compile(r"\x1b(?:\][^\x07\x1b]*(?:\x07|\x1b\\)|[()*+].|[ -/]*[0-~])")


class Refused(Exception):
    pass


def read(folder, name):
    fd = os.open(name, os.O_RDONLY | os.O_CLOEXEC, dir_fd=folder)
    try:
        data = b""
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                return data.decode("ascii", "replace")
            data += chunk
    finally:
        os.close(fd)


def process(pid, terminal=None):
    """What /proc says of PID: its name, process group, session, controlling terminal, the foreground group there, its
    start and its user ids, all of one process even when its pid is taken again meanwhile. With TERMINAL, only its
    terminal when that is another. None when it's gone."""
    try:
        folder = os.open(f"/proc/{pid}", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except OSError:
        return None
    try:
        text = read(folder, "stat")
        fields = text[text.rfind(")") + 2:].split()
        found = {"name": text[text.find("(") + 1:text.rfind(")")], "pgrp": int(fields[2]), "session": int(fields[3]),
                 "tty": int(fields[4]), "tpgid": int(fields[5]), "start": fields[19]}
        if terminal is not None and found["tty"] != terminal:
            return found
        uids = next(line.split()[1:5] for line in read(folder, "status").splitlines() if line.startswith("Uid:"))
        found["uids"] = {int(uid) for uid in uids}
        return found
    except (OSError, ValueError, IndexError, StopIteration):
        return None
    finally:
        os.close(folder)


def users_on(terminal, session):
    """The user ids of every process whose controlling terminal is TERMINAL, the terminal of SESSION. A terminal is the
    controlling terminal of one session at a time, so a process of another session with a terminal of that number is
    on another terminal: one of a container, whose pseudo-terminals are numbered from 0 too."""
    users = set()
    for entry in os.listdir("/proc"):
        if entry.isdigit():
            found = process(entry, terminal)
            if found is not None and found["tty"] == terminal and found["session"] == session:
                users |= found["uids"]
    return users


def same(pid, start, terminal):
    """True while PID is the process that started at START, and the foreground on TERMINAL."""
    found = process(pid, terminal)
    return found is not None and found["start"] == start and found["tty"] == terminal \
        and found["tpgid"] == found["pgrp"]


def held(pid, major, minor):
    """The path of the terminal MAJOR MINOR as PID holds it, as its standard input, output or error, and not /dev/pts/N: a
    container has terminals of its own under the same numbers. Raises OSError when PID holds it as none of them."""
    for number in range(3):
        path = f"/proc/{pid}/fd/{number}"
        info = os.stat(path)
        if stat.S_ISCHR(info.st_mode) and (os.major(info.st_rdev), os.minor(info.st_rdev)) == (major, minor):
            return path
    raise OSError("another terminal")


def terminal_of(uid, pid, start):
    """The terminal of the session, open, once the keys may go there. Raises Refused."""
    found = process(pid)
    if found is None or found["start"] != start:
        raise Refused("process")
    if found["uids"] != {uid}:
        raise Refused("user")
    if found["name"] != "claude":
        raise Refused("claude")
    major, minor = os.major(found["tty"]), os.minor(found["tty"])
    if major not in PTS:
        raise Refused("terminal")
    if found["tpgid"] != found["pgrp"]:
        raise Refused("foreground")
    try:
        fd = os.open(held(pid, major, minor), os.O_WRONLY | os.O_NOCTTY | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        raise Refused("terminal") from None
    try:
        info = os.fstat(fd)
        if not stat.S_ISCHR(info.st_mode) or (os.major(info.st_rdev), os.minor(info.st_rdev)) != (major, minor) \
                or info.st_uid != uid:
            raise Refused("terminal")
        if termios.tcgetattr(fd)[3] & (termios.ICANON | termios.ECHO):
            raise Refused("mode")
        if users_on(found["tty"], found["session"]) != {uid}:
            raise Refused("others")
    except BaseException:
        os.close(fd)
        raise
    return fd, found["tty"], found["session"]


def press(fd, terminal, session, uid, pid, start, second):
    """Presses Ctrl+X then SECOND in the session, on the terminal terminal_of opened, the terminal of SESSION. Raises
    Refused."""
    try:
        for index, key in enumerate((FIRST, second)):
            if index:
                time.sleep(GAP)
                if users_on(terminal, session) != {uid}:
                    raise Refused("others")
            if not same(pid, start, terminal):
                raise Refused("foreground")
            try:
                fcntl.ioctl(fd, termios.TIOCSTI, key)
            except OSError:
                raise Refused("kernel") from None
    finally:
        os.close(fd)


def cells(data, cursor=None):
    """What DATA writes on a terminal: for each row it writes on, the character it leaves in each column it writes. The
    rows and the columns count from where the cursor was, until DATA puts it at a place of its own. CURSOR, a list,
    gets where DATA leaves the cursor, row and column."""
    text = data.decode("utf-8", "replace")
    rows, row, column, saved, position = {}, 0, 0, (0, 0), 0
    while position < len(text):
        character = text[position]
        if character == "\x1b":
            control = CSI.match(text, position)
            if control:
                position = control.end()
                values = [int(value) if value.isdigit() else 0 for value in control.group(1).split(";")] \
                    if control.group(1)[:1] in tuple("0123456789;") else []
                count = values[0] if values and values[0] else 1
                final = control.group(2)
                if final in "Hf":
                    row = (values[0] if values and values[0] else 1) - 1
                    column = (values[1] if len(values) > 1 and values[1] else 1) - 1
                elif final == "A":
                    row -= count
                elif final in "Be":
                    row += count
                elif final in "Ca":
                    column += count
                elif final == "D":
                    column = max(column - count, 0)
                elif final in "G`":
                    column = count - 1
                elif final == "d":
                    row = count - 1
                elif final in "EF":
                    row, column = row + (count if final == "E" else -count), 0
                elif final == "X":
                    rows.setdefault(row, {}).update((column + offset, " ") for offset in range(count))
                continue
            other = ESCAPE.match(text, position)
            if other:
                position = other.end()
                if other.group(0) == "\x1b7":
                    saved = (row, column)
                elif other.group(0) == "\x1b8":
                    row, column = saved
                continue
        elif character == "\r":
            column = 0
        elif character == "\n":
            row += 1
        elif character == "\b":
            column = max(column - 1, 0)
        elif character == "\t":
            column = column // 8 * 8 + 8
        elif character.isprintable():
            rows.setdefault(row, {})[column] = character
            column += 2 if unicodedata.east_asian_width(character) in "WF" else 1
        position += 1
    if cursor is not None:
        cursor[:] = [row, column]
    return rows


def marked(data):
    """The text of the row of a list DATA marks as chosen, and of the other rows it writes the column of the mark of:
    None for the first when DATA marks no row, or more than one."""
    rows = cells(data)
    marks = [(row, column) for row, line in rows.items() for column, character in line.items() if character == MARK]
    if len(marks) != 1:
        return None, set()
    row, column = marks[0]

    def after(line):
        written = [place for place in line if place > column]
        return "".join(line.get(place, " ") for place in range(column + 1, max(written) + 1)).strip() if written else ""

    chosen, below = after(rows[row]), row + 1
    # A row too long for the terminal goes on below itself, where nothing is written in the column of the mark.
    while below in rows and column not in rows[below] and after(rows[below]):
        chosen, below = f"{chosen} {after(rows[below])}", below + 1
    return chosen, {after(line) for place, line in rows.items() if place != row and line.get(column) == " "} - {""}


def moved(data):
    """True once DATA draws a move along a list whole: the row it marks, alone, and the one marked before."""
    chosen, others = marked(data)
    return chosen is not None and bool(others)


def question_row(text):
    """True for a row of the list of the question."""
    return text in QUESTION_ROWS or text.startswith(KEEP_ANSWER) \
        or (text.startswith("Copy to ") and text.endswith(" and continue"))


def traced(pid, tracer):
    """True once TRACER traces every thread of PID."""
    try:
        folder = os.open(f"/proc/{pid}/task", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except OSError:
        return False
    try:
        tasks = os.listdir(folder)
        return bool(tasks) and all(next(line.split()[1] for line in read(folder, f"{task}/status").splitlines()
                                        if line.startswith("TracerPid:")) == str(tracer) for task in tasks)
    except (OSError, StopIteration, IndexError):
        return False
    finally:
        os.close(folder)


class Screen:
    """The terminal of a session, which terminal_of opened, where the keys go one at a time while strace reads what the
    session draws there in answer. It closes the terminal when it can't read it."""

    def __init__(self, fd, terminal, session, uid, pid, start):
        self.fd, self.terminal, self.session, self.uid, self.pid, self.start = fd, terminal, session, uid, pid, start
        self.tracer, self.partial = None, b""
        try:
            place, self.fds = (os.major(terminal), os.minor(terminal)), set()
            for name in os.listdir(f"/proc/{pid}/fd"):
                try:
                    info = os.stat(f"/proc/{pid}/fd/{name}")
                except PermissionError:
                    raise
                except OSError:
                    continue
                if stat.S_ISCHR(info.st_mode) and (os.major(info.st_rdev), os.minor(info.st_rdev)) == place:
                    self.fds.add(name)
            program = shutil.which("strace", path=os.environ.get("PATH") or os.defpath)
            if program is None:
                raise Refused("strace")
            if not self.fds:
                raise Refused("screen")
            self.tracer = subprocess.Popen([program, *TRACE, str(pid)], stdin=subprocess.DEVNULL,
                                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            deadline = time.monotonic() + ATTACH
            while not traced(pid, self.tracer.pid):
                if self.tracer.poll() is not None or time.monotonic() > deadline:
                    raise Refused("trace")
                time.sleep(0.05)
        except OSError:
            # The descriptors of a process of another user are for CAP_SYS_PTRACE alone, as strace is.
            self.close()
            raise Refused("trace") from None
        except BaseException:
            self.close()
            raise

    def drawn(self, wait, whole=None):
        """What the session wrote on its terminal from now: once something came, until nothing more did for STILL
        seconds, or nothing after WAIT seconds, and once WHOLE says it's all there, where it's given. For LATE seconds at
        most: a session at work never stops drawing."""
        data, begun, last = b"", time.monotonic(), None
        while True:
            until = begun + wait if last is None else last + STILL
            if whole is not None and not whole(data):
                until = begun + LATE
            left = min(until, begun + LATE) - time.monotonic()
            if left <= 0:
                return data
            if not select.select([self.tracer.stderr], [], [], left)[0]:
                continue
            chunk = os.read(self.tracer.stderr.fileno(), 65536)
            if not chunk:
                return data
            lines = (self.partial + chunk).split(b"\n")
            self.partial = lines.pop()
            for line in lines:
                text = line.decode("ascii", "replace")
                call = CALL.match(text)
                if call and call.group(1) in self.fds:
                    data += b"".join(bytes.fromhex(part.replace("\\x", "")) for part in WRITTEN.findall(text, call.end()))
                    last = time.monotonic()

    def press(self, key, steady=False, whole=None, last=False):
        """Presses KEY in the session, while it is the process that started at START, the foreground of its terminal,
        with no process of another user there: what it drew then, waited for until WHOLE says it's all there, see drawn.
        With STEADY, only once the screen stayed as it was read for a moment, no row marked since. With LAST nothing is
        read after it: the session goes on then. Raises Refused."""
        before = self.drawn(STEADY if steady else 0.05)
        if steady and MARK.encode() in before:
            raise Refused("screen")
        if not same(self.pid, self.start, self.terminal):
            raise Refused("foreground")
        if users_on(self.terminal, self.session) != {self.uid}:
            raise Refused("others")
        try:
            fcntl.ioctl(self.fd, termios.TIOCSTI, key)
        except OSError:
            raise Refused("kernel") from None
        return b"" if last else self.drawn(DRAWN, whole)

    def type(self, keys):
        """Puts KEYS in the session one byte after the other, as they come when typed fast, while it is the process that
        started at START, the foreground of its terminal, with no process of another user there: what it drew then.
        Raises Refused."""
        self.drawn(0.05)
        if not same(self.pid, self.start, self.terminal):
            raise Refused("foreground")
        if users_on(self.terminal, self.session) != {self.uid}:
            raise Refused("others")
        for key in keys:
            try:
                fcntl.ioctl(self.fd, termios.TIOCSTI, bytes((key,)))
            except OSError:
                raise Refused("kernel") from None
        return self.drawn(DRAWN)

    def close(self):
        if self.tracer is not None and self.tracer.poll() is None:
            self.tracer.send_signal(signal.SIGINT)
            try:
                self.tracer.wait(5)
            except subprocess.TimeoutExpired:
                self.tracer.kill()
                self.tracer.wait()
        if self.tracer is not None:
            self.tracer.stderr.close()
        os.close(self.fd)


def answer_question(fd, terminal, session, uid, pid, start, kept):
    """Answers Claude Code's question about the account in the session, on the terminal terminal_of opened, the
    terminal of SESSION, as the user would, when it's about a move between two of KEPT. Raises Refused."""
    screen = Screen(fd, terminal, session, uid, pid, start)
    try:
        drawing = screen.press(NEXT, whole=moved)
        chosen, others = marked(drawing)
        if not chosen or not question_row(chosen) or not all(question_row(row) for row in others):
            if drawing:
                # Another dialog, or one that can't be read: its choice goes back where it was.
                screen.press(PREVIOUS)
            raise Refused("dialog")
        for _ in range(MOVES):
            if chosen.startswith(KEEP_ANSWER):
                break
            chosen, others = marked(screen.press(NEXT, whole=moved))
            if not chosen or not question_row(chosen):
                raise Refused("screen")
        # Only the row that goes on and keeps the answer names the move, and a question about a key has none.
        named = EMAIL.findall(chosen[len(KEEP_ANSWER):]) if chosen.startswith(KEEP_ANSWER) else []
        if len(named) != 2 or named[0] == named[1] or not set(named) <= kept:
            raise Refused("accounts")
        screen.press(ENTER, steady=True)
        for _ in range(2):
            chosen, others = marked(screen.press(PREVIOUS, whole=moved))
            if (chosen, others) == (GO_ON, {GO_BACK}):
                break
            if (chosen, others) != (GO_BACK, {GO_ON}):
                raise Refused("screen")
        else:
            raise Refused("screen")
        screen.press(ENTER, steady=True, last=True)
    finally:
        screen.close()


def leave_menu(fd, terminal, session, uid, pid, start):
    """Leaves the menu Claude Code opened at a usage limit in the session, on the terminal terminal_of opened, the terminal
    of SESSION, by Enter on the row it opens on, which only closes it. Raises Refused."""
    screen = Screen(fd, terminal, session, uid, pid, start)
    try:
        drawing = screen.press(NEXT, whole=moved)
        chosen, others = marked(drawing)
        if not chosen or len(others) != 1 or not MENU_STOP.fullmatch(next(iter(others))):
            if drawing:
                # Another dialog, or the menu on a row the user went to: its choice goes back where it was.
                screen.press(PREVIOUS)
            raise Refused("dialog")
        chosen, _ = marked(screen.press(PREVIOUS, whole=moved))
        if not chosen or not MENU_STOP.fullmatch(chosen):
            raise Refused("screen")
        screen.press(ENTER, steady=True, last=True)
    finally:
        screen.close()


def written(data):
    """The text DATA writes, its rows one after the other, each run of spaces one space."""
    rows = cells(data)
    return " ".join(" ".join("".join(line.get(place, " ") for place in range(max(line) + 1)).split())
                    for _, line in sorted(rows.items()) if line)


def model_asked(data):
    """True when DATA draws the dialog /model opens while the conversation is cached for the model it leaves: its title,
    its Yes marked, alone, and its No. Its rows are read each on its own: the row below the one marked can be written
    from past the column of the mark."""
    rows = cells(data)
    marks = [(row, column) for row, line in rows.items() for column, character in line.items() if character == MARK]
    if len(marks) != 1:
        return False
    row, column = marks[0]

    def text(line, start=0):
        return " ".join("".join(line.get(place, " ") for place in range(start, max(line) + 1)).split()) if line else ""

    others = [text(line) for place, line in rows.items() if place != row]
    return MODEL_YES.match(text(rows[row], column + 1)) is not None and MODEL_QUESTION in others \
        and any(MODEL_NO.fullmatch(line) for line in others)


def typed_at(data, text, start):
    """True when DATA shows TEXT typed at the column START of the row it leaves the cursor on, right before it."""
    cursor = []
    rows = cells(data, cursor)
    row, column = cursor
    line = rows.get(row, {})
    return column == start + len(text) and "".join(line.get(start + index, "") for index in range(len(text))) == text


def switch_model(fd, terminal, session, uid, pid, start, alias):
    """Runs /model ALIAS in the session, on the terminal terminal_of opened, the terminal of SESSION, at its empty prompt:
    what it types must show there, then Enter, and Yes in the dialog of /model when it asks first. Where the prompt held
    text, what it typed is taken back. Raises Refused."""
    screen = Screen(fd, terminal, session, uid, pid, start)
    typed = 0
    try:
        drawing = screen.type(b"/model")
        typed = len("/model")
        chosen, _ = marked(drawing)
        if not typed_at(drawing, "/model", PROMPT_TEXT) or not re.match(r"/model(\s|$)", chosen or ""):
            raise Refused("prompt")
        drawing = screen.type(f" {alias}".encode())
        typed += len(f" {alias}")
        if not typed_at(drawing, f" {alias}", PROMPT_TEXT + len("/model")):
            raise Refused("prompt")
        drawing = screen.press(ENTER, steady=True)
        typed = 0
        if model_asked(drawing):
            drawing = screen.press(ENTER, steady=True)
        if MODEL_SET not in written(drawing):
            raise Refused("screen")
    except Refused:
        if typed:
            # Nothing was sent: what was typed goes, the text the prompt held stays.
            with contextlib.suppress(Refused):
                screen.type(BACKSPACE * typed)
        raise
    finally:
        screen.close()


def answer(uid, request):
    match = REQUEST.fullmatch(request)
    question = None if match else QUESTION.fullmatch(request)
    model = None if match or question else MODEL.fullmatch(request)
    kept = set(question.group(3).decode().split(",")) if question else set()
    if (match or question or model) is None or not all(EMAIL.fullmatch(email) for email in kept):
        print(f"refused (request) for uid {uid}", file=sys.stderr)
        return "refused request"
    found = match or question or model
    pid, start = int(found.group(1)), found.group(2).decode()
    letter = "a" if question else "m" if model else (match.group(3) or b"q").decode()
    os.makedirs(STATE, mode=0o700, exist_ok=True)
    with open(os.path.join(STATE, "lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for name in os.listdir(STATE):
            path = os.path.join(STATE, name)
            try:
                if name != "lock" and time.time() - os.stat(path).st_mtime > 3600:
                    os.unlink(path)
            except OSError:
                pass
        mark = os.path.join(STATE, f"{uid}-{pid}-{start}-{letter}")
        try:
            if os.path.exists(mark) and time.time() - os.stat(mark).st_mtime < AGAIN:
                raise Refused("again")
            fd, terminal, session = terminal_of(uid, pid, start)
            # From here on it counts as done, whatever the kernel says.
            try:
                if question:
                    answer_question(fd, terminal, session, uid, pid, start, kept)
                elif model:
                    switch_model(fd, terminal, session, uid, pid, start, model.group(3).decode())
                elif letter == "l":
                    leave_menu(fd, terminal, session, uid, pid, start)
                else:
                    press(fd, terminal, session, uid, pid, start, SECOND[letter])
            finally:
                open(mark, "w").close()
        except Refused as refusal:
            print(f"refused ({refusal.args[0]}) for uid {uid}, pid {pid}", file=sys.stderr)
            return f"refused {refusal.args[0]}"
    if question:
        print(f"answered the question about the account for uid {uid}, pid {pid}", file=sys.stderr)
        return "answered"
    if model:
        print(f"ran /model {model.group(3).decode()} for uid {uid}, pid {pid}", file=sys.stderr)
        return "switched"
    if letter == "l":
        print(f"left the menu of a usage limit for uid {uid}, pid {pid}", file=sys.stderr)
        return "left"
    print(f"pressed Ctrl+X Ctrl+{letter.upper()} for uid {uid}, pid {pid}", file=sys.stderr)
    return "pressed"


def main():
    connection = socket.socket(fileno=0)
    try:
        connection.settimeout(5)
        _, uid, _ = struct.unpack("3i", connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED,
                                                              struct.calcsize("3i")))
        request = b""
        while not request.endswith(b"\n") and len(request) <= LONGEST:
            chunk = connection.recv(LONGEST)
            if not chunk:
                break
            request += chunk
        connection.sendall(answer(uid, request).encode() + b"\n")
    except OSError:
        return 1
    finally:
        connection.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
