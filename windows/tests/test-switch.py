#!/usr/bin/env python3
"""Smoke tests of the Windows port of claude-switch: switch, login, rename, the reminder, the refresh and the
helpers, with a fake claude, a fake notifier and fake helpers, on a scratch profile. They run on Windows, where they
are the first thing to try, and on Linux. Usage: test-switch.py [SCRIPT], windows/claude-switch.py by default."""
import datetime
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

WINDOWS = os.name == "nt"
HERE = pathlib.Path(__file__).resolve().parent
SCRIPT = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else HERE.parent / "claude-switch.py").resolve()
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
    return json.loads(path.read_text(encoding="utf-8"))


def executable(path, text):
    """A script the port runs: a .cmd on Windows, a file with a #! line elsewhere. Text mode gives the line ends of
    the system."""
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


root = pathlib.Path(tempfile.mkdtemp(prefix="claude-switch-windows."))
try:
    home, bin_, state = root / "home", root / "bin", root / "state"
    share = home / ".local" / "share" / "claude-switch"
    store = home / ".claude-accounts"
    for folder in (home / ".claude", bin_, state, share):
        folder.mkdir(parents=True)
    fake = HERE / "fake-claude.py"
    if WINDOWS:
        executable(bin_ / "claude.cmd", f'@"{sys.executable}" "{fake}" %*\n')
        executable(share / "notify.ps1", 'param($Title, $Body)\n'
                                         'Add-Content -LiteralPath "$env:FAKE_STATE\\notify" -Value "$Title $Body"\n'
                                         'exit [int]$env:FAKE_NOTIFY_RC\n')
    else:
        executable(bin_ / "claude", f'#!/bin/sh\nexec "{sys.executable}" "{fake}" "$@"\n')
        executable(bin_ / "notify-send", '#!/bin/sh\nprintf "%s\\n" "$*" >> "$FAKE_STATE/notify"\nexit "${FAKE_NOTIFY_RC:-0}"\n')
    # The helpers log what claude-switch asks of them. FAKE_DESKTOP_STATUS is what desktop.py answers.
    helper = ("import os, pathlib, sys\n"
              "with open(pathlib.Path(os.environ['FAKE_STATE']) / '{log}', 'a') as log:\n"
              "    log.write(' '.join(sys.argv[1:]) + '\\n')\n")
    executable(share / "chrome-host.py", f"#!{sys.executable}\n" + helper.format(log="web"))
    executable(share / "desktop.py", f"#!{sys.executable}\n" + helper.format(log="desktop")
               + "sys.exit(int(os.environ.get('FAKE_DESKTOP_STATUS', '0')))\n")

    credentials, config = home / ".claude" / ".credentials.json", home / ".claude.json"
    write(credentials, {"claudeAiOauth": {"accessToken": "A-access", "refreshToken": "A-refresh", "expiresAt": FAR,
                                          "refreshTokenExpiresAt": FAR, "subscriptionType": "max"},
                        "mcpOAuth": {"gitlab|1": {"accessToken": "mcp-token"}}})
    write(config, {"oauthAccount": {"emailAddress": "a@example.com", "accountUuid": "acct-a",
                                    "organizationUuid": "org-a-0000"},
                   "theme": "light", "projects": {"/p": {"t": 1}}, "modelAccessCache": ["old"]})

    base = {key: value for key, value in os.environ.items() if not key.upper().startswith(("CLAUDE", "ANTHROPIC"))}
    base.update(HOME=str(home), USERPROFILE=str(home), APPDATA=str(root / "roaming"), LOCALAPPDATA=str(root / "local"),
                PATH=f"{bin_}{os.pathsep}{os.environ['PATH']}", FAKE_STATE=str(state))

    def run(*arguments, **extra):
        return subprocess.run([sys.executable, "-I", str(SCRIPT), *arguments], env=dict(base, **extra),
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", timeout=180)

    def log(name):
        path = state / name
        return path.read_text(encoding="utf-8").splitlines() if path.exists() else []

    def account(email):
        return next(path for path in store.glob("*.json")
                    if (read(path).get("oauthAccount") or {}).get("emailAddress") == email)

    def leftovers():
        return [path.name for path in store.iterdir() if path.name.startswith((".signin.", ".refresh."))]

    def noon_in(days):
        noon = datetime.datetime.combine(datetime.date.today() + datetime.timedelta(days=days), datetime.time(12))
        return int(noon.timestamp() * 1000)

    result = run("list")
    check("list marks the live account", "* a@example.com" in result.stdout)
    check("the store holds no MCP login", "mcp-token" not in account("a@example.com").read_text(encoding="utf-8"))
    check("help lists itself", "  claude-switch help " in run("help").stdout)

    result = run("login", FAKE_EMAIL="b@example.com", FAKE_TOKEN="B", FAKE_ACCOUNT="acct-b", FAKE_ORG="org-b-0000")
    check("login adds the account", result.returncode == 0 and len(list(store.glob("*.json"))) == 2)
    check("login doesn't switch", read(credentials)["claudeAiOauth"]["accessToken"] == "A-access")
    check("login: claude.ai in Chrome back on the live account", log("web")[-1:] == ["--back acct-a"])
    check("login leaves no folder", leftovers() == [])

    run("rename", "b@example.com", "second")
    check("rename", "second" in run("list").stdout)

    result = run("second")
    live, conf = read(credentials), read(config)
    check("switch says it", "Switched to second." in result.stdout)
    check("switch: the login is the new one", live["claudeAiOauth"]["accessToken"] == "B-access")
    check("switch: the account is the new one", conf["oauthAccount"]["emailAddress"] == "b@example.com")
    check("switch: MCP logins stay", live["mcpOAuth"]["gitlab|1"]["accessToken"] == "mcp-token")
    check("switch: the settings stay", conf["theme"] == "light" and conf["projects"] == {"/p": {"t": 1}})
    check("switch: the account caches go", "modelAccessCache" not in conf)
    check("switch: nothing left aside", not list((home / ".claude").glob("*.switch")) and not list(home.glob("*.switch")))
    check("switch: no lock left", not (home / ".claude.lock").exists() and not (home / ".claude.json.lock").exists()
          and not (home / ".claude" / ".oauth_refresh.lock").exists())
    check("switch: Chrome follows", log("web")[-1:] == ["--switch acct-b"])
    check("switch: Desktop follows", log("desktop")[-1:] == ["switch acct-b"])

    live["claudeAiOauth"]["refreshToken"] = "B-rotated"
    write(credentials, live)
    run("a@example.com")
    run("second")
    check("a rotated token survives the way out and back", read(credentials)["claudeAiOauth"]["refreshToken"] == "B-rotated")

    # Max 20x is called Ultra since 30/10/2026, and Claude Code still says max for it. The profile, which Claude Code
    # fetches again at each start, comes before the login, which a refresh leaves as it was.
    def plan(email):
        """The PLAN column of EMAIL's row, the word after the email (an account with no name shows it twice)."""
        words = next(line.split() for line in run("list").stdout.splitlines() if email in line.split())
        return words[len(words) - words[::-1].index(email)]

    live, conf = read(credentials), read(config)
    live["claudeAiOauth"]["rateLimitTier"] = "default_claude_max_5x"
    conf["oauthAccount"].update(organizationType="claude_max", organizationRateLimitTier="default_claude_max_20x")
    write(credentials, live)
    write(config, conf)
    stored = read(account("b@example.com"))
    stored["login"]["claudeAiOauth"]["rateLimitTier"] = "default_claude_max_5x"
    stored["oauthAccount"].update(organizationType="claude_max", organizationRateLimitTier="default_claude_max_20x")
    write(account("b@example.com"), stored)
    stored = read(account("a@example.com"))
    stored["login"]["claudeAiOauth"]["rateLimitTier"] = "default_claude_max_20x"
    stored["oauthAccount"].update(organizationType="claude_max", organizationRateLimitTier="default_claude_max_5x")
    write(account("a@example.com"), stored)
    check("plan: the 20x tier of the profile is Ultra, before the 5x of the login", plan("b@example.com") == "ultra")
    check("plan: the 5x tier of the profile is Max, before the 20x of the login", plan("a@example.com") == "max")
    del stored["oauthAccount"]["organizationRateLimitTier"]
    write(account("a@example.com"), stored)
    check("plan: with no tier in the profile, the one of the login", plan("a@example.com") == "ultra")
    stored["oauthAccount"]["organizationType"] = "claude_pro"
    write(account("a@example.com"), stored)
    check("plan: the profile names the plan before the login", plan("a@example.com") == "pro")

    result = run("nobody")
    check("an unknown name is refused", result.returncode == 1 and "No account called nobody" in result.stderr)

    # Ctrl+C right after the first of the two renames of a switch: it ends on one account, never half on each.
    stopper = root / "stop-between.py"
    stopper.write_text(
        "import importlib.util, os, signal, sys\n"
        "spec = importlib.util.spec_from_file_location('claude_switch', sys.argv[1])\n"
        "module = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(module)\n"
        "real = os.replace\n"
        "def replace(source, target):\n"
        "    real(source, target)\n"
        "    if str(target).endswith('.credentials.json'):\n"
        "        signal.raise_signal(signal.SIGINT)\n"
        "os.replace = replace\n"
        "for number in module.STOPS:\n"
        "    signal.signal(number, module.stop)\n"
        "try:\n"
        "    sys.exit(module.main(sys.argv[2:]))\n"
        "finally:\n"
        "    module.cleanup()\n", encoding="utf-8")
    stopped = subprocess.run([sys.executable, "-I", str(stopper), str(SCRIPT), "a@example.com"], env=base,
                             stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=180)
    token, email = read(credentials)["claudeAiOauth"]["accessToken"], read(config)["oauthAccount"]["emailAddress"]
    check("a stop between the renames: one account on both files",
          stopped.returncode == 143 and (token, email) in (("A-access", "a@example.com"), ("B-access", "b@example.com")))
    run("second")

    # A switch cut between its two renames: the login of a under the account of b.
    live = read(credentials)
    live["claudeAiOauth"] = read(account("a@example.com"))["login"]["claudeAiOauth"]
    write(credentials, live)
    result = run("list")
    check("a cut switch is completed", "cut short" in result.stderr and read(config)["oauthAccount"]["emailAddress"] == "a@example.com")

    second = account("b@example.com")
    data = read(second)
    data["login"]["claudeAiOauth"]["refreshTokenExpiresAt"] = noon_in(2)
    write(second, data)
    day = (datetime.date.today() + datetime.timedelta(days=2)).strftime("%d/%m/%Y")
    result = run("list")
    check("the reminder says when, with the command", f"claude-switch: The sign-in of second ends on {day}, in 2 days. "
          "Sign in again before then: claude-switch login second" in result.stderr.splitlines())

    # b is not live: its due login is refreshed by the fake, in a folder of its own and with a clean environment.
    data["login"]["claudeAiOauth"].update(expiresAt=int(time.time() * 1000) + 3600000, refreshTokenExpiresAt=FAR)
    write(second, data)
    result = run("refresh", ANTHROPIC_API_KEY="leak", CLAUDECODE="1")
    call = json.loads(log("calls")[-1])
    check("refresh: exit 0", result.returncode == 0)
    check("refresh: rotated", read(second)["login"]["claudeAiOauth"]["accessToken"] == "acc-1")
    check("refresh: auth status, no model", call["args"] == ["auth", "status"])
    check("refresh: in a folder of the store", pathlib.Path(call["config"]).parent == store
          and pathlib.Path(call["config"]).name.startswith(".refresh."))
    check("refresh: nothing of the calling session", call["apiKey"] == "" and not call["session"] and call["noUpdate"] == "1")
    check("refresh: no folder left", leftovers() == [])

    data = read(second)
    data["login"]["claudeAiOauth"]["expiresAt"] = int(time.time() * 1000) + 3600000
    write(second, data)
    result = run("refresh", FAKE_MODE="dead")
    check("refused: exit 1", result.returncode == 1)
    check("refused: marked", "dead" in read(second))
    check("refused: announced with the command", any("Sign in again: claude-switch login second" in line for line in log("notify")))
    run("refresh", FAKE_MODE="dead")
    check("refused: announced once a day", len(log("notify")) == 1)
    result = run("second")
    check("refused: the switch is refused", result.returncode == 1 and "was signed out" in result.stderr)

    result = run("a@example.com", FAKE_DESKTOP_STATUS="3")
    check("open Desktop, no terminal: left alone, said how to bring it along",
          "Close it and run claude-switch a@example.com to bring it along." in result.stdout)

    # A sign-in with --switch puts the machine on the new account, and claude auth login never sees --switch.
    result = run("login", "--switch", FAKE_EMAIL="c@example.com", FAKE_TOKEN="C", FAKE_ACCOUNT="acct-c",
                 FAKE_ORG="org-c-0000")
    check("login --switch: added and switched to", result.returncode == 0 and "Added c@example.com." in result.stdout
          and "Switched to c@example.com." in result.stdout and read(credentials)["claudeAiOauth"]["accessToken"] == "C-access")
    check("login --switch: not passed to claude auth login", json.loads(log("calls")[-1])["args"] == ["auth", "login"])
    check("login --switch: Chrome goes to it, not back", log("web")[-2:] == ["--switch acct-a", "--switch acct-c"])
    check("login --switch: Desktop goes to it", log("desktop")[-1:] == ["switch acct-c"])

    if WINDOWS:
        # A Claude Code that keeps its login in the Credential Manager is never switched: the files aren't its login.
        conf = read(config)
        write(config, dict(conf, cachedGrowthBookFeatures={"tengu_windows_credman": True}))
        before = credentials.read_bytes(), config.read_bytes()
        result = run("second")
        check("Credential Manager: the switch is refused", result.returncode == 1 and "Credential Manager" in result.stderr)
        result = run("list")
        check("Credential Manager: list still lists, and says why", result.returncode == 0
              and "a@example.com" in result.stdout and "Credential Manager" in result.stderr)
        check("Credential Manager: nothing changed", (credentials.read_bytes(), config.read_bytes()) == before)
        write(config, conf)

        # A Remote Control server outside Desktop is found, and without a terminal it is left alone.
        probe = root / "remote-control.py"
        probe.write_text(
            "import importlib.util, json, subprocess, sys\n"
            "spec = importlib.util.spec_from_file_location('claude_switch', sys.argv[1])\n"
            "module = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(module)\n"
            "processes, calls = json.loads(sys.argv[2]), []\n"
            "def run(command, **options):\n"
            "    calls.append(command[0])\n"
            "    return subprocess.CompletedProcess(command, 0, json.dumps(processes).encode(), b'')\n"
            "module.subprocess.run = run\n"
            "print(json.dumps(module.remote_control_servers()))\n"
            "module.remote_control_switch('second')\n"
            "print(json.dumps(calls))\n", encoding="utf-8")
        servers = [{"ProcessId": 11, "ExecutablePath": r"C:\u\AppData\Local\Microsoft\WinGet\Links\claude.exe",
                    "CommandLine": '"C:\\u\\claude.exe" remote-control --permission-mode bypassPermissions'},
                   {"ProcessId": 12, "ExecutablePath": r"C:\u\AppData\Local\Claude-Data\claude_x\claude-code\2\claude.exe",
                    "CommandLine": "claude.exe remote-control"},
                   {"ProcessId": 13, "ExecutablePath": r"C:\u\.local\bin\claude.exe", "CommandLine": "claude.exe --resume"}]
        result = subprocess.run([sys.executable, "-I", str(probe), str(SCRIPT), json.dumps(servers)], env=base,
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
        lines = result.stdout.splitlines()
        check("Remote Control: only the server outside Desktop", lines[:1] == ["[11]"])
        check("Remote Control, no terminal: left alone", "stays on the account it started on" in result.stdout
              and lines[-1:] == ['["powershell.exe", "powershell.exe"]'])

    # delete: a claude.ai account goes with its readings, a hold on it, and its saved sessions of Chrome and Desktop.
    uuid_d = "dddddddd-0000-4000-8000-0000000000d1"
    run("login", FAKE_EMAIL="d@example.com", FAKE_TOKEN="D", FAKE_ACCOUNT=uuid_d, FAKE_ORG="org-d-0000")
    file_d = account("d@example.com")
    saved = [store / ".web" / f"{uuid_d}.json", store / ".desktop" / f"{uuid_d}.json",
             store / ".desktop" / f"{uuid_d}.web" / "Local Storage" / "leveldb" / "000003.log"]
    for path in saved + [store / ".usage" / f"{file_d.stem}.json", store / ".usage" / f"{file_d.stem}.refused.json"]:
        write(path, {"kept": True})
    write(store / ".hold", f"{file_d.name}\n")
    result = run("delete", "d@example.com")
    check("delete: the account goes", result.returncode == 0 and not file_d.exists()
          and "Deleted d@example.com." in result.stdout)
    check("delete: its saved sessions of Chrome and Desktop go", not any(path.exists() for path in saved)
          and not (store / ".desktop" / f"{uuid_d}.web").exists())
    check("delete: what automatic switching read of it goes, and the hold on it",
          not (store / ".usage" / f"{file_d.stem}.json").exists()
          and not (store / ".usage" / f"{file_d.stem}.refused.json").exists() and not (store / ".hold").exists())
    # One login kept twice, in two organizations: its saved sessions stay while the other one is kept.
    uuid_e = "eeeeeeee-0000-4000-8000-0000000000e1"
    for org in ("e1", "e2"):
        write(store / f"e@example.com_org-{org}-00.json",
              {"name": f"e-{org}", "login": {"claudeAiOauth": {"accessToken": "E-access", "refreshToken": "E-refresh",
                                                              "expiresAt": FAR, "refreshTokenExpiresAt": FAR}},
               "oauthAccount": {"emailAddress": "e@example.com", "accountUuid": uuid_e,
                                "organizationUuid": f"org-{org}-0000"}})
    write(store / ".web" / f"{uuid_e}.json", {"kept": True})
    run("delete", "e-e1")
    check("delete one of a login kept twice: its saved sessions stay",
          not (store / "e@example.com_org-e1-00.json").exists() and (store / ".web" / f"{uuid_e}.json").exists())
    run("delete", "e-e2")
    check("delete the last of them: its saved sessions go", not (store / ".web" / f"{uuid_e}.json").exists())
    # An account file that can't be read may be the same login: the saved sessions stay.
    uuid_f = "ffffffff-0000-4000-8000-0000000000f1"
    for name, uuid in (("f", uuid_f), ("g", "../../x")):
        write(store / f"{name}@example.com_org-{name}-00.json",
              {"name": name, "login": {"claudeAiOauth": {"accessToken": "F-access", "refreshToken": "F-refresh",
                                                         "expiresAt": FAR, "refreshTokenExpiresAt": FAR}},
               "oauthAccount": {"emailAddress": f"{name}@example.com", "accountUuid": uuid,
                                "organizationUuid": f"org-{name}-0000"}})
    write(store / ".web" / f"{uuid_f}.json", {"kept": True})
    broken = store / "broken@example.com_org-x-00.json"
    broken.write_text("{", encoding="utf-8")
    run("delete", "f")
    check("delete beside an account file that can't be read: the saved sessions stay",
          not (store / "f@example.com_org-f-00.json").exists() and (store / ".web" / f"{uuid_f}.json").exists())
    broken.unlink()
    # An accountUuid that isn't one names no path to remove.
    write(home / "x.json", {"kept": True})
    run("delete", "g")
    check("delete an account whose accountUuid isn't one: nothing outside the store goes",
          not (store / "g@example.com_org-g-00.json").exists() and (home / "x.json").exists())
    result = run("delete", "c@example.com")
    check("delete the login in place: refused", result.returncode == 1 and (store / "c@example.com_org-c-00.json").exists()
          and "c@example.com is the account Claude Code is on: switch to another one before you delete it."
          in result.stderr)

    # Each account keeps an id: a claude.ai account's comes from its account and organization, as bin/claude-switch
    # makes it, so it's the same when the account comes back, and stays across a rename. A store of an earlier version
    # gets them at its first run.
    check("ids: a claude.ai account's comes from its account and organization",
          read(account("a@example.com")).get("id") == hashlib.sha256(b"acct-a/org-a-0000\n").hexdigest()[:12])
    check("ids: a rename keeps it", read(account("b@example.com"))["name"] == "second"
          and read(account("b@example.com")).get("id") == hashlib.sha256(b"acct-b/org-b-0000\n").hexdigest()[:12])
    older = store / "z@example.com_org-z-00.json"
    write(older, {"name": "backup", "login": {"claudeAiOauth": {"accessToken": "Z-access", "refreshToken": "Z-refresh",
                                                                 "expiresAt": FAR, "refreshTokenExpiresAt": FAR}},
                  "oauthAccount": {"emailAddress": "z@example.com", "accountUuid": "acct-z", "organizationUuid": "org-z-0000"}})
    result = run("list")
    check("ids: an account of an earlier store gets its id at the first run",
          read(older).get("id") == hashlib.sha256(b"acct-z/org-z-0000\n").hexdigest()[:12])
    check("an account named like a command that came since: renamed, and said", read(older)["name"] == "backup 2"
          and "backup is a command of claude-switch now, so that account is called backup 2." in result.stderr)
    older.unlink()

    # Claude Code signed in with a long-lived token in .credentials.json: no refresh token, no account of claude.ai in
    # .claude.json. claude-switch keeps it as a long-lived token, the account in use, and a switch never loses it.
    token = "sk-ant-oat01-signed-in-0123456789"
    write(credentials, {"claudeAiOauth": {"accessToken": token, "refreshToken": None, "expiresAt": FAR,
                                          "scopes": ["user:inference"], "subscriptionType": None}})
    write(config, {"hasCompletedOnboarding": True})
    result = run("list")
    kept = store / "key_long-lived_token.json"
    check("signed in with a long-lived token: kept as one, the account in use", kept.is_file()
          and read(kept)["env"] == {"CLAUDE_CODE_OAUTH_TOKEN": token} and "* long-lived token " in result.stdout)
    check("signed in with a long-lived token: said once, with how to rename it",
          "claude-switch: ~/.claude/.credentials.json held a long-lived token no account kept: it is kept as long-lived "
          "token. Rename it with: claude-switch rename 'long-lived token' NEW_NAME" in result.stderr.splitlines()
          and "held a long-lived token" not in run("list").stderr)
    check("signed in with a long-lived token: no token printed", token not in result.stdout + result.stderr)
    before = credentials.read_bytes()
    result = run("refresh")
    check("a refresh leaves it: the login as it was, nothing said of it", credentials.read_bytes() == before
          and not any(line.startswith("long-lived token") for line in result.stdout.splitlines()))
    stored = read(account("a@example.com"))["login"]["claudeAiOauth"]["accessToken"]
    web, desktop = log("web"), log("desktop")
    result = run("a@example.com")
    check("a switch to a claude.ai account: done, the token still kept, once", result.returncode == 0
          and read(credentials)["claudeAiOauth"]["accessToken"] == stored
          and [path.name for path in store.glob("key_*.json") if read(path)["env"].get("CLAUDE_CODE_OAUTH_TOKEN") == token]
          == [kept.name])
    web, desktop = log("web"), log("desktop")
    result = run("long-lived token")
    login = read(credentials)["claudeAiOauth"]
    check("back on the token: the login of .credentials.json again, no account of claude.ai named",
          login["accessToken"] == token and login["refreshToken"] is None and login["scopes"] == ["user:inference"]
          and "oauthAccount" not in read(config)
          and "Switched to long-lived token, a long-lived token. Remote Control doesn't run on one, and claude.ai in "
          "Chrome and" in result.stdout.splitlines())
    check("back on the token: claude.ai in Chrome and Desktop stay on their account",
          log("web") == web and log("desktop") == desktop)
    # The same kind of token, with the account of claude.ai another login left in .claude.json: still a token, never that
    # account's login.
    run("a@example.com")
    saved_login = read(account("a@example.com"))["login"]
    other = "sk-ant-oat01-over-an-account-0123"
    write(credentials, dict(read(credentials), claudeAiOauth={"accessToken": other, "refreshToken": None,
                                                              "expiresAt": FAR, "scopes": ["user:inference"]}))
    result = run("list")
    check("a token where .claude.json names an account: kept as a token, the account's file never takes it",
          read(account("a@example.com"))["login"] == saved_login and "* long-lived token 2 " in result.stdout
          and read(store / "key_long-lived_token_2.json")["env"] == {"CLAUDE_CODE_OAUTH_TOKEN": other})
    # A login no account keeps, without its account in .claude.json: a switch refuses rather than lose it.
    write(credentials, {"claudeAiOauth": {"accessToken": "Z-access", "refreshToken": "Z-refresh", "expiresAt": FAR,
                                          "refreshTokenExpiresAt": FAR}})
    write(config, {"hasCompletedOnboarding": True})
    result = run("a@example.com")
    check("a switch over a login no account keeps: refused, the login stays", result.returncode == 1
          and "claude-switch: ~/.claude/.credentials.json holds a login no account keeps, which the switch would lose, "
          "nothing changed." in result.stderr.splitlines()
          and read(credentials)["claudeAiOauth"]["accessToken"] == "Z-access")
finally:
    shutil.rmtree(root, ignore_errors=True)

print(f"{passes} passed, {len(failures)} failed")
sys.exit(1 if failures else 0)
