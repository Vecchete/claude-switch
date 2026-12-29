#!/usr/bin/env python3
"""The list claude-switch opens in a terminal, on Windows: in a console of its own with no window, as Windows Terminal
and the console of Windows give it, driven by its keys pressed there as a keyboard would (console-keys.py), and read
back from what the console shows. What only Windows does: the keys come from the console as they are pressed, Shift,
Alt and Ctrl with the arrows included, also when a program left the console sending the sequences of a terminal; the
console draws the escape sequences, the block redraws in place, the cursor hides while it waits and shows again at the
end, Ctrl+C ends it, and the console gets back its modes. tests/test-prompt.sh holds the rest of the list on Linux,
against windows/claude-switch.py too. On scratch profiles, with a stand-in claude: no real account is touched.
Usage: test-prompt.py [SCRIPT], windows/claude-switch.py by default. Windows only."""
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
SCRIPT = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else HERE.parent / "claude-switch.py").resolve()
HELPER = HERE / "console-keys.py"
FAR = 4102444800000
failures = []
passes = 0


def check(name, condition):
    global passes
    if condition:
        passes += 1
    else:
        failures.append(name)
        print("FAIL", name)
        if os.environ.get("CLAUDE_SWITCH_FAIL_FAST"):
            sys.exit(1)


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data) if not isinstance(data, str) else data, encoding="utf-8")


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


if os.name != "nt":
    print("skipped: the console of Windows only, tests/test-prompt.sh holds the list elsewhere")
    sys.exit(0)

