"""Windows: leads Claude Code's own sign-in for claude-switch login, so the code the browser shows is pasted where it
shows. Claude Code's prompt for it hides what is typed, so a person can't tell whether a paste went in.

It runs COMMAND, claude auth login, on a pseudo console of its own, so wide that its link is never wrapped, and reads
what Claude Code draws there. It prints the link once Claude Code shows it, then asks for the code in this console,
where each key typed or pasted shows, and types it into Claude Code once Enter ends it. A sign-in the browser finishes
by itself, with no code, ends the question. It ends with Claude Code's exit status, 0 once it signed in. Ctrl+C ends
Claude Code too. Without a console to ask in, the code is read as a line of the standard input. As share/signin.py does
on a pseudo-terminal for Linux; Windows has the pseudo console since Windows 10 1809.

    signin.py -- COMMAND...

With FLOW, CODE and DEADLINE first it leads the sign-in for claude-switch login start instead, as share/signin.py does,
so another program can drive it. It keeps where the sign-in stands in FLOW, a JSON file claude-switch login state reads:
enter-code with the link once Claude Code shows it, working once the code is typed, failed with Claude Code's own words,
or expired. The code comes in CODE, a file claude-switch login input writes and this takes away as it types it. It ends
with Claude Code's exit status, 0 once it signed in, or 124 when DEADLINE, in seconds since the epoch, passed first.
claude-switch login cancel marks FLOW cancelled, which ends Claude Code and this, since no signal ends a process of
Windows with its cleanup. Nothing here keeps or shows the code.

    signin.py FLOW CODE DEADLINE -- COMMAND...
"""
import contextlib
import ctypes
import json
import os
import pathlib
import re
import subprocess
import sys
import threading
import time
from ctypes import wintypes

LINK = re.compile(r"https://[^\s\x1b\x07\"'<>]+")
ESCAPES = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[()][0-9A-Za-z]|\x1b[@-_=>78]")
# The pseudo console draws lines by moving the cursor, not always with a new line, and spaces by moving it right.
MOVES = re.compile(r"\x1b\[[0-9;]*[HfEFd]")
RIGHT = re.compile(r"\x1b\[(\d*)C")
# Columns and rows of the pseudo console: a link of a few hundred characters stays on one line.
SIZE = (500, 50)
# How long Claude Code has to sign in once the code is typed, and to end once it's told to.
AFTER_CODE = 120.0
GRACE = 2.0

EXTENDED_STARTUPINFO_PRESENT = 0x00080000
CREATE_UNICODE_ENVIRONMENT = 0x00000400
PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE = 0x00020016
STARTF_USESTDHANDLES = 0x00000100
WAIT_OBJECT_0 = 0


class Coord(ctypes.Structure):
    _fields_ = (("X", wintypes.SHORT), ("Y", wintypes.SHORT))


class StartupInfo(ctypes.Structure):
    _fields_ = (("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR), ("lpDesktop", wintypes.LPWSTR),
                ("lpTitle", wintypes.LPWSTR), ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
                ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD), ("dwXCountChars", wintypes.DWORD),
                ("dwYCountChars", wintypes.DWORD), ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD), ("lpReserved2", ctypes.c_void_p),
                ("hStdInput", wintypes.HANDLE), ("hStdOutput", wintypes.HANDLE), ("hStdError", wintypes.HANDLE))


class StartupInfoEx(ctypes.Structure):
    _fields_ = (("StartupInfo", StartupInfo), ("lpAttributeList", ctypes.c_void_p))


