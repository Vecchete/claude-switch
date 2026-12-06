#!/usr/bin/env python3
"""Drives a program in a console for windows/tests/test-prompt.py, on Windows. host runs COMMAND in the console it was
started in, which the test gives no window (CREATE_NO_WINDOW), and stays after it so the console can still be read: it
writes the exit status of COMMAND to EXIT, and the modes of the console before and after it to MODES, as JSON. With
--vt-input it turns on ENABLE_VIRTUAL_TERMINAL_INPUT first, as a program before may leave it.

The other requests attach to the console of the process PID with no console of their own (DETACHED_PROCESS), as
usage.py remote console does: screen prints the lines of its window, cursor whether its cursor shows (1 or 0),
attributes Y the attributes of the line Y of its window in hexadecimal, keys presses each KEY there as a keyboard would,
and ctrl-c sends Ctrl+C to its programs. A KEY is a character, or up, down, home, end, enter, escape or space, with
shift+, alt+ or ctrl+ before it, and ctrl+d.

Usage: console-keys.py host EXIT MODES [--vt-input] COMMAND...
       console-keys.py PID screen|cursor|attributes Y|keys KEY...|ctrl-c
"""
import ctypes
import json
import pathlib
import subprocess
import sys
import time
from ctypes import wintypes


class Coord(ctypes.Structure):
    _fields_ = (("X", wintypes.SHORT), ("Y", wintypes.SHORT))


class Buffer(ctypes.Structure):
    _fields_ = (("dwSize", Coord), ("dwCursorPosition", Coord), ("wAttributes", wintypes.WORD),
                ("srWindow", wintypes.SMALL_RECT), ("dwMaximumWindowSize", Coord))


class CursorInfo(ctypes.Structure):
    _fields_ = (("dwSize", wintypes.DWORD), ("bVisible", wintypes.BOOL))


class Key(ctypes.Structure):
    _fields_ = (("bKeyDown", wintypes.BOOL), ("wRepeatCount", wintypes.WORD), ("wVirtualKeyCode", wintypes.WORD),
                ("wVirtualScanCode", wintypes.WORD), ("UnicodeChar", wintypes.WCHAR),
                ("dwControlKeyState", wintypes.DWORD))


class Event(ctypes.Union):
    # A key event is as large as the largest event of the union, a mouse event.
    _fields_ = (("KeyEvent", Key),)


class Record(ctypes.Structure):
    _fields_ = (("EventType", wintypes.WORD), ("Event", Event))


kernel = ctypes.WinDLL("kernel32", use_last_error=True)
user = ctypes.WinDLL("user32")
kernel.AttachConsole.argtypes = (wintypes.DWORD,)
kernel.SetConsoleCtrlHandler.argtypes = (wintypes.LPVOID, wintypes.BOOL)
kernel.GenerateConsoleCtrlEvent.argtypes = (wintypes.DWORD, wintypes.DWORD)
kernel.CreateFileW.restype = wintypes.HANDLE
kernel.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                               wintypes.DWORD, wintypes.HANDLE)
kernel.GetConsoleMode.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
kernel.SetConsoleMode.argtypes = (wintypes.HANDLE, wintypes.DWORD)
kernel.GetConsoleScreenBufferInfo.argtypes = (wintypes.HANDLE, ctypes.POINTER(Buffer))
kernel.GetConsoleCursorInfo.argtypes = (wintypes.HANDLE, ctypes.POINTER(CursorInfo))
kernel.ReadConsoleOutputCharacterW.argtypes = (wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, Coord,
                                               ctypes.POINTER(wintypes.DWORD))
kernel.ReadConsoleOutputAttribute.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.WORD), wintypes.DWORD, Coord,
                                              ctypes.POINTER(wintypes.DWORD))
kernel.WriteConsoleInputW.argtypes = (wintypes.HANDLE, ctypes.POINTER(Record), wintypes.DWORD,
                                      ctypes.POINTER(wintypes.DWORD))
user.VkKeyScanW.restype = ctypes.c_short
user.VkKeyScanW.argtypes = (wintypes.WCHAR,)
user.MapVirtualKeyW.argtypes = (wintypes.UINT, wintypes.UINT)

# The virtual keys and characters of the named keys, and the control key states of the modifiers.
NAMED = {"up": (0x26, "\0"), "down": (0x28, "\0"), "home": (0x24, "\0"), "end": (0x23, "\0"), "enter": (0x0D, "\r"),
         "escape": (0x1B, "\x1b"), "space": (0x20, " ")}
# SHIFT_PRESSED, LEFT_ALT_PRESSED, LEFT_CTRL_PRESSED.
MODIFIERS = {"shift": 0x0010, "alt": 0x0002, "ctrl": 0x0008}
# ENHANCED_KEY: the arrows, Home and End of the keys between the letters and the numeric pad.
ENHANCED = 0x0100


