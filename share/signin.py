#!/usr/bin/env -S python3 -I
"""Leads Claude Code's own sign-in for claude-switch login start, so another program can drive it.

It runs COMMAND, claude auth login, on a pseudo-terminal of its own, so wide that its link is never wrapped, and the
caller gives it no display and a browser that opens nothing: the person opens the link wherever they like. It keeps
where the sign-in stands in FLOW, a JSON file claude-switch login state reads: enter-code with the link once Claude
Code shows it, working once the code is typed, failed with Claude Code's own words, or expired. The code comes in
CODE, a file claude-switch login input writes and this takes away as it types it. It ends with Claude Code's exit
status, 0 once it signed in, or 124 when DEADLINE, in seconds since the epoch, passed first. A TERM, from claude-switch
login cancel, ends Claude Code too. Nothing here keeps or shows the code.

    signin.py FLOW CODE DEADLINE -- COMMAND...
"""
import fcntl
import json
import os
import pathlib
import pty
import re
import select
import signal
import struct
import sys
import termios
import time

LINK = re.compile(r"https://[^\s\x1b\x07\"'<>]+")
ESCAPES = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[()][0-9A-Za-z]|\x1b[@-_=>78]")
FINAL = ("done", "failed", "cancelled", "expired")
# Rows and columns of the terminal: a link of a few hundred characters stays on one line.
SIZE = (50, 500)
# How long Claude Code has to end once it's told to, before it's killed.
GRACE = 2.0


def update(flow, **fields):
    """Writes FIELDS into FLOW, unless the sign-in ended already: a cancel wins over what this was about to say."""
    try:
        state = json.loads(flow.read_text())
    except (OSError, ValueError):
        return
    if not isinstance(state, dict) or state.get("state") in FINAL:
        return
    state.update(fields)
    temporary = flow.with_name(f"{flow.name}.{os.getpid()}")
    with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as handle:
        handle.write(json.dumps(state))
    os.replace(temporary, flow)


def text_of(raw):
    """What a person sees of RAW, the bytes Claude Code drew: its lines, without the escapes of the terminal."""
    return ESCAPES.sub("", raw.decode("utf-8", "replace")).replace("\r", "\n")


def link_in(text):
    """The link of the sign-in in TEXT: the one to authorize, else the first one shown."""
    links = LINK.findall(text)
    return next((link for link in links if "/oauth/authorize" in link), links[0] if links else None)


def last_words(text, code=""):
    """The last line Claude Code said, which says why a sign-in failed: never the one that shows the CODE typed."""
    lines = [line.strip() for line in text.split("\n") if line.strip()]
    return next((line for line in reversed(lines)
                 if not line.startswith(("Paste code", "Signing in")) and not (code and code in line)), None)


def end(pid):
    """Ends Claude Code: TERM, then KILL once GRACE passed."""
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return
    deadline = time.monotonic() + GRACE
    while time.monotonic() < deadline:
        done, _ = os.waitpid(pid, os.WNOHANG)
        if done:
            return
        time.sleep(0.05)
    try:
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
    except OSError:
        pass


def main(argv):
    if len(argv) < 5 or argv[3] != "--":
        print(__doc__.strip().splitlines()[-1].strip(), file=sys.stderr)
        return 2
    flow, code_file, deadline, command = pathlib.Path(argv[0]), pathlib.Path(argv[1]), float(argv[2]), argv[4:]
    pid, master = pty.fork()
    if pid == 0:
        fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", SIZE[0], SIZE[1], 0, 0))
        try:
            os.execvp(command[0], command)
        finally:
            os._exit(127)

    def stop(*_):
        end(pid)
        sys.exit(143)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    shown, after, typed, url, status, code = "", "", False, None, None, ""
    while status is None:
        if time.time() > deadline:
            end(pid)
            update(flow, state="expired", words="The sign-in took too long: start another one.")
            return 124
        ready, _, _ = select.select([master], [], [], 0.2)
        if ready:
            try:
                chunk = os.read(master, 65536)
            except OSError:
                chunk = b""
            if chunk:
                text = text_of(chunk)
                if typed:
                    after += text
                else:
                    shown += text
                    if url is None and (found := link_in(shown)):
                        url = found
                        update(flow, state="enter-code", url=url,
                               words="Open the link, sign in, then give the code it shows.")
        if not typed and url is not None and code_file.exists():
            try:
                code = code_file.read_text().strip()
            finally:
                code_file.unlink(missing_ok=True)
            if code:
                os.write(master, code.encode() + b"\r")
                typed = True
                update(flow, state="working", words="Signing in.")
        done, wait_status = os.waitpid(pid, os.WNOHANG)
        if done:
            status = os.waitstatus_to_exitcode(wait_status)
    # What Claude Code drew last, its words when it failed, is still in the terminal.
    while True:
        ready, _, _ = select.select([master], [], [], 0.1)
        if not ready:
            break
        try:
            chunk = os.read(master, 65536)
        except OSError:
            break
        if not chunk:
            break
        if typed:
            after += text_of(chunk)
        else:
            shown += text_of(chunk)
    if status != 0:
        update(flow, state="failed", words=last_words(after if typed else shown, code) or "The sign-in failed.")
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