class ProcessInformation(ctypes.Structure):
    _fields_ = (("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE), ("dwProcessId", wintypes.DWORD),
                ("dwThreadId", wintypes.DWORD))


def kernel32():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreatePipe.argtypes = (ctypes.POINTER(wintypes.HANDLE), ctypes.POINTER(wintypes.HANDLE), ctypes.c_void_p,
                                  wintypes.DWORD)
    kernel.CreatePseudoConsole.argtypes = (Coord, wintypes.HANDLE, wintypes.HANDLE, wintypes.DWORD,
                                           ctypes.POINTER(wintypes.HANDLE))
    kernel.CreatePseudoConsole.restype = ctypes.c_long
    kernel.ClosePseudoConsole.argtypes = (wintypes.HANDLE,)
    kernel.ClosePseudoConsole.restype = None
    kernel.InitializeProcThreadAttributeList.argtypes = (ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
                                                         ctypes.POINTER(ctypes.c_size_t))
    kernel.UpdateProcThreadAttribute.argtypes = (ctypes.c_void_p, wintypes.DWORD, ctypes.c_size_t, ctypes.c_void_p,
                                                 ctypes.c_size_t, ctypes.c_void_p, ctypes.c_void_p)
    kernel.DeleteProcThreadAttributeList.argtypes = (ctypes.c_void_p,)
    kernel.DeleteProcThreadAttributeList.restype = None
    kernel.CreateProcessW.argtypes = (wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p,
                                      wintypes.BOOL, wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR,
                                      ctypes.POINTER(StartupInfo), ctypes.POINTER(ProcessInformation))
    kernel.ReadFile.argtypes = (wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                                ctypes.c_void_p)
    kernel.WriteFile.argtypes = (wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                                 ctypes.c_void_p)
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel.TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
    return kernel


class Pseudo:
    """COMMAND running on a pseudo console of its own: what it draws, as a person sees it, gathers in self.text."""

    def __init__(self, command):
        self.kernel = kernel32()
        self.text, self.lock, self.console = "", threading.Lock(), None
        in_read, self.input = wintypes.HANDLE(), wintypes.HANDLE()
        self.output, out_write = wintypes.HANDLE(), wintypes.HANDLE()
        if not self.kernel.CreatePipe(ctypes.byref(in_read), ctypes.byref(self.input), None, 0) or \
                not self.kernel.CreatePipe(ctypes.byref(self.output), ctypes.byref(out_write), None, 0):
            raise ctypes.WinError(ctypes.get_last_error())
        console = wintypes.HANDLE()
        result = self.kernel.CreatePseudoConsole(Coord(*SIZE), in_read, out_write, 0, ctypes.byref(console))
        if result != 0:
            raise OSError(f"CreatePseudoConsole failed: 0x{result & 0xFFFFFFFF:08x}")
        self.console = console
        size = ctypes.c_size_t()
        self.kernel.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(size))
        self.attributes = ctypes.create_string_buffer(size.value)
        if not self.kernel.InitializeProcThreadAttributeList(self.attributes, 1, 0, ctypes.byref(size)) or \
                not self.kernel.UpdateProcThreadAttribute(self.attributes, 0, PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE,
                                                          console, ctypes.sizeof(wintypes.HANDLE), None, None):
            raise ctypes.WinError(ctypes.get_last_error())
        start = StartupInfoEx()
        start.StartupInfo.cb = ctypes.sizeof(StartupInfoEx)
        # No standard handle of this process, whose own may be pipes: Claude Code takes those of the pseudo console.
        start.StartupInfo.dwFlags = STARTF_USESTDHANDLES
        start.lpAttributeList = ctypes.cast(self.attributes, ctypes.c_void_p)
        block = "".join(f"{key}={value}\0" for key, value in sorted(os.environ.items(), key=lambda item:
                                                                       item[0].upper())) + "\0"
        environment = ctypes.create_unicode_buffer(block, len(block))
        line = ctypes.create_unicode_buffer(subprocess.list2cmdline(command))
        self.process = ProcessInformation()
        if not self.kernel.CreateProcessW(None, line, None, None, False,
                                          EXTENDED_STARTUPINFO_PRESENT | CREATE_UNICODE_ENVIRONMENT, environment,
                                          None, ctypes.byref(start.StartupInfo), ctypes.byref(self.process)):
            raise ctypes.WinError(ctypes.get_last_error())
        # The pseudo console holds its own copies of these ends.
        self.kernel.CloseHandle(in_read)
        self.kernel.CloseHandle(out_write)
        self.kernel.CloseHandle(self.process.hThread)
        self.reader = threading.Thread(target=self.read, daemon=True)
        self.reader.start()

    def read(self):
        buffer = ctypes.create_string_buffer(65536)
        count = wintypes.DWORD()
        pending = b""
        while self.kernel.ReadFile(self.output, buffer, len(buffer), ctypes.byref(count), None) and count.value:
            pending += buffer.raw[:count.value]
            # A character cut between two reads waits for its other bytes.
            try:
                chunk, pending = pending.decode("utf-8"), b""
            except UnicodeDecodeError as error:
                if len(pending) - error.start > 3:
                    chunk, pending = pending.decode("utf-8", "replace"), b""
                else:
                    chunk, pending = pending[:error.start].decode("utf-8"), pending[error.start:]
            with self.lock:
                self.text += text_of(chunk)

    def shown(self):
        with self.lock:
            return self.text

    def status(self):
        """Claude Code's exit status, None while it runs."""
        if self.kernel.WaitForSingleObject(self.process.hProcess, 0) != WAIT_OBJECT_0:
            return None
        code = wintypes.DWORD()
        self.kernel.GetExitCodeProcess(self.process.hProcess, ctypes.byref(code))
        return code.value

    def wait(self, seconds):
        deadline = time.monotonic() + seconds
        while (status := self.status()) is None and time.monotonic() < deadline:
            time.sleep(0.1)
        return status

    def type(self, text):
        data = text.encode("utf-8")
        written = wintypes.DWORD()
        self.kernel.WriteFile(self.input, data, len(data), ctypes.byref(written), None)

    def end(self):
        """Ctrl+C to Claude Code, then the end of its process once GRACE passed."""
        if self.status() is None:
            self.type("\x03")
            if self.wait(GRACE) is None:
                self.kernel.TerminateProcess(self.process.hProcess, 130)
                self.wait(GRACE)

    def close(self):
        # The pseudo console ends what still runs on it and breaks the pipe the reader waits on.
        if self.console is not None:
            self.kernel.ClosePseudoConsole(self.console)
            self.console = None
        self.reader.join(GRACE)
        for handle in (self.input, self.output, self.process.hProcess):
            with contextlib.suppress(Exception):
                self.kernel.CloseHandle(handle)


