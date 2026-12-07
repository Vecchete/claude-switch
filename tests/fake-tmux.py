#!/usr/bin/env python3
"""Stands in for tmux. It answers display-message and capture-pane for the panes of $FAKE_TMUX/panes.json, and logs
every call in $FAKE_TMUX/log with when it came and the status the session of the pane had at that moment. An Enter,
or the C-q of the chord bound to /remote-control, sent to a pane that reconnects sets bridgeSessionId in the record of
its session, as /remote-control does in Claude Code. Before the time off_at of the pane, they open the dialog of Remote
Control instead, as /remote-control does until Claude Code turned Remote Control off, and in a pane that asks they open
the dialog asks holds: the session waits on it until Escape, or Enter on Continue, closes it, unless the pane is
stubborn. The C-r of the chord bound to /after-switch, sent to a pane that listens, sets statusUpdatedAt there, as the
turn /after-switch starts does.

panes.json: {"%1": {"pane_pid": PID, "x": 2, "y": 10, "mode": "0", "line": "the cursor line", "screen": "what the pane
shows, its cursor line when it's not there", "record": "PATH", "reconnects": true, "listens": true, "off_at": SECONDS,
"asks": "the screen of another dialog", "stubborn": false, "bridge": "the bridgeSessionId a reconnect sets"}, ...}
"""
import json
import os
import pathlib
import sys
import time

# The dialog /remote-control opens while Remote Control is still on after Claude Code dropped it, as Claude Code 2.1.332
# draws it, with the cursor on its last choice.
DIALOG = "\n".join([
    "  Remote Control",
    "",
    "  × Remote Control isn't connected.",
    "  signed-in claude.ai account or organization changed on this machine — run /remote-control to start a"
    " session for the current account, or /login to switch back, then /remote-control",
    "",
    "  To try again, choose Continue, wait about 10 seconds for Remote Control to turn off, then run /remote-control.",
    "",
    "    Disconnect this session   Can archive it now and stop a later --resume reconnecting it",
    "  ❯ Continue",
    "",
    "  ↑/↓ to navigate · Enter to select · Esc to close",
])
CHOICE = "  ❯ Continue"

state = pathlib.Path(os.environ["FAKE_TMUX"])
panes = json.loads((state / "panes.json").read_text()) if (state / "panes.json").exists() else {}
arguments = sys.argv[1:]
target = arguments[arguments.index("-t") + 1] if "-t" in arguments else None
pane = panes.get(target)
record = pathlib.Path(pane["record"]) if pane and pane.get("record") else None
status = json.loads(record.read_text()).get("status") if record is not None and record.exists() else None
with open(state / "log", "a") as log:
    log.write(json.dumps({"args": arguments, "status": status, "at": time.time()}) + "\n")
if pane is None:
    print(f"can't find pane: {target}", file=sys.stderr)
    sys.exit(1)
if arguments[0] == "display-message":
    values = {"pane_pid": pane["pane_pid"], "cursor_x": pane["x"], "cursor_y": pane["y"], "pane_in_mode": pane.get("mode", "0")}
    text = arguments[-1]
    for name, value in values.items():
        text = text.replace("#{" + name + "}", str(value))
    print(text)
elif arguments[0] == "capture-pane":
    # With -S and -E, the cursor line alone.
    print(pane["line"] if "-S" in arguments else pane.get("screen", pane["line"]))
elif arguments[0] == "send-keys" and record is not None:
    key = arguments[-1]
    session = json.loads(record.read_text())
    before = (json.dumps(session), json.dumps(pane))
    if "closed" in pane:
        # The dialog takes the keys.
        if key in ("Escape", "Enter") and not pane.get("stubborn"):
            for name, value in pane.pop("closed").items():
                if value is None:
                    pane.pop(name, None)
                else:
                    pane[name] = value
            session["status"] = "idle"
            session.pop("waitingFor", None)
    elif key in ("Enter", "C-q") and (pane.get("asks") or time.time() < pane.get("off_at", 0)):
        pane["closed"] = {name: pane.get(name) for name in ("line", "x", "screen")}
        pane.update(line=CHOICE, x=2, screen=pane.get("asks") or DIALOG)
        session["status"] = "waiting"
        session["waitingFor"] = "dialog open"
    elif key in ("Enter", "C-q") and pane.get("reconnects"):
        session["bridgeSessionId"] = pane.get("bridge", "session_new")
    elif key == "C-r" and pane.get("listens", True):
        session["statusUpdatedAt"] = int(time.time() * 1000)
    if (json.dumps(session), json.dumps(pane)) != before:
        record.write_text(json.dumps(session))
        (state / "panes.json").write_text(json.dumps(panes))