root = pathlib.Path(tempfile.mkdtemp(prefix="claude-switch-prompt."))
# The hosts of the consoles, which end with the test whatever happens.
hosts = []
try:
    bin_ = root / "bin"
    bin_.mkdir()
    (bin_ / "claude.cmd").write_text(f'@"{sys.executable}" "{HERE / "fake-claude.py"}" %*\n', encoding="utf-8")
    clean = {key: value for key, value in os.environ.items()
             if not key.upper().startswith(("CLAUDE", "ANTHROPIC")) and key.upper() != "TERM"}
    clean.update(PATH=f"{bin_}{os.pathsep}{os.environ['PATH']}", FAKE_STATE=str(root))

    def kept(store, email, organization):
        """A claude.ai account kept in STORE."""
        write(store / f"{email}_{organization[:8]}.json", {
            "name": "", "login": {"claudeAiOauth": {"accessToken": f"{email}-access", "refreshToken": f"{email}-refresh",
                                                    "expiresAt": FAR, "refreshTokenExpiresAt": FAR,
                                                    "subscriptionType": "pro"}},
            "oauthAccount": {"emailAddress": email, "accountUuid": f"acct-{email}", "organizationUuid": organization}})

    def fresh(name):
        """A scratch profile: a@example.com live, b@example.com kept, the gateway keys gw1 and gw2 kept, no usage.py, so
        the list keeps the order of the files. Its environment."""
        home = root / name
        store = home / ".claude-accounts"
        write(home / ".claude" / ".credentials.json", {"claudeAiOauth": {
            "accessToken": "A-access", "refreshToken": "A-refresh", "expiresAt": FAR, "refreshTokenExpiresAt": FAR,
            "subscriptionType": "max"}})
        write(home / ".claude.json", {"oauthAccount": {"emailAddress": "a@example.com", "accountUuid": "acct-a",
                                                       "organizationUuid": "org-of-a-0000"}, "hasCompletedOnboarding": True})
        write(home / ".claude" / "settings.json", {})
        kept(store, "b@example.com", "org-of-b-0000")
        for key in ("gw1", "gw2"):
            write(store / f"key_{key}.json", {"kind": "key", "name": key, "env": {
                "ANTHROPIC_AUTH_TOKEN": f"{key.upper()}-secret", "ANTHROPIC_BASE_URL": f"https://{key}.example"}})
        return dict(clean, HOME=str(home), USERPROFILE=str(home), APPDATA=str(home / "roaming"),
                    LOCALAPPDATA=str(home / "local"))

    class Console:
        """claude-switch with no argument in a console of its own with no window, as in a terminal."""

        def __init__(self, env, vt_input=False):
            self.env, self.home = env, pathlib.Path(env["HOME"])
            self.exit, self.modes = root / f"exit-{len(hosts)}", root / f"modes-{len(hosts)}"
            self.process = subprocess.Popen(
                [sys.executable, "-I", str(HELPER), "host", str(self.exit), str(self.modes),
                 *(["--vt-input"] if vt_input else []), sys.executable, "-I", str(SCRIPT)],
                env=env, cwd=self.home, creationflags=subprocess.CREATE_NO_WINDOW)
            hosts.append(self.process)

        def ask(self, *request):
            return subprocess.run([sys.executable, "-I", str(HELPER), str(self.process.pid), *request],
                                  capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
                                  creationflags=subprocess.DETACHED_PROCESS)

        def screen(self):
            return self.ask("screen").stdout.splitlines()

        def text(self):
            return "\n".join(self.screen())

        def wait_for(self, text, count=1, seconds=30):
            """The screen once TEXT shows there COUNT times, else as it is after SECONDS."""
            deadline = time.monotonic() + seconds
            while True:
                lines = self.screen()
                if "\n".join(lines).count(text) >= count or time.monotonic() > deadline:
                    return lines
                time.sleep(0.2)

        def press(self, *keys):
            return self.ask("keys", *keys).returncode == 0

        def cursor_shows(self):
            return self.ask("cursor").stdout.strip() == "1"

        def attributes(self, row):
            return [int(cell, 16) for cell in self.ask("attributes", str(row)).stdout.split()]

        def status(self, seconds=30):
            """The exit status of claude-switch once it ended, None while it runs after SECONDS."""
            deadline = time.monotonic() + seconds
            while not self.exit.exists():
                if time.monotonic() > deadline:
                    return None
                time.sleep(0.2)
            return int(self.exit.read_text(encoding="utf-8"))

        def modes_kept(self):
            found = read(self.modes) if self.modes.exists() else {}
            return bool(found) and found.get("before") == found.get("after")

    def order_of(env):
        path = pathlib.Path(env["HOME"]) / ".claude-accounts" / ".order"
        return path.read_text(encoding="utf-8").split() if path.exists() else []

    def marked(env, name):
        listed = subprocess.run([sys.executable, "-I", str(SCRIPT), "list"], env=env, cwd=env["HOME"],
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", timeout=120)
        return any(line.startswith(f"* {name} ") for line in listed.stdout.splitlines())

    def row_of(lines, mark, name):
        """The line of the window where the account NAME shows, MARK > when it's the one chosen, -1 when it doesn't."""
        return next((at for at, line in enumerate(lines) if line.startswith(f" {mark} ") and f") {name} " in line), -1)

    def last_block(lines):
        """The lines of the window from the last title of the list on: the block it drew last."""
        titles = [at for at, line in enumerate(lines) if line == "Claude Code accounts"]
        return lines[titles[-1]:] if titles else []

    A, B = "a@example.com_org-of-a.json", "b@example.com_org-of-b.json"
    KEYS = "q: quit"

    # What it shows, how it draws, and how it moves the accounts.
    env = fresh("draws")
    session = Console(env)
    lines = session.wait_for(KEYS)
    text = "\n".join(lines)
    check("the list: the accounts in the order of the files, the checkboxes and the keys",
          [line.split(") ", 1)[1].split()[0] for line in lines if re.match(r" [ >] \d\) ", line)]
          == ["a@example.com", "b@example.com", "gw1", "gw2"]
          and "   [ ] Switch automatically to the first account with room" in lines
          and "       [ ] Switch at the 5-hour limit too" in lines
          and "   Enter: switch to it    Up/Down: choose    Shift+Up/Down or +/-: move it" in lines)
    check("the escape sequences are drawn, not shown", "\x1b" not in text and "[?25" not in text and "[7m" not in text)
    check("it opens on the active account, marked", row_of(lines, ">", "a@example.com") >= 0
          and lines[row_of(lines, ">", "a@example.com")].endswith(" active"))
    check("the cursor hidden while it waits", not session.cursor_shows())
    # COMMON_LVB_REVERSE_VIDEO, which the console keeps for what was drawn after \x1b[7m.
    chosen, other = session.attributes(row_of(lines, ">", "a@example.com")), session.attributes(row_of(lines, " ", "gw1"))
    check("the chosen row in reverse video, the others not",
          len(chosen) > 1 and len(other) > 1 and chosen[1] & 0x4000 and not other[1] & 0x4000)
    session.press("down")
    session.press("down")
    session.press("up")
    lines = session.wait_for(" > 2) b@example.com")
    check("Down and Up choose, drawn over the block before",
          row_of(lines, ">", "b@example.com") >= 0 and "\n".join(lines).count("Claude Code accounts") == 1
          and "\n".join(lines).count(KEYS) == 1)
    session.press("shift+down")
    session.wait_for(" > 3) b@example.com")
    check("Shift+Down: the account chosen down one, kept at once as your order",
          order_of(env) == [A, "key_gw1.json", B, "key_gw2.json"])
    session.press("alt+up")
    session.wait_for(" > 2) b@example.com")
    check("Alt+Up: up one", order_of(env) == [A, B, "key_gw1.json", "key_gw2.json"])
    session.press("ctrl+up")
    lines = session.wait_for(" > 1) b@example.com")
    check("Ctrl+Up: up one, to the top", order_of(env) == [B, A, "key_gw1.json", "key_gw2.json"])
    session.press("-")
    session.press("ctrl+down")
    session.wait_for(" > 3) b@example.com")
    check("- and Ctrl+Down: down one each", order_of(env) == [A, "key_gw1.json", B, "key_gw2.json"])
    session.press("shift+up", "+")
    session.wait_for(" > 1) b@example.com")
    check("Shift+Up and +: up one each", order_of(env) == [B, A, "key_gw1.json", "key_gw2.json"])
    session.press("q")
    check("q ends it", session.status() == 0)
    check("the cursor shows again at the end", session.cursor_shows())
    check("the console has its modes back", session.modes_kept())
    check("no move without automatic switching says more", "Automatic switching takes" not in session.text())

    # The checkboxes, End and Home, Space and Enter on them.
    session = Console(env)
    lines = session.wait_for(KEYS)
    check("without usage.py, the next listing in your order",
          [line.split(") ", 1)[1].split()[0] for line in lines if re.match(r" [ >] \d\) ", line)]
          == ["b@example.com", "a@example.com", "gw1", "gw2"])
    check("it opens on the active account, wherever it is in the order", row_of(lines, ">", "a@example.com") >= 0)
    session.press("end")
    lines = session.wait_for("     > [ ] Switch at the 5-hour limit too")
    check("End: the last checkbox, with its keys", "   Enter or Space: turn it on or off    Up/Down: choose" in lines)
    session.press("space")
    session.wait_for("     > [x] Switch at the 5-hour limit too")
    flag = pathlib.Path(env["HOME"]) / ".claude-accounts" / ".auto-5-hour"
    check("Space on the second checkbox: the 5-hour limit counts", flag.exists())
    session.press("enter")
    session.wait_for("The 5-hour limit counts now", count=1)
    session.wait_for("Only the weekly limit counts now.")
    check("Enter on it again: only the week counts", not flag.exists())
    session.press("home")
    lines = session.wait_for(KEYS)
    check("Home: the first account", any(line.startswith(" > 1) ") for line in lines))
    session.press("escape")
    check("Esc ends it", session.status() == 0 and session.cursor_shows())

    # While an account held by hand holds, as an earlier claude-switch held a switch by hand with automatic switching on
    # and the 5-hour limit not counted, a row below the checkboxes lets go of it: Enter there, not Space, and the first
    # account with room takes over. While the 5-hour limit counts nothing holds, so there is no such row.
    env = fresh("release")
    store = pathlib.Path(env["HOME"]) / ".claude-accounts"
    write(store / ".auto", "")
    write(store / ".hold", f"{A}\n")
    session = Console(env)
    lines = session.wait_for(KEYS)
    check("a hold: the account marked chosen by hand, and a row that lets go of it",
          lines[row_of(lines, ">", "a@example.com")].endswith(" active, chosen by hand")
          and "       Let go of a@example.com, chosen by hand" in lines)
    session.press("end")
    lines = session.wait_for("     > Let go of a@example.com, chosen by hand")
    check("End: the row that lets go, with its keys",
          "     > Let go of a@example.com, chosen by hand" in lines
          and any("Enter: switch automatically again" in line for line in lines))
    session.press("space")
    check("Space on it lets go of nothing", session.status(seconds=2) is None and (store / ".hold").exists())
    session.press("enter")
    session.wait_for("a@example.com no longer holds the machine")
    lines = last_block(session.wait_for(KEYS, count=2))
    check("Enter on it: let go, the row gone, the account no longer marked chosen by hand",
          not (store / ".hold").exists() and bool(lines) and not any("Let go of" in line for line in lines)
          and any(") a@example.com " in line and line.endswith(" active") for line in lines))
    session.press("q")
    session.status()
    write(store / ".hold", f"{A}\n")
    write(store / ".auto-5-hour", "")
    session = Console(env)
    lines = session.wait_for(KEYS)
    check("the 5-hour limit counted: nothing holds, and no row to let go of it",
          not any("Let go of" in line for line in lines)
          and lines[row_of(lines, ">", "a@example.com")].endswith(" active"))
    session.press("q")
    session.status()

    # r renames the account chosen, d deletes it, no by default, and a number and Enter switch.
    env = fresh("acts")
    session = Console(env)
    session.wait_for(KEYS)
    session.press("2", "r")
    session.wait_for("New name for b@example.com (Enter to keep it): ")
    session.press(*"second", "enter")
    lines = session.wait_for("Renamed b@example.com to second.")
    check("r: the account chosen renamed, typed in the console, and back to the list",
          read(pathlib.Path(env["HOME"]) / ".claude-accounts" / B)["name"] == "second")
    lines = session.wait_for(" > 2) second", count=1)
    check("r: the account renamed stays chosen", row_of(last_block(lines), ">", "second") >= 0)
    session.press("3", "d")
    session.wait_for("Delete gw1? [y/N] ")
    session.press("enter")
    session.wait_for(KEYS, count=1)
    check("d, Enter: kept", (pathlib.Path(env["HOME"]) / ".claude-accounts" / "key_gw1.json").exists())
    # To a key: a switch to another claude.ai account would look for the Remote Control servers of this PC, the real
    # ones too, and ask about them in a terminal.
    session.press("3", "space")
    session.wait_for(" > 3) gw1")
    check("Space on an account switches nothing: it's too easy to hit",
          session.status(seconds=2) is None and not marked(env, "gw1"))
    session.press("enter")
    session.wait_for("Switched to gw1, a gateway key")
    check("a number and Enter: switched to that row, the list ends", session.status() == 0 and marked(env, "gw1"))
    check("the cursor shows again after a switch", session.cursor_shows())

    # An account whose sign-in is over: the list says so, offers l to sign in again, and Enter asks first. The sign-in
    # runs through signin.py, which shows the code as it's pasted and types it where Claude Code hides it.
    acts = env
    env = fresh("signin")
    store = pathlib.Path(env["HOME"]) / ".claude-accounts"
    over = read(store / B)
    over["login"]["claudeAiOauth"]["refreshTokenExpiresAt"] = int(time.time() * 1000) - 3600000
    write(store / B, over)
    share = pathlib.Path(env["HOME"]) / ".local" / "share" / "claude-switch"
    share.mkdir(parents=True)
    shutil.copy(HERE.parent / "signin.py", share / "signin.py")
    env.update(FAKE_MODE="code", FAKE_CODE="pasted-code-123", FAKE_TOKEN="B2", FAKE_EMAIL="b@example.com",
               FAKE_ACCOUNT="acct-b@example.com", FAKE_ORG="org-of-b-0000")
    session = Console(env)
    lines = session.wait_for(KEYS)
    check("a sign-in over: signed out in the list", "signed out" in lines[row_of(lines, " ", "b@example.com")])
    session.press("3")
    lines = session.wait_for(" > 3) gw1")
    check("on a key, l gives it a new key", any("l: new key" in line for line in lines))
    session.press("2")
    lines = session.wait_for("   Enter: sign in again")
    check("on an account signed out, Enter signs in again and l says so",
          any("l: sign in again" in line for line in lines))
    session.press("enter")
    session.wait_for("b@example.com is signed out. Sign in again now? [Y/n] ")
    session.press("n", "enter")
    lines = last_block(session.wait_for(KEYS, count=2))
    check("Enter, then no: back to the list, nothing switched", bool(lines) and not marked(env, "b@example.com"))
    session.press("2", "l")
    session.wait_for("Paste the code the page shows")
    lines = session.screen()
    check("l: the link Claude Code showed, printed", any("https://claude.ai/oauth/authorize?code=true" in line
                                                         for line in lines))
    session.press(*"pasted-code-123")
    lines = session.wait_for("pasted-code-123")
    check("the code shows as it's typed", any("Paste the code the page shows" in line and "pasted-code-123" in line
                                               for line in lines))
    session.press("enter")
    session.wait_for("its login is renewed")
    check("the code went to Claude Code, and the login is renewed",
          (root / "code").read_text(encoding="utf-8") == "pasted-code-123"
          and read(store / B)["login"]["claudeAiOauth"]["refreshTokenExpiresAt"] > time.time() * 1000)
    lines = last_block(session.wait_for(KEYS, count=3))
    check("back to the list, signed out no more", bool(lines) and not any("signed out" in line for line in lines))
    session.press("q")
    session.status()
    env = acts

    # Ctrl+D and Ctrl+C end it, the cursor shown again.
    session = Console(env)
    session.wait_for(KEYS)
    session.press("ctrl+d")
    check("Ctrl+D ends it", session.status() == 0)
    session = Console(env)
    session.wait_for(KEYS)
    session.ask("ctrl-c")
    check("Ctrl+C ends it as a stop, and the cursor shows again",
          session.status() == 143 and session.cursor_shows() and session.modes_kept())

    # A program before left the console sending the sequences of a terminal, each key a character at a time: the list
    # puts each sequence back together as the key it stands for, and leaves the console in that mode.
    session = Console(env, vt_input=True)
    session.wait_for(KEYS)
    session.press("shift+down")
    session.wait_for(" > 2) ")
    check("a console left sending sequences: Shift+Down still moves", order_of(env)[:2] == [A, B])
    session.press("escape")
    found = read(session.modes) if session.status() == 0 and session.modes.exists() else {}
    check("a console left sending sequences: Esc alone still ends it, the console left in that mode",
          found.get("before") == found.get("after") and (found.get("after") or {}).get("input", 0) & 0x0200)

    # TERM=dumb: no escape sequence, a new block below the last one.
    session = Console(dict(env, TERM="dumb"))
    session.wait_for(KEYS)
    session.press("down")
    lines = session.wait_for(KEYS, count=2)
    check("TERM=dumb: a block for each key, the cursor never hidden",
          "\n".join(lines).count(KEYS) == 2 and session.cursor_shows())
    session.press("q")
    check("TERM=dumb: q ends it", session.status() == 0)
finally:
    # Each host with claude-switch under it, which waits for a key otherwise when a check went wrong.
    for process in hosts:
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, timeout=60)
        process.wait()
    shutil.rmtree(root, ignore_errors=True)

print(f"{passes} passed, {len(failures)} failed")
sys.exit(1 if failures else 0)
