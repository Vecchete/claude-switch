#!/usr/bin/env python3
"""Stands in for a Claude Code session in a terminal, on Windows. Started in a console of its own with no window
(CREATE_NO_WINDOW), it shows the prompt of Claude Code there with the cursor after it and TEXT typed at it, writes the
record Claude Code keeps in SESSIONS, and logs in LOG each key it reads, with the status its record has at that moment
and when it came. Enter after /remote-control, with a name after it or not, or Ctrl+X then Ctrl+Q within 3 seconds,
sets bridgeSessionId in its record to BRIDGE, session_new by default, as /remote-control and the key claude-switch
binds to it do in Claude Code, unless --stuck. Ctrl+X then Ctrl+R
within 3 seconds sets statusUpdatedAt there, as the turn /after-switch starts does, unless --deaf. The keys leave TEXT
as it is. With --no-console it is started with no console at all (DETACHED_PROCESS): it only writes its record and
waits, a session of a terminal whose console nothing can read. Windows only.

Before the time LOG.off holds, in seconds since 1970, those keys open the dialog of Remote Control instead, as
/remote-control does until Claude Code turned Remote Control off, and with --asks they open the dialog TEXT: the
session waits on it, its record says so, and the console shows it alone. Escape, or Enter on its Continue, closes it
and shows the prompt again, unless --stubborn. With --quoting the words of that dialog show above the prompt. With
--menu it starts on the menu Claude Code opens at a usage limit that resets more than 24 hours later, its row ROW
chosen, which Enter closes.

Usage: fake-session.py SESSIONS NAME LOG [--status STATUS] [--typed TEXT] [--entrypoint NAME] [--no-bridge] [--stuck]
                       [--deaf] [--no-console] [--asks TEXT] [--stubborn] [--quoting] [--bridge BRIDGE] [--menu ROW]
"""
import argparse
import ctypes
import json
import msvcrt
import os
import pathlib
import time
from ctypes import wintypes


def creation_time():
    """When this process started, as Claude Code writes it in procStart on Windows."""
    kernel = ctypes.windll.kernel32
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
    times = [wintypes.FILETIME() for _ in range(4)]
    kernel.GetProcessTimes(kernel.GetCurrentProcess(), *(ctypes.byref(entry) for entry in times))
    return str(times[0].dwHighDateTime << 32 | times[0].dwLowDateTime)


# The dialog /remote-control opens while Remote Control is still on after Claude Code dropped it, as Claude Code 2.1.332
# draws it, shorter, ending with its keys, where the cursor stays.
DIALOG = "\r\n".join([
    "  Remote Control",
    "",
    "  × Remote Control isn't connected.",
    "  signed-in claude.ai account or organization changed on this machine",
    "",
    "    Disconnect this session",
    "  ❯ Continue",
    "",
    "  ↑/↓ to navigate · Enter to select · Esc to close",
])


def limit_menu(chosen):
    """The menu Claude Code opens at a usage limit that resets more than 24 hours later, its row CHOSEN marked as a
    console of Windows that isn't Windows Terminal shows the mark."""
    rows = ("Stop and wait for limit to reset", "Wait here, then continue automatically at Dec 31, 11:50pm",
            "Upgrade your plan")
    return "\r\n".join(["> /rate-limit-options", chr(0x2500) * 60, "", "  What do you want to do?", "",
                        *(f"  {'>' if number == chosen else ' '} {number}. {row}" for number, row in enumerate(rows, 1)),
                        "", "  enter to confirm · esc to cancel"])


class Coord(ctypes.Structure):
    _fields_ = (("X", wintypes.SHORT), ("Y", wintypes.SHORT))


class Buffer(ctypes.Structure):
    _fields_ = (("dwSize", Coord), ("dwCursorPosition", Coord), ("wAttributes", wintypes.WORD),
                ("srWindow", wintypes.SMALL_RECT), ("dwMaximumWindowSize", Coord))