def text_of(chunk):
    """What a person sees of CHUNK, drawn on the pseudo console: its lines, without the escapes of the terminal."""
    chunk = RIGHT.sub(lambda match: " " * int(match.group(1) or 1), MOVES.sub("\n", chunk))
    return ESCAPES.sub("", chunk).replace("\r", "\n")


def link_in(text):
    """The link of the sign-in in TEXT: the one to authorize, else the first one shown."""
    links = LINK.findall(text)
    return next((link for link in links if "/oauth/authorize" in link), links[0] if links else None)


def last_words(text, code=""):
    """The last line Claude Code said, which says why a sign-in failed: never the one that shows the CODE typed."""
    lines = [line.strip() for line in text.split("\n") if line.strip()]
    return next((line for line in reversed(lines)
                 if not line.startswith(("Paste code", "Signing in")) and not (code and code in line)), None)


def ask_code(pseudo):
    """The code typed or pasted in this console, each key shown as it comes, until Enter. None when Claude Code ended
    first, signed in by the browser alone or not at all."""
    if not sys.stdin.isatty():
        line = sys.stdin.readline()
        return line.strip() or None
    import msvcrt

    code = ""
    while True:
        if pseudo.status() is not None:
            print()
            return None
        if not msvcrt.kbhit():
            time.sleep(0.05)
            continue
        key = msvcrt.getwch()
        if key in ("\x00", "\xe0"):
            # The second half of an arrow or a function key.
            msvcrt.getwch()
        elif key in ("\r", "\n"):
            if code.strip():
                print()
                return code.strip()
        elif key == "\x03":
            raise KeyboardInterrupt
        elif key == "\x08":
            if code:
                code = code[:-1]
                sys.stdout.write("\b \b")
        elif key == "\x15":
            # Ctrl+U clears what was typed.
            sys.stdout.write("\b \b" * len(code))
            code = ""
        elif key >= " ":
            code += key
            sys.stdout.write(key)
        sys.stdout.flush()


FINAL = ("done", "failed", "cancelled", "expired")


def state_of(flow, tries=1):
    """What FLOW holds, {} when it can't be read in TRIES tries: another run may be renaming it into place."""
    for attempt in range(tries):
        try:
            state = json.loads(flow.read_text(encoding="utf-8"))
            return state if isinstance(state, dict) else {}
        except (OSError, ValueError):
            if attempt + 1 < tries:
                time.sleep(0.05)
    return {}