def console(name):
    """The input (CONIN$) or the screen (CONOUT$) of the console this process is attached to."""
    # GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, OPEN_EXISTING.
    handle = kernel.CreateFileW(name, 0xC0000000, 3, None, 3, 0, None)
    if not handle or handle == wintypes.HANDLE(-1).value:
        sys.exit(1)
    return handle


def mode(handle):
    value = wintypes.DWORD()
    return value.value if kernel.GetConsoleMode(handle, ctypes.byref(value)) else None


def modes():
    return {"input": mode(console("CONIN$")), "output": mode(console("CONOUT$"))}


def host(arguments):
    exit_path, modes_path, command = arguments[0], arguments[1], arguments[2:]
    if command[:1] == ["--vt-input"]:
        command = command[1:]
        handle = console("CONIN$")
        kernel.SetConsoleMode(handle, mode(handle) | 0x0200)
    before = modes()
    child = subprocess.Popen(command)
    # The Ctrl+C of the test is for the program alone. This one ignores it once the program started, which inherits
    # the setting otherwise.
    kernel.SetConsoleCtrlHandler(None, True)
    status = child.wait()
    pathlib.Path(modes_path).write_text(json.dumps({"before": before, "after": modes()}), encoding="utf-8")
    pathlib.Path(exit_path).write_text(str(status), encoding="utf-8")
    while True:
        time.sleep(60)


def records_of(keys):
    """The key events of KEYS, each pressed and let go."""
    presses = []
    for key in keys:
        *named_modifiers, name = key.split("+") if len(key) > 1 else [key]
        state = sum(MODIFIERS[modifier] for modifier in named_modifiers)
        if name in NAMED:
            virtual, char = NAMED[name]
            if virtual in (0x26, 0x28, 0x24, 0x23):
                state |= ENHANCED
        elif named_modifiers == ["ctrl"] and len(name) == 1 and name.isalpha():
            # Ctrl and a letter types the control character of the letter: 0x04 for D.
            virtual, char = ord(name.upper()), chr(ord(name.upper()) & 0x1F)
        else:
            # The character carries the key, so no Shift or AltGr goes with it.
            found = user.VkKeyScanW(name)
            virtual, char = (found & 0xFF if found != -1 else 0), name
        presses += [(True, virtual, char, state), (False, virtual, char, state)]
    records = (Record * len(presses))()
    for at, (down, virtual, char, state) in enumerate(presses):
        scan = user.MapVirtualKeyW(virtual, 0) if virtual else 0
        # KEY_EVENT.
        records[at].EventType = 1
        records[at].Event.KeyEvent = Key(down, 1, virtual, scan, char, state)
    return records


def main():
    if sys.argv[1] == "host":
        host(sys.argv[2:])
        return 0
    pid, what, rest = int(sys.argv[1]), sys.argv[2], sys.argv[3:]
    if not kernel.AttachConsole(pid):
        return 1
    # What this one sends or what is pressed there isn't for this run.
    kernel.SetConsoleCtrlHandler(None, True)
    if what == "ctrl-c":
        # CTRL_C_EVENT, to every process of the console.
        return 0 if kernel.GenerateConsoleCtrlEvent(0, 0) else 1
    if what == "keys":
        records = records_of(rest)
        written = wintypes.DWORD()
        ok = kernel.WriteConsoleInputW(console("CONIN$"), records, len(records), ctypes.byref(written))
        return 0 if ok and written.value == len(records) else 1
    screen = console("CONOUT$")
    buffer = Buffer()
    if not kernel.GetConsoleScreenBufferInfo(screen, ctypes.byref(buffer)):
        return 1
    if what == "cursor":
        info = CursorInfo()
        kernel.GetConsoleCursorInfo(screen, ctypes.byref(info))
        print(1 if info.bVisible else 0)
        return 0
    width = buffer.dwSize.X
    count = wintypes.DWORD()
    if what == "attributes":
        cells = (wintypes.WORD * width)()
        kernel.ReadConsoleOutputAttribute(screen, cells, width, Coord(0, buffer.srWindow.Top + int(rest[0])),
                                          ctypes.byref(count))
        print(" ".join(f"{cell:04x}" for cell in cells[:count.value]))
        return 0
    lines = []
    text = ctypes.create_unicode_buffer(width)
    for y in range(buffer.srWindow.Top, buffer.srWindow.Bottom + 1):
        kernel.ReadConsoleOutputCharacterW(screen, text, width, Coord(0, y), ctypes.byref(count))
        lines.append(text[:count.value].rstrip())
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