def show(text, clear=False):
    """TEXT in this console from where its cursor is, which stays after it. With CLEAR, on a console emptied first, from
    its top."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                                   wintypes.DWORD, wintypes.HANDLE)
    kernel.WriteConsoleW.argtypes = (wintypes.HANDLE, wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                                     wintypes.LPVOID)
    kernel.GetConsoleScreenBufferInfo.argtypes = (wintypes.HANDLE, ctypes.POINTER(Buffer))
    kernel.FillConsoleOutputCharacterW.argtypes = (wintypes.HANDLE, wintypes.WCHAR, wintypes.DWORD, Coord,
                                                   ctypes.POINTER(wintypes.DWORD))
    kernel.SetConsoleCursorPosition.argtypes = (wintypes.HANDLE, Coord)
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.CreateFileW("CONOUT$", 0xC0000000, 3, None, 3, 0, None)
    written = wintypes.DWORD()
    if clear:
        buffer = Buffer()
        kernel.GetConsoleScreenBufferInfo(handle, ctypes.byref(buffer))
        kernel.FillConsoleOutputCharacterW(handle, " ", buffer.dwSize.X * buffer.dwSize.Y, Coord(0, 0),
                                           ctypes.byref(written))
        kernel.SetConsoleCursorPosition(handle, Coord(0, 0))
    kernel.WriteConsoleW(handle, text, len(text), ctypes.byref(written), None)
    kernel.CloseHandle(handle)


def remote_off_at(log):
    """When Claude Code turns Remote Control off in this session, from LOG.off: 0 when nothing says so."""
    try:
        return float(pathlib.Path(f"{log}.off").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0


def read(path):
    """The record at PATH. The test replaces it now and then, so a read that meets the replace tries again."""
    for _ in range(100):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            time.sleep(0.05)
    return {}


def put(path, data):
    """DATA in PATH, written aside and renamed over it, so a reader never finds it half written."""
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(data), encoding="utf-8")
    for _ in range(100):
        try:
            os.replace(temporary, path)
            return
        except PermissionError:
            time.sleep(0.05)
    os.replace(temporary, path)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("sessions")
    parser.add_argument("name")
    parser.add_argument("log")
    parser.add_argument("--status", default="idle")
    parser.add_argument("--typed", default="")
    parser.add_argument("--entrypoint", default="cli")
    parser.add_argument("--no-bridge", action="store_true")
    parser.add_argument("--stuck", action="store_true")
    parser.add_argument("--deaf", action="store_true")
    parser.add_argument("--no-console", action="store_true")
    parser.add_argument("--asks", default="")
    parser.add_argument("--stubborn", action="store_true")
    parser.add_argument("--quoting", action="store_true")
    parser.add_argument("--bridge", default="session_new")
    parser.add_argument("--menu", type=int, default=0)
    arguments = parser.parse_args()
    record = pathlib.Path(arguments.sessions) / f"{os.getpid()}.json"
    prompt = chr(0x276F) + chr(0xA0) + arguments.typed
    if not arguments.no_console:
        show(limit_menu(arguments.menu) if arguments.menu else
             ("  × Remote Control isn't connected.\r\n\r\n" if arguments.quoting else "") + prompt)
    data = {"pid": os.getpid(), "procStart": creation_time(), "kind": "interactive", "status": arguments.status,
            "name": arguments.name, "entrypoint": arguments.entrypoint}
    if not arguments.no_bridge:
        data["bridgeSessionId"] = "session_old"
    put(record, data)
    while arguments.no_console:
        time.sleep(60)

    def remote_control():
        """What /remote-control does here: a dialog the session waits on, True, until Claude Code turned Remote Control
        off or with --asks, else Remote Control on, unless --stuck."""
        if arguments.asks or time.time() < remote_off_at(arguments.log):
            show(arguments.asks or DIALOG, clear=True)
            put(record, dict(read(record), status="waiting", waitingFor="dialog open"))
            return True
        if not arguments.stuck:
            put(record, dict(read(record), bridgeSessionId=arguments.bridge))
        return False

    typed, chord, dialog = "", None, arguments.menu > 0
    with open(arguments.log, "a", encoding="utf-8") as log:
        while True:
            key = msvcrt.getwch()
            log.write(json.dumps({"key": key, "status": read(record).get("status"), "at": time.time()}) + "\n")
            log.flush()
            if dialog:
                # The dialog takes the keys: Escape, or Enter on the row chosen, closes it.
                if key in ("\x1b", "\r") and not arguments.stubborn:
                    dialog = False
                    show(prompt, clear=True)
                    data = read(record)
                    data.pop("waitingFor", None)
                    put(record, dict(data, status="idle"))
                continue
            # Claude Code waits 3 seconds for the second key of a chord, and a key a binding takes isn't typed.
            if key == "\x18":
                chord = time.monotonic()
                continue
            if key in ("\x11", "\x12") and chord is not None and time.monotonic() - chord <= 3:
                chord = None
                if key == "\x11":
                    dialog = remote_control()
                elif not arguments.deaf:
                    put(record, dict(read(record), statusUpdatedAt=int(time.time() * 1000)))
                continue
            chord = None
            if key != "\r":
                typed += key
                continue
            if typed == "/remote-control" or typed.startswith("/remote-control "):
                dialog = remote_control()
            typed = ""


if __name__ == "__main__":
    main()