def update(flow, **fields):
    """Writes FIELDS into FLOW, unless the sign-in ended already: a cancel wins over what this was about to say."""
    state = state_of(flow, tries=40)
    if not state or state.get("state") in FINAL:
        return
    state.update(fields)
    temporary = flow.with_name(f"{flow.name}.{os.getpid()}")
    with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as handle:
        handle.write(json.dumps(state))
    for _ in range(50):
        try:
            os.replace(temporary, flow)
            return
        except PermissionError:
            # A reader has FLOW open for a moment.
            time.sleep(0.1)
    os.replace(temporary, flow)


def lead(flow, code_file, deadline, command):
    """Leads the sign-in for claude-switch login start: see the help of this file. Claude Code's exit status."""
    try:
        pseudo = Pseudo(command)
    except (OSError, AttributeError) as error:
        update(flow, state="failed", words=f"The sign-in can't run on a pseudo console here: {error}")
        return 1
    typed, url, code, before = False, None, "", 0
    try:
        while (status := pseudo.status()) is None:
            if time.time() > deadline:
                pseudo.end()
                update(flow, state="expired", words="The sign-in took too long: start another one.")
                return 124
            if state_of(flow).get("state") in FINAL:
                # Cancelled, or ended by another run: Claude Code ends with it.
                pseudo.end()
                return 130
            if url is None:
                url = link_in(pseudo.shown())
                if url is not None:
                    update(flow, state="enter-code", url=url,
                           words="Open the link, sign in, then give the code it shows.")
            elif not typed and code_file.exists():
                try:
                    code = code_file.read_text(encoding="utf-8").strip()
                finally:
                    code_file.unlink(missing_ok=True)
                if code:
                    before = len(pseudo.shown())
                    pseudo.type(code + "\r")
                    typed = True
                    update(flow, state="working", words="Signing in.")
            time.sleep(0.1)
        # What Claude Code drew last, its words when it failed, comes through the reader a moment later.
        time.sleep(0.3)
        if status != 0:
            text = pseudo.shown()[before:] if typed else pseudo.shown()
            update(flow, state="failed", words=last_words(text, code) or "The sign-in failed.")
        return status
    finally:
        pseudo.end()
        pseudo.close()


def main(argv):
    if len(argv) >= 5 and argv[3] == "--":
        return lead(pathlib.Path(argv[0]), pathlib.Path(argv[1]), float(argv[2]), argv[4:])
    if len(argv) < 2 or argv[0] != "--":
        print(__doc__.strip().splitlines()[-1].strip(), file=sys.stderr)
        print("    signin.py -- COMMAND...", file=sys.stderr)
        return 2
    command = argv[1:]
    try:
        pseudo = Pseudo(command)
    except (OSError, AttributeError) as error:
        # A Windows without the pseudo console: Claude Code asks in this console, as it would without claude-switch.
        print(f"The sign-in runs in Claude Code's own prompt here ({error}).", file=sys.stderr)
        return subprocess.run(command).returncode
    code = ""
    try:
        url = None
        while url is None:
            status = pseudo.status()
            if status is not None:
                time.sleep(0.2)
                if status != 0:
                    print(last_words(pseudo.shown()) or "The sign-in failed.", file=sys.stderr)
                return status
            url = link_in(pseudo.shown())
            time.sleep(0.1)
        print(f"Sign in with the browser. If it didn't open, open this link:\n\n  {url}\n")
        sys.stdout.write("Paste the code the page shows, then Enter (it shows as you paste it): ")
        sys.stdout.flush()
        code = ask_code(pseudo)
        if code is None:
            status = pseudo.wait(GRACE)
        else:
            before = len(pseudo.shown())
            pseudo.type(code + "\r")
            print("Signing in...")
            status = pseudo.wait(AFTER_CODE)
            if status is None:
                print("Claude Code took the code but didn't finish signing in.", file=sys.stderr)
                pseudo.end()
                return 1
            if status != 0:
                time.sleep(0.2)
                print(last_words(pseudo.shown()[before:], code) or "The sign-in failed.", file=sys.stderr)
        return status if status is not None else 1
    except KeyboardInterrupt:
        print()
        pseudo.end()
        return 130
    finally:
        pseudo.end()
        pseudo.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
