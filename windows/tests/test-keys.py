#!/usr/bin/env python3
"""Smoke tests of the gateway keys of the Windows port: the checks of tests/test-keys.sh, with a stand-in claude, on
scratch profiles. Import, add, renew and remove, switches between keys and claude.ai accounts, how a key is told from
another, settings.json as it can be found, the warnings and the prompt. Then what only Windows does to them: a
settings.json marked read-only, a folder an ACL keeps from writing, a BOM before a piped token, a name a file name can't
hold, and names that differ only by case. They run on Windows, where tests/test-keys.sh can't, and on Linux.
Usage: test-keys.py [SCRIPT], windows/claude-switch.py by default."""
import contextlib
import csv
import datetime
import hashlib
import json
import os
import pathlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import types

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
    return json.loads(path.read_text(encoding="utf-8-sig"))


def executable(path, text):
    """A script the port runs: a .cmd on Windows, a file with a #! line elsewhere."""
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


def user_sid():
    """The SID of this user, for icacls."""
    line = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"], capture_output=True, text=True, check=True).stdout
    return next(csv.reader([line.strip()]))[1]


root = pathlib.Path(tempfile.mkdtemp(prefix="claude-switch-keys."))
# Folders kept from writing and files marked read-only, made writable again before the scratch folder goes.
denied = []
read_only = []


def deny_writes(folder):
    """Keeps this user from making files in FOLDER: its mode on Linux, an ACL entry on Windows, where the read-only
    attribute of a folder means nothing."""
    if WINDOWS:
        subprocess.run(["icacls", str(folder), "/deny", f"*{user_sid()}:(WD,AD)"], capture_output=True, check=True)
    else:
        folder.chmod(0o555)
    denied.append(folder)


def allow_writes(folder):
    if WINDOWS:
        subprocess.run(["icacls", str(folder), "/remove:d", f"*{user_sid()}"], capture_output=True)
    else:
        folder.chmod(0o755)
    if folder in denied:
        denied.remove(folder)


try:
    bin_, state = root / "bin", root / "state"
    for folder in (bin_, state):
        folder.mkdir()
    # claude is never run for a key: this one logs any call.
    fake = HERE / "fake-claude.py"
    if WINDOWS:
        executable(bin_ / "claude.cmd", f'@"{sys.executable}" "{fake}" %*\n')
    else:
        executable(bin_ / "claude", f'#!/bin/sh\nexec "{sys.executable}" "{fake}" "$@"\n')
    clean = {key: value for key, value in os.environ.items() if not key.upper().startswith(("CLAUDE", "ANTHROPIC"))}
    clean.update(PATH=f"{bin_}{os.pathsep}{os.environ['PATH']}", FAKE_STATE=str(state))
    calls = state / "calls"

    # The profile in use: fresh() makes another one.
    P = types.SimpleNamespace()

    def use(name):
        P.home = root / name
        P.credentials = P.home / ".claude" / ".credentials.json"
        P.config = P.home / ".claude.json"
        P.settings = P.home / ".claude" / "settings.json"
        P.store = P.home / ".claude-accounts"
        P.env = dict(clean, HOME=str(P.home), USERPROFILE=str(P.home), APPDATA=str(P.home / "roaming"),
                     LOCALAPPDATA=str(P.home / "local"))

    def run(*arguments, token="", cwd=None, **extra):
        """claude-switch ARGUMENTS on the profile in use, TOKEN on its standard input."""
        return subprocess.run([sys.executable, "-I", str(SCRIPT), *arguments], env=dict(P.env, **extra),
                              cwd=cwd or P.home, input=token, capture_output=True, text=True, encoding="utf-8",
                              timeout=180)

    def out(result):
        return result.stdout + result.stderr

    def key(name):
        return P.store / f"key_{name}.json"

    def env_of(name):
        return read(P.settings).get("env", {}).get(name, "none")

    def emptied(*names):
        """The gateway entries NAMES are in settings.json, emptied."""
        found = read(P.settings).get("env", {})
        return all(found.get(name) == "" for name in names)

    def marked(name):
        return any(line.startswith(f"* {name} ") for line in run("list").stdout.splitlines())

    def live_access():
        return read(P.credentials)["claudeAiOauth"]["accessToken"]

    def set_env(change):
        data = read(P.settings)
        change(data)
        write(P.settings, data)

    def login(letter, email, plan):
        return {"accessToken": f"{letter}-access", "refreshToken": f"{letter}-refresh", "expiresAt": FAR,
                "refreshTokenExpiresAt": FAR, "scopes": ["user:inference", "user:profile"], "subscriptionType": plan}

    def no_secret(text):
        return "-secret" not in text

    use("home")
    write(P.credentials, {"claudeAiOauth": login("A", "a@example.com", "max")})
    write(P.config, {"oauthAccount": {"emailAddress": "a@example.com", "accountUuid": "acct-a",
                                      "organizationUuid": "org-of-a-0000"}, "hasCompletedOnboarding": True})
    write(P.settings, {"env": {"ANTHROPIC_AUTH_TOKEN": "G1-secret", "ANTHROPIC_BASE_URL": "https://gw1.example",
                               "ANTHROPIC_DEFAULT_SONNET_MODEL": "vertex/sonnet", "ENABLE_TOOL_SEARCH": "true"},
                       "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "x"}]}]}, "model": "opus"})
    if not WINDOWS:
        P.settings.chmod(0o660)
    credentials_before = P.credentials.read_bytes()

    # key import keeps the token settings.json holds under the name it's given, before any other command keeps it under
    # the name of its gateway.
    result = run("key", "import", "gw1")
    check("import keeps it", key("gw1").is_file())
    check("import says so", "Kept the gateway key gw1" in out(result))
    if not WINDOWS:
        check("the key file is private", mode(key("gw1")) == 0o600)
    check("import takes the gateway entries", read(key("gw1"))["env"].get("ANTHROPIC_DEFAULT_SONNET_MODEL") == "vertex/sonnet")
    check("import leaves the other entries", "ENABLE_TOOL_SEARCH" not in read(key("gw1"))["env"])
    check("import prints no token", no_secret(out(result)))
    result = run("key", "import", "again")
    check("the same key twice is refused", "already kept as gw1" in out(result) and not key("again").exists())
    result = run("list")
    rows = result.stdout.splitlines()
    check("the key is the active one", any(line.split()[:4] == ["*", "gw1", "https://gw1.example", "key"] for line in rows))
    check("the login is not marked active", any(line.startswith("  a@example.com") for line in rows))
    check("list prints no token", no_secret(out(result)))

    result = run("key", "add", "gw2", "--like", "gw1", "--base-url", "https://gw2.example", token="G2-secret\n")
    gw2 = read(key("gw2"))["env"] if key("gw2").is_file() else {}
    check("add keeps it", gw2.get("ANTHROPIC_AUTH_TOKEN") == "G2-secret")
    check("add takes the URL given", gw2.get("ANTHROPIC_BASE_URL") == "https://gw2.example")
    check("add --like takes its model names", gw2.get("ANTHROPIC_DEFAULT_SONNET_MODEL") == "vertex/sonnet")
    check("add does not switch", env_of("ANTHROPIC_AUTH_TOKEN") == "G1-secret")
    check("add prints no token", no_secret(out(result)))
    run("key", "add", "gw3", "--env", "ANTHROPIC_AUTH_TOKEN=x", token="x\n")
    check("a token on the command line is refused", not key("gw3").exists())
    run("key", "add", "gw3", "--env", "PATH=/x", token="x\n")
    check("an entry that is not a gateway one is refused", not key("gw3").exists())
    run("key", "add", "gw3", "--env", "ANTHROPIC_MODEL=", token="x\n")
    check("an entry without a value is refused", not key("gw3").exists())
    run("key", "add", "gw3", "--like", "a@example.com", token="x\n")
    check("--like a claude.ai account is refused", not key("gw3").exists())
    run("key", "add", "gw3", token="\n")
    check("an empty key is refused", not key("gw3").exists())
    run("key", "add", "key", token="x\n")
    check("a command as a name is refused", not key("key").exists())
    run("key", "add", "gw2", token="x\n")
    check("a name already used is refused", read(key("gw2"))["env"]["ANTHROPIC_AUTH_TOKEN"] == "G2-secret")

    result = run("gw2", cwd=root)
    check("switch to a key reports it", "Switched to gw2, a gateway key" in out(result))
    check("its token is in settings", env_of("ANTHROPIC_AUTH_TOKEN") == "G2-secret")
    check("its URL is in settings", env_of("ANTHROPIC_BASE_URL") == "https://gw2.example")
    check("the other env entries stay", env_of("ENABLE_TOOL_SEARCH") == "true")
    settings = read(P.settings)
    check("the rest of settings stays", settings.get("model") == "opus"
          and settings["hooks"]["Stop"][0]["hooks"][0]["command"] == "x")
    if not WINDOWS:
        check("settings keeps its mode", mode(P.settings) == 0o660)
    check("the claude.ai login is untouched", P.credentials.read_bytes() == credentials_before)
    check("no temp file left", not pathlib.Path(f"{P.settings}.switch").exists())
    check("switch prints no token", no_secret(out(result)))
    check("the same key again", "Already on gw2" in out(run("gw2")))

    result = run("a@example.com")
    check("switch to the login reports it", "Switched to a@example.com" in out(result))
    # Running sessions keep a variable that is gone from settings.json, and take in one that changes.
    check("the gateway entries are emptied, not taken out",
          emptied("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "ANTHROPIC_DEFAULT_SONNET_MODEL"))
    check("the other env entries stay after", env_of("ENABLE_TOOL_SEARCH") == "true")
    check("the login is active again", marked("a@example.com"))
    before = P.settings.read_bytes()
    check("already on the login", "Already on a@example.com" in out(run("a@example.com")))
    check("settings not rewritten for nothing", P.settings.read_bytes() == before)

    run("gw1")
    check("back to the first key", env_of("ANTHROPIC_AUTH_TOKEN") == "G1-secret"
          and env_of("ANTHROPIC_DEFAULT_SONNET_MODEL") == "vertex/sonnet")
    run("gw2")
    check("a key to a key leaves no entry of the first", env_of("ANTHROPIC_BASE_URL") == "https://gw2.example")

    run("rename", "gw2", "second")
    check("a key renamed", marked("second"))

    calls.unlink(missing_ok=True)
    result = run("refresh")
    check("refresh runs beside keys", result.returncode == 0)
    check("refresh never runs claude for a key", not calls.exists())
    check("refresh says nothing of a key", not any(line.startswith(("gw1:", "second:")) for line in out(result).splitlines()))

    def fresh(name):
        """A new profile: the claude.ai account a live, b kept, and settings.json with the gateway key G1, kept as gw1,
        and G2 at another URL kept as gw2."""
        use(name)
        write(P.credentials, {"claudeAiOauth": login("A", "a@example.com", "max")})
        write(P.config, {"oauthAccount": {"emailAddress": "a@example.com", "accountUuid": "acct-a",
                                          "organizationUuid": "org-of-a-0000"}, "hasCompletedOnboarding": True})
        write(P.store / "b@example.com_org-of-b.json",
              {"name": "", "login": {"claudeAiOauth": login("B", "b@example.com", "pro")},
               "oauthAccount": {"emailAddress": "b@example.com", "accountUuid": "acct-b",
                                "organizationUuid": "org-of-b-0000"}})
        write(P.settings, {"env": {"ANTHROPIC_AUTH_TOKEN": "G1-secret", "ANTHROPIC_BASE_URL": "https://gw1.example",
                                   "ANTHROPIC_DEFAULT_SONNET_MODEL": "vertex/sonnet", "ENABLE_TOOL_SEARCH": "true"},
                           "model": "opus"})
        if not WINDOWS:
            for path in (P.store, P.credentials, P.config, P.settings, *P.store.glob("*.json")):
                path.chmod(0o700 if path.is_dir() else 0o600)
        run("key", "import", "gw1")
        run("key", "add", "gw2", "--like", "gw1", "--base-url", "https://gw2.example", token="G2-secret\n")

    # The prompt needs a terminal, so it runs here with q pressed in it: its keys are given to read_key, and the answers
    # to its questions to input. windows/tests/test-prompt.py presses them in a console.
    prompt = root / "prompt.py"
    prompt.write_text(
        "import builtins, importlib.util, sys\n"
        "spec = importlib.util.spec_from_file_location('claude_switch', sys.argv[1])\n"
        "module = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(module)\n"
        "module.read_key = lambda menu: 'q'\n"
        "builtins.input = lambda question='': ''\n"
        "try:\n"
        "    module.cmd_prompt()\n"
        "finally:\n"
        "    module.cleanup()\n", encoding="utf-8")

    def prompted():
        return out(subprocess.run([sys.executable, "-I", str(prompt), str(SCRIPT)], env=P.env, cwd=P.home, input="",
                                  capture_output=True, text=True, encoding="utf-8", timeout=180))

    # From a key to a claude.ai account other than the live login: the login changes and the key goes out.
    fresh("to-other")
    run("gw2")
    run("b@example.com")
    check("key to another login: switched", live_access() == "B-access")
    check("key to another login: the key is emptied", emptied("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL"))
    check("key to another login: marked", marked("b@example.com"))

    # A token no account keeps, as another tool writes one there: it's kept first, under the host of its gateway, so a
    # switch neither loses it nor stops, nor automatic switching after it.
    fresh("unkept")
    set_env(lambda data: data["env"].update(ANTHROPIC_AUTH_TOKEN="G9-secret"))
    result = run("gw2")
    unkept = key("gw1.example")
    kept_env = read(unkept)["env"] if unkept.is_file() else {}
    check("unkept: kept under the host of its gateway", kept_env.get("ANTHROPIC_AUTH_TOKEN") == "G9-secret")
    check("unkept: with its URL and model names", kept_env.get("ANTHROPIC_BASE_URL") == "https://gw1.example"
          and kept_env.get("ANTHROPIC_DEFAULT_SONNET_MODEL") == "vertex/sonnet")
    check("unkept: not the other entries of env", "ENABLE_TOOL_SEARCH" not in kept_env)
    check("unkept: the key file is private", WINDOWS or mode(unkept) == 0o600)
    check("unkept: the switch goes on", result.returncode == 0 and env_of("ANTHROPIC_AUTH_TOKEN") == "G2-secret")
    check("unkept: says so, and how to rename it", "held a gateway key no account kept: it is kept as gw1.example. Rename "
          "it with: claude-switch rename gw1.example NEW_NAME" in out(result))
    check("unkept: prints no token", "-secret" not in out(result))
    run("gw1.example")
    check("unkept: back to it", env_of("ANTHROPIC_AUTH_TOKEN") == "G9-secret" and marked("gw1.example"))
    set_env(lambda data: data["env"].update(ANTHROPIC_AUTH_TOKEN="G8-secret"))
    result = run("list")
    second = P.store / "key_gw1.example_2.json"
    check("unkept: a name taken gets a number",
          second.is_file() and read(second)["name"] == "gw1.example 2" and marked("gw1.example 2"))
    check("unkept: list keeps it before it lists", "it is kept as gw1.example 2" in out(result))
    set_env(lambda data: data["env"].update(ANTHROPIC_AUTH_TOKEN="G7-secret"))
    run("key", "import", "named")
    check("unkept: key import names it itself", key("named").is_file()
          and read(key("named"))["env"].get("ANTHROPIC_AUTH_TOKEN") == "G7-secret"
          and not (P.store / "key_gw1.example_3.json").exists())
    # A rename leaves the file of an account where it is.
    run("rename", "gw1.example", "first")
    run("rename", "gw1.example 2", "second")
    set_env(lambda data: data["env"].update(ANTHROPIC_AUTH_TOKEN="G6-secret"))
    run("list")
    third = P.store / "key_gw1.example_3.json"
    check("unkept: a file a renamed account holds gets a number",
          read(unkept)["env"].get("ANTHROPIC_AUTH_TOKEN") == "G9-secret" and read(unkept)["name"] == "first"
          and third.is_file() and read(third)["name"] == "gw1.example 3")
    run("rename", "b@example.com", "gw3.example")
    set_env(lambda data: data["env"].update(ANTHROPIC_AUTH_TOKEN="G5-secret",
                                            ANTHROPIC_BASE_URL="http://user@gw3.example:4000/anthropic"))
    run("list")
    host_named = P.store / "key_gw3.example_2.json"
    check("unkept: the host alone names it, with a number when an account has that name",
          host_named.is_file() and read(host_named)["name"] == "gw3.example 2" and marked("gw3.example 2"))

    def listed_in_time():
        """list, where a run that hangs fails the checks after it rather than ending the tests."""
        with contextlib.suppress(subprocess.TimeoutExpired):
            run("list")

    # No number makes a name of these: one that hung on them would hang every command, the hook too.
    set_env(lambda data: data["env"].update(ANTHROPIC_AUTH_TOKEN="G4-secret", ANTHROPIC_BASE_URL="https://-gw4.example"))
    listed_in_time()
    kind_named = P.store / "key_gateway_key.json"
    check("unkept: a host that starts with - gives way to its kind",
          kind_named.is_file() and read(kind_named)["env"].get("ANTHROPIC_AUTH_TOKEN") == "G4-secret")
    set_env(lambda data: data["env"].update(ANTHROPIC_AUTH_TOKEN="G3-secret", ANTHROPIC_BASE_URL="https://gw\tx.example"))
    listed_in_time()
    kind_named = P.store / "key_gateway_key_2.json"
    check("unkept: a host with a control character gives way to its kind",
          kind_named.is_file() and read(kind_named)["env"].get("ANTHROPIC_AUTH_TOKEN") == "G3-secret")

    def api_key_only(data):
        for name in ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL"):
            data["env"].pop(name, None)
        data["env"]["ANTHROPIC_API_KEY"] = "K9-secret"

    set_env(api_key_only)
    run("list")
    api = P.store / "key_API_key.json"
    check("unkept: an API key without a gateway is kept as API key",
          api.is_file() and read(api)["env"].get("ANTHROPIC_API_KEY") == "K9-secret")

    # A token several accounts keep, with what tells them apart changed by hand: a switch would lose that change and
    # can't say which account it belongs to, so it refuses.
    fresh("several")
    run("key", "add", "twin", "--like", "gw1", "--env", "ANTHROPIC_DEFAULT_SONNET_MODEL=vertex/other", token="G1-secret\n")
    set_env(lambda data: data["env"].update(ANTHROPIC_DEFAULT_SONNET_MODEL="vertex/third"))
    before = P.settings.read_bytes()
    result = run("gw2")
    check("several: a switch to a key refuses", result.returncode == 1 and "holds a gateway key several accounts keep, "
          "which a switch can't tell apart, nothing changed" in out(result))
    check("several: settings unchanged", P.settings.read_bytes() == before)
    check("several: no key kept for it", len(list(P.store.glob("key_*.json"))) == 3)
    result = run("b@example.com")
    check("several: a switch to a login refuses too", result.returncode == 1 and live_access() == "A-access")
    result = run("list")
    check("several: list says so", "several accounts keep, which can't be told apart" in out(result))
    check("several: list marks no account", not any(line.startswith("*") for line in result.stdout.splitlines()))
    check("several: the prompt says so", "several accounts keep" in prompted())

    # Two keys with the same token at two gateways are two accounts.
    fresh("same-token")
    run("key", "add", "gw3", "--like", "gw1", "--base-url", "https://gw3.example", token="G1-secret\n")
    check("same token: kept", key("gw3").is_file())
    run("gw3")
    check("same token: the one switched to is marked", marked("gw3"))
    result = run("gw1")
    check("same token: a switch back is no 'Already on'", "Switched to gw1" in out(result))
    check("same token: its URL is back", env_of("ANTHROPIC_BASE_URL") == "https://gw1.example")
    result = run("key", "add", "gw4", "--like", "gw1", token="G1-secret\n")
    check("the same key twice under two names is refused", "already kept as gw1" in out(result))
    check("and not kept", not key("gw4").exists())

    # Entries changed by hand in settings.json belong to the active key.
    fresh("edits")
    set_env(lambda data: data["env"].update(ANTHROPIC_DEFAULT_SONNET_MODEL="vertex/sonnet-2"))
    check("hand edit: the key stays active", marked("gw1"))
    check("hand edit: saved to the key", read(key("gw1"))["env"]["ANTHROPIC_DEFAULT_SONNET_MODEL"] == "vertex/sonnet-2")
    run("gw2")
    run("gw1")
    check("hand edit: back after a round trip", env_of("ANTHROPIC_DEFAULT_SONNET_MODEL") == "vertex/sonnet-2")
    set_env(lambda data: data["env"].update(ANTHROPIC_BASE_URL="https://gw1-moved.example"))
    check("a moved URL: the switch goes on", "Switched to gw2" in out(run("gw2")))
    run("gw1")
    check("a moved URL: kept by its key", env_of("ANTHROPIC_BASE_URL") == "https://gw1-moved.example")

    # A running session keeps the ANTHROPIC_MODEL it started on: at a switch to another key the switch says so, and on a
    # login claude-switch remote moves it to the login's model.
    fresh("model")
    set_env(lambda data: data["env"].update(ANTHROPIC_MODEL="vertex/main", ANTHROPIC_DEFAULT_OPUS_MODEL="vertex/opus[1m]"))
    result = run("a@example.com")
    check("a key's ANTHROPIC_MODEL: nothing said at a switch to a login, where running sessions follow",
          "started on the model vertex/main keeps it" not in out(result))
    # claude --resume and --continue bring back the model of the conversation, without the [1m].
    check("a gateway's model names: a switch says resumed conversations keep theirs",
          "A conversation resumed with claude --resume or --continue keeps the model it used, vertex/main, vertex/opus, "
          "vertex/sonnet: /model in it picks another." in out(result))
    result = run("gw1")
    check("to a key with ANTHROPIC_MODEL: nothing said", "keeps it" not in out(result) and "claude --resume" not in out(result))
    check("from it to a key without: said", "started on the model vertex/main keeps it" in out(run("gw2")))

    # The model new sessions start on follows the claude.ai login: a gateway's model name in the model of settings.json
    # becomes the alias of its family, the first of opus, fable, sonnet and haiku its name holds, or goes when it holds
    # none. The [1m] stays on opus and sonnet. An alias and a claude- model stay, and a key leaves the model as it is.
    def model_of():
        return read(P.settings).get("model", "none")

    fresh("login-model")
    set_env(lambda data: data.update(model="vertex_ai/claude-opus-5-5[1m]"))
    result = run("a@example.com")
    check("a gateway's model: the login's of its family, its [1m] kept", model_of() == "opus[1m]")
    check("a gateway's model: said",
          "New sessions start on opus[1m], the claude.ai model of the gateway's vertex_ai/claude-opus-5-5[1m].\n"
          in out(result))
    check("a gateway's model: the rest of settings.json stays", env_of("ENABLE_TOOL_SEARCH") == "true")
    result = run("a@example.com")
    check("a gateway's model: a second run changes nothing and says nothing of it",
          model_of() == "opus[1m]" and "New sessions start" not in out(result))
    run("gw1")
    set_env(lambda data: data.update(model="vertex_ai/claude-sonnet-5-5"))
    result = run("gw2")
    check("to another key: the model stays",
          model_of() == "vertex_ai/claude-sonnet-5-5" and "New sessions start" not in out(result))
    run("b@example.com")
    check("to another login: sonnet", model_of() == "sonnet")
    for gateway, served in (("Bedrock.Anthropic.Claude-Haiku-5", "haiku"), ("gw/claude-fable-5-2", "fable"),
                            ("proxy/opus-or-sonnet", "opus"), ("vertex_ai/claude-sonnet-5-5[1m]", "sonnet[1m]"),
                            ("vertex_ai/claude-haiku-5-5[1m]", "haiku"), ("gw/fable[1m]", "fable")):
        set_env(lambda data, gateway=gateway: data.update(model=gateway))
        run("a@example.com")
        run("b@example.com")
        check(f"between two logins: {gateway} becomes {served}", model_of() == served)
    set_env(lambda data: data.update(model="router/auto"))
    result = run("a@example.com")
    check("a model of no family: it goes, for the login's default", model_of() == "none")
    check("a model of no family: said", "New sessions start on the account's default model, as the gateway's "
          "router/auto names no family of Claude." in out(result))
    for kept in ("sonnet", "opus[1m]", "opusplan", "default", "claude-sonnet-5-5", "claude-opus-5-5[1m]"):
        set_env(lambda data, kept=kept: data.update(model=kept))
        result = run("b@example.com")
        check(f"{kept} stays", model_of() == kept and "New sessions start" not in out(result))
        run("a@example.com")
    run("gw1")
    set_env(lambda data: data.update(model="vertex_ai/claude-opus-5-5"))
    run("key", "remove", "gw1")
    check("the key in use removed: the login's opus", model_of() == "opus")

    # Running sessions follow too, at their prompt: each switch, to a login, a long-lived token or a key, has the usage
    # helper remember them with the model settings.json had before, and the key it went to, for claude-switch remote to
    # keep each one's model under that account's name. A stand-in of the helper logs what it's asked, and apart from
    # when on the sessions ask the account the machine went to.
    fresh("model-follow")
    asked, moments = P.home / "helper.log", P.home / "from.log"
    (P.home / ".local" / "share" / "claude-switch").mkdir(parents=True, exist_ok=True)
    executable(P.home / ".local" / "share" / "claude-switch" / "usage.py",
               f"#!{sys.executable}\nimport sys\nwith open({str(asked)!r}, 'a') as log:\n"
               "    log.write(' '.join(word for word in sys.argv[1:] if not word.startswith('--from=')) + '\\n')\n"
               f"with open({str(moments)!r}, 'a') as log:\n"
               "    log.writelines(word[7:] + '\\n' for word in sys.argv[1:] if word.startswith('--from='))\n")

    def asks(line):
        return asked.read_text().splitlines().count(line) if asked.exists() else 0

    def remote_asks():
        """What the helper was asked about the sessions, but the look at Claude Desktop only Windows takes."""
        return [line for line in asked.read_text().splitlines()
                if line.startswith("remote ") and line != "remote desktop"] if asked.exists() else []

    def asked_from():
        return int((["0"] + moments.read_text().split())[-1]) if moments.exists() else 0

    file_a, file_b = P.store / "a@example.com_org-of-a.json", P.store / "b@example.com_org-of-b.json"
    set_env(lambda data: data.update(model="vertex_ai/claude-opus-5-5[1m]"))
    before = time.time() * 1000
    run("a@example.com")
    check("a key left for the login: the sessions remembered to follow, with the model before",
          asks(f"remote save --model=vertex_ai/claude-opus-5-5[1m] --moved --left={key('gw1')}") == 1
          and "--by-hand" not in asked.read_text())
    check("a key left for the login: the sessions ask it 2 seconds later", asked_from() >= int(before) + 2000)
    asked.unlink(missing_ok=True)
    run("b@example.com")
    check("between two logins: remembered too, here with the model of a login",
          asks(f"remote save --model=opus[1m] --moved --left={file_a}") == 1 and asks("remote save") == 1)
    check("between two logins: the sessions ask the next one at once", 0 < asked_from() <= time.time() * 1000)
    asked.unlink(missing_ok=True)
    before = time.time() * 1000
    run("gw1")
    check("to a key: the sessions ask it 2 seconds later", asked_from() >= int(before) + 2000)
    check("to a key that keeps the model: remembered to follow too, with the key",
          asks(f"remote save --model=opus[1m] --account={key('gw1')} --moved --left={file_b}") == 1)
    run("set", "gw2", "--field", "default_model=openai/gpt-6.2-sol")
    asked.unlink(missing_ok=True)
    run("use", "gw2")
    check("from a key to a key of another model: remembered once, with the model before and the key",
          asks(f"remote save --model=opus[1m] --account={key('gw2')} --moved --left={key('gw1')}") == 1
          and asked.read_text().count("--model") == 1)
    # A long-lived token too, but for Remote Control, which can't run on one: the sessions that have it are set aside
    # before the switch, and those with work to carry on remembered after it.
    run("key", "add", "ftok", token="sk-ant-oat01-F-secret\n")
    run("b@example.com")
    asked.unlink(missing_ok=True)
    run("ftok")
    check("to a long-lived token: Remote Control set aside, then the sessions remembered to follow and carry on",
          [line for line in remote_asks() if line.split()[1] in ("aside", "save")]
          == ["remote aside", f"remote save --model=opus[1m] --moved --left={file_b}"])
    asked.unlink(missing_ok=True)
    run("ftok")
    check("the same token again: nothing remembered", not remote_asks())
    run("gw1")
    set_env(lambda data: data.pop("model", None))
    run("key", "remove", "gw1")
    check("the key in use removed: remembered, with no model before", asks("remote save --model= --moved") == 1)
    (P.home / ".local" / "share" / "claude-switch" / "usage.py").unlink()

    # A gateway key has no sign-in.
    fresh("login")
    calls.unlink(missing_ok=True)
    result = run("login", "gw1")
    check("login with a key: refused", result.returncode == 1)
    check("login with a key: says what renews it", "key renew gw1" in out(result))
    check("login with a key: claude not run", not calls.exists())

    # A new token for a key.
    fresh("renew")
    run("gw2")
    result = run("key", "renew", "gw2", token="G2-new-secret\n")
    check("renew: the key has its new token", read(key("gw2"))["env"]["ANTHROPIC_AUTH_TOKEN"] == "G2-new-secret")
    check("renew: the active key's token is in settings too", env_of("ANTHROPIC_AUTH_TOKEN") == "G2-new-secret")
    check("renew: the rest stays", env_of("ANTHROPIC_BASE_URL") == "https://gw2.example")
    check("renew: the key is still active", marked("gw2"))
    check("renew prints no token", no_secret(out(result)))
    run("key", "renew", "gw1", token="G1-new-secret\n")
    check("renew another key: its file only", read(key("gw1"))["env"]["ANTHROPIC_AUTH_TOKEN"] == "G1-new-secret"
          and env_of("ANTHROPIC_AUTH_TOKEN") == "G2-new-secret")
    result = run("key", "renew", "a@example.com", token="x\n")
    check("renew a claude.ai account: refused", "claude-switch login" in out(result))

    # Forgetting a key.
    fresh("remove")
    run("key", "remove", "gw2")
    check("remove: the key is gone", not key("gw2").exists())
    check("remove another key: settings stays", env_of("ANTHROPIC_AUTH_TOKEN") == "G1-secret")
    run("key", "remove", "gw1")
    check("remove the active key: gone", not key("gw1").exists())
    check("remove the active key: emptied in settings",
          emptied("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "ANTHROPIC_DEFAULT_SONNET_MODEL"))
    check("remove the active key: the login is active", marked("a@example.com"))
    result = run("key", "remove", "b@example.com")
    check("remove a claude.ai account: refused", (P.store / "b@example.com_org-of-b.json").is_file())
    check("remove a claude.ai account: says how to delete it", "claude-switch delete b@example.com" in out(result))

    # Deleting an account: a key as key remove does, the active one included, with what automatic switching read of it.
    fresh("delete")
    write(P.store / ".usage" / "key_gw2.json", {"at": 1})
    result = run("delete", "gw2")
    check("delete a key: gone, with its reading", result.returncode == 0 and not key("gw2").exists()
          and not (P.store / ".usage" / "key_gw2.json").exists() and "Deleted gw2." in result.stdout)
    result = run("delete", "gw1")
    check("delete the active key: its entries emptied in settings", not key("gw1").exists()
          and emptied("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL")
          and "Deleted gw1, and emptied its entries in ~/.claude/settings.json." in result.stdout)
    check("delete the active key: the login is active", marked("a@example.com"))
    check("delete is a reserved name", "delete is a command of this script" in out(run("rename", "b@example.com",
                                                                                       "delete")))
    check("delete with no name: the usage", "Usage: claude-switch delete NAME" in out(run("delete")))
    fresh("removed-by-hand")
    key("gw1").unlink()
    run("b@example.com")
    kept = key("gw1.example")
    check("the active key's file removed by hand: kept again, and the switch goes on", live_access() == "B-access"
          and kept.is_file() and read(kept)["env"].get("ANTHROPIC_AUTH_TOKEN") == "G1-secret"
          and emptied("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL"))
    run("key", "remove", "gw1.example")
    check("and key remove forgets it", not kept.exists() and marked("b@example.com"))

    # settings.json as it can be found.
    fresh("empty")
    P.settings.write_text("", encoding="utf-8")
    run("b@example.com")
    check("empty settings: a login switch puts no gateway entry there",
          live_access() == "B-access" and list(read(P.settings).get("env", {})) == ["CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG"])
    run("gw2")
    check("empty settings: a key switch fills it", env_of("ANTHROPIC_AUTH_TOKEN") == "G2-secret")
    check("empty settings: then marked", marked("gw2"))
    fresh("missing")
    P.settings.unlink()
    run("gw2")
    check("no settings: a key switch creates it", P.settings.is_file() and env_of("ANTHROPIC_AUTH_TOKEN") == "G2-secret")
    if not WINDOWS:
        check("no settings: private", mode(P.settings) == 0o600)
    fresh("invalid")
    P.settings.write_text('{"env": {', encoding="utf-8")
    result = run("gw2")
    check("invalid settings: a key switch refuses", "can't be read as JSON" in out(result)
          and P.settings.read_text(encoding="utf-8") == '{"env": {')

    def linked(folder):
        """settings.json moved to FOLDER and a symbolic link left in its place. False where links can't be made, on a
        Windows without Developer Mode for instance."""
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / "settings.json"
        shutil.move(str(P.settings), str(target))
        try:
            os.symlink(target, P.settings)
        except OSError:
            shutil.move(str(target), str(P.settings))
            return False
        return True

    fresh("link")
    if linked(P.home / "dotfiles"):
        run("gw2")
        check("a symbolic link stays one", P.settings.is_symlink())
        check("the file it points to has the key",
              read(P.home / "dotfiles" / "settings.json")["env"]["ANTHROPIC_AUTH_TOKEN"] == "G2-secret")
        check("no temp file beside it", [path.name for path in (P.home / "dotfiles").iterdir()] == ["settings.json"])
        fresh("read-only")
        linked(P.home / "store")
        deny_writes(P.home / "store")
        result = run("b@example.com")
        check("a link to a folder that can't be written: a login switch refuses first",
              live_access() == "A-access" and "can't write" in out(result))
        run("gw2")
        check("a link to a folder that can't be written: a key switch refuses",
              read(P.home / "store" / "settings.json")["env"]["ANTHROPIC_AUTH_TOKEN"] == "G1-secret")
        allow_writes(P.home / "store")
    else:
        print("skipped: the symbolic link checks, this user can't make links")
    if not WINDOWS:
        groups = [group for group in os.getgroups() if group != os.getgid()]
        if groups:
            fresh("group")
            os.chown(P.settings, -1, groups[0])
            P.settings.chmod(0o660)
            run("gw2")
            check("settings keeps its group", mode(P.settings) == 0o660 and P.settings.stat().st_gid == groups[0])
        else:
            print("skipped: settings keeps its group, this user is in no other group")

    # A gateway that takes its key in headers.
    fresh("headers")
    write(P.settings, {"env": {"ANTHROPIC_BASE_URL": "https://hdr.example",
                               "ANTHROPIC_CUSTOM_HEADERS": "x-portkey-api-key: H-secret", "ENABLE_TOOL_SEARCH": "true",
                               "CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG": "1"}})
    before = P.settings.read_bytes()
    run("b@example.com")
    check("headers no account keeps: no refusal", live_access() == "B-access")
    check("headers no account keeps: left alone", P.settings.read_bytes() == before)
    run("key", "import", "hdr")
    check("headers: kept", read(key("hdr"))["env"].get("ANTHROPIC_CUSTOM_HEADERS") == "x-portkey-api-key: H-secret")
    check("headers: marked", marked("hdr"))
    run("a@example.com")
    check("headers: emptied on a switch to a login", emptied("ANTHROPIC_BASE_URL", "ANTHROPIC_CUSTOM_HEADERS"))
    run("hdr")
    check("headers: back", env_of("ANTHROPIC_CUSTOM_HEADERS") == "x-portkey-api-key: H-secret")

    # An Anthropic API key goes in ANTHROPIC_API_KEY, which gateways and the API take as x-api-key.
    fresh("api-key")
    write(P.settings, {"env": {"ANTHROPIC_API_KEY": "K1-secret", "ANTHROPIC_BASE_URL": "https://xkey.example"}})
    run("key", "import", "k1")
    run("key", "add", "k2", "--like", "k1", token="K2-secret\n")
    check("--like an API key: the token goes in ANTHROPIC_API_KEY",
          sorted(read(key("k2"))["env"]) == ["ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL"])
    run("key", "add", "k3", "--api-key", "--base-url", "https://api.example", token="K3-secret\n")
    check("--api-key: the token goes in ANTHROPIC_API_KEY", read(key("k3"))["env"].get("ANTHROPIC_API_KEY") == "K3-secret")
    run("gw1")
    run("k1")
    check("an API key after a bearer token: the token is emptied", emptied("ANTHROPIC_AUTH_TOKEN"))
    check("an API key after a bearer token: marked", marked("k1"))

    # An interactive Claude Code uses an ANTHROPIC_API_KEY only once it approved the key, by its last 20 characters in
    # ~/.claude.json: a switch to the key approves it.
    def answers():
        found = read(P.config).get("customApiKeyResponses", {})
        return found.get("approved", []), found.get("rejected", [])

    def set_answers(approved, rejected):
        config = read(P.config)
        config["customApiKeyResponses"] = {"approved": approved, "rejected": rejected}
        write(P.config, config)

    def nothing_aside():
        return not any(pathlib.Path(path).exists() for path in (f"{P.config}.switch", f"{P.config}.lock",
                                                                 P.home / ".claude.lock",
                                                                 P.home / ".claude" / ".oauth_refresh.lock"))

    check("a switch to an API key approves it for Claude Code", "K1-secret" in answers()[0])
    check("the approval keeps the rest of .claude.json",
          read(P.config)["oauthAccount"]["emailAddress"] == "a@example.com" and read(P.config)["hasCompletedOnboarding"])
    check("a bearer token is never approved", "G1-secret" not in answers()[0])
    result = run("key", "add", "k4", "--api-key", "--switch", token="K4-secret-0123456789abcdefghijklmnop\n")
    check("only the last 20 characters of a key are approved",
          "6789abcdefghijklmnop" in answers()[0] and "K4-secret" not in P.config.read_text(encoding="utf-8"))
    check("the approval leaves no file aside nor a lock of claude", nothing_aside())
    check("approving prints no token", "-secret" not in out(result))
    set_answers(["other-key-answer"], ["K3-secret"])
    run("k3")
    check("a key refused in /config, switched to: approved",
          "K3-secret" in answers()[0] and "K3-secret" not in answers()[1])
    check("the other answers stay", "other-key-answer" in answers()[0])
    set_answers([], [])
    result = run("k3")
    check("already on a key never approved: approved", "Already on k3" in out(result) and "K3-secret" in answers()[0])
    before = P.config.read_bytes()
    run("k3")
    check("a key approved already: .claude.json not rewritten", P.config.read_bytes() == before)
    result = run("key", "renew", "k3", token="K3-renewed-secret\n")
    check("renewing the active API key approves the new one",
          "K3-renewed-secret" in answers()[0] and "-secret" not in out(result))
    good = P.config.read_bytes()
    P.config.write_text("{", encoding="utf-8")
    before = P.settings.read_bytes()
    result = run("k1")
    check("an unreadable .claude.json stops a switch to an API key",
          result.returncode != 0 and "claude.json can't be read as JSON, nothing changed" in out(result)
          and P.settings.read_bytes() == before)
    check("and leaves no file aside nor a lock of claude", nothing_aside())
    P.config.write_bytes(good)

    # A key add waits for its token with the store unlocked. A list started before the add got there waits for it a
    # moment, so only a list that never ends says the store stayed locked: it would wait 5 minutes for it.
    fresh("unlocked")
    waiting = subprocess.Popen([sys.executable, "-I", str(SCRIPT), "key", "add", "slow"], env=P.env, cwd=P.home,
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    time.sleep(2)
    try:
        result = subprocess.run([sys.executable, "-I", str(SCRIPT), "list"], env=P.env, cwd=P.home, input="",
                                capture_output=True, text=True, encoding="utf-8", timeout=60)
        listed = result.returncode == 0
    except subprocess.TimeoutExpired:
        listed = False
    check("while a key add waits: list runs", listed)
    waiting.communicate(b"S-secret\n", timeout=180)
    check("then the key add goes on", key("slow").is_file())

    # Each run removes only what it was writing itself, so other runs never break a switch: here a run starts and ends
    # while the switch has its file aside.
    fresh("others")
    others = root / "others.py"
    others.write_text(
        "import importlib.util, signal, subprocess, sys\n"
        "spec = importlib.util.spec_from_file_location('claude_switch', sys.argv[1])\n"
        "module = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(module)\n"
        "real = module.replace\n"
        "def replace(source, target):\n"
        "    subprocess.run([sys.executable, '-I', sys.argv[1], 'help'], capture_output=True)\n"
        "    real(source, target)\n"
        "module.replace = replace\n"
        "for number in module.STOPS:\n"
        "    signal.signal(number, module.stop)\n"
        "try:\n"
        "    sys.exit(module.main(sys.argv[2:]))\n"
        "finally:\n"
        "    module.cleanup()\n", encoding="utf-8")

    def beside_another(*arguments):
        return subprocess.run([sys.executable, "-I", str(others), str(SCRIPT), *arguments], env=P.env, cwd=P.home,
                              input="", capture_output=True, text=True, encoding="utf-8", timeout=180)

    result = beside_another("gw2")
    check("a key switch beside another run: done", result.returncode == 0 and env_of("ANTHROPIC_AUTH_TOKEN") == "G2-secret")
    result = beside_another("b@example.com")
    check("a login switch beside another run: done", result.returncode == 0 and live_access() == "B-access")
    # What a switch killed on the way left aside goes at the next run.
    pathlib.Path(f"{P.settings}.switch").write_text("partial", encoding="utf-8")
    pathlib.Path(f"{P.credentials}.switch").write_text("partial", encoding="utf-8")
    run("list")
    check("what a killed switch left aside is removed", not pathlib.Path(f"{P.settings}.switch").exists()
          and not pathlib.Path(f"{P.credentials}.switch").exists())

    # A variable of the shell is only worth a warning when it goes before the account switched to.
    fresh("shell")
    result = run("gw2", ANTHROPIC_AUTH_TOKEN="shell-token")
    check("a token in the shell, a key switch: no warning, settings goes first", "set in this shell" not in out(result))
    result = run("gw1", CLAUDE_CODE_OAUTH_TOKEN="shell-token")
    check("an OAuth token in the shell, a key switch: no warning, the key goes first", "set in this shell" not in out(result))
    result = run("b@example.com", CLAUDE_CODE_OAUTH_TOKEN="shell-token")
    check("an OAuth token in the shell, a login switch: warned", "CLAUDE_CODE_OAUTH_TOKEN is set in this shell" in out(result))
    result = run("a@example.com", ANTHROPIC_AUTH_TOKEN="shell-token")
    check("a token in the shell that the emptied entry cancels: no warning", "set in this shell" not in out(result))
    result = run("gw1", CLAUDE_CONFIG_DIR=str(root / "elsewhere"))
    check("CLAUDE_CONFIG_DIR: warned for a key too", "CLAUDE_CONFIG_DIR is set in this shell" in out(result))
    fresh("shell-api-key")
    write(P.settings, {"env": {"ANTHROPIC_API_KEY": "K1-secret"}})
    run("key", "import", "k1")
    run("b@example.com")
    result = run("k1", ANTHROPIC_AUTH_TOKEN="shell-token")
    check("a bearer token in the shell, a switch to an API key: warned",
          "ANTHROPIC_AUTH_TOKEN is set in this shell" in out(result))

    # What settings.json sets that claude takes before the account.
    fresh("overrides")
    run("b@example.com")
    set_env(lambda data: data.update(apiKeyHelper="echo helper"))
    check("apiKeyHelper before a login: list says so",
          "sets apiKeyHelper, which claude uses before b@example.com" in out(run("list")))
    check("apiKeyHelper after a gateway token: nothing said", "apiKeyHelper" not in out(run("gw2")))
    set_env(lambda data: data["env"].update(CLAUDE_CODE_USE_BEDROCK="1"))
    check("a cloud provider before a key: list says so",
          "sets CLAUDE_CODE_USE_BEDROCK, which claude uses before gw2" in out(run("list")))

    # The prompt marks what list marks.
    fresh("prompt")
    run("gw2")
    shown = prompted().splitlines()
    check("the prompt marks the active key", any("gw2" in line and "active" in line for line in shown))
    check("the prompt doesn't mark the login", not any("a@example.com" in line and "active" in line for line in shown))
    set_env(lambda data: data["env"].update(ANTHROPIC_AUTH_TOKEN="G9-secret"))
    text = prompted()
    check("the prompt keeps an unkept key first, and marks it", "it is kept as gw2.example" in text
          and any("gw2.example" in line and "active" in line for line in text.splitlines()))
    check("the prompt prints no token", no_secret(text))

    # A key another tool writes while the prompt waits for its first key: the next listing keeps it, after a and Enter,
    # and so does a switch from the list it showed before. gw2 stands for the number of its row there.
    waiting = root / "waiting.py"
    waiting.write_text(
        "import builtins, importlib.util, json, sys\n"
        "spec = importlib.util.spec_from_file_location('claude_switch', sys.argv[1])\n"
        "module = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(module)\n"
        "keys = iter(json.loads(sys.argv[2]))\n"
        "def key(menu):\n"
        "    if not key.written:\n"
        "        key.written = True\n"
        "        settings = json.loads(module.SETTINGS.read_text(encoding='utf-8'))\n"
        "        settings['env']['ANTHROPIC_AUTH_TOKEN'] = 'G9-secret'\n"
        "        module.SETTINGS.write_text(json.dumps(settings), encoding='utf-8')\n"
        "    given = next(keys, 'q')\n"
        "    if given == 'gw2':\n"
        "        return str([file.name for file in menu.files].index('key_gw2.json') + 1)\n"
        "    return given\n"
        "key.written = False\n"
        "module.read_key = key\n"
        "builtins.input = lambda question='': ''\n"
        "try:\n"
        "    module.cmd_prompt()\n"
        "finally:\n"
        "    module.cleanup()\n", encoding="utf-8")

    def while_prompt_waits(*keys):
        return out(subprocess.run([sys.executable, "-I", str(waiting), str(SCRIPT), json.dumps(keys)], env=P.env,
                                  cwd=P.home, input="", capture_output=True, text=True, encoding="utf-8", timeout=180))

    fresh("prompt-waits")
    text = while_prompt_waits("a", "q")
    check("a key written while the prompt waits: the next listing keeps it", "it is kept as gw1.example" in text
          and any(") gw1.example " in line and "active" in line for line in text.splitlines()))
    fresh("prompt-waits-switch")
    while_prompt_waits("gw2", "\r")
    kept = key("gw1.example")
    check("a key written while the prompt waits: a switch from its list keeps it first",
          env_of("ANTHROPIC_AUTH_TOKEN") == "G2-secret" and kept.is_file()
          and read(kept)["env"].get("ANTHROPIC_AUTH_TOKEN") == "G9-secret")

    # a asks first whether the account is a subscription or a key. What the prompt runs for it is printed here, and a
    # key is kept for real, by a claude-switch of its own that reads the token from the standard input.
    fresh("prompt-add")
    answering = root / "answering.py"
    answering.write_text(
        "import builtins, importlib.util, json, sys\n"
        "spec = importlib.util.spec_from_file_location('claude_switch', sys.argv[1])\n"
        "module = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(module)\n"
        "keys = iter(json.loads(sys.argv[2]) + ['q'])\n"
        "answers = iter(json.loads(sys.argv[3]))\n"
        "module.read_key = lambda menu: next(keys, None)\n"
        "builtins.input = lambda question='': print('ASK', question, flush=True) or next(answers, '')\n"
        "real = module.run\n"
        "def run(command):\n"
        "    print('RUN', *command[3:], flush=True)\n"
        "    return real(command) if command[3] == 'key' else 0\n"
        "module.run = run\n"
        "try:\n"
        "    module.cmd_prompt()\n"
        "finally:\n"
        "    module.cleanup()\n", encoding="utf-8")

    def answered(keys, *answers, token=""):
        """The prompt with KEYS pressed, then q, ANSWERS typed to its questions, and TOKEN on its standard input."""
        return out(subprocess.run([sys.executable, "-I", str(answering), str(SCRIPT), json.dumps(keys),
                                   json.dumps(answers)], env=P.env, cwd=P.home, input=token, capture_output=True,
                                  text=True, encoding="utf-8", timeout=180))

    text = answered(["a"], "k", "console", "", "", token="K5-secret\n")
    kept = read(key("console"))["env"] if key("console").is_file() else {}
    check("a, k and no URL: an Anthropic API key", "RUN key add console --api-key\n" in text
          and kept == {"ANTHROPIC_API_KEY": "K5-secret"})
    check("a, k and no URL: says how to switch to it", "Switch to it with: claude-switch console" in text)
    check("a, k and no URL: prints no token", no_secret(text))
    text = answered(["a"], "K", "team", "https://gw5.example", "n", token="T5-secret\n")
    kept = read(key("team"))["env"] if key("team").is_file() else {}
    check("a, k and a URL: a gateway key", kept == {"ANTHROPIC_BASE_URL": "https://gw5.example",
                                                    "ANTHROPIC_AUTH_TOKEN": "T5-secret"})
    check("a, k and a URL: the key is not switched to", env_of("ANTHROPIC_AUTH_TOKEN") == "G1-secret")
    text = answered(["a"], "k", "fast", "https://gw7.example", "y", token="F7-secret\n")
    check("a, k and a switch: the key is added with --switch",
          "RUN key add fast --base-url https://gw7.example --switch" in text)
    check("a, k and a switch: the machine is on the new key", env_of("ANTHROPIC_AUTH_TOKEN") == "F7-secret"
          and "Switched to fast, a gateway key" in text and marked("fast"))
    check("a and s: a sign-in, as a was", "RUN login\n" in answered(["a"], "s", ""))
    check("a, s and a switch: a sign-in that switches", "RUN login --switch\n" in answered(["a"], "s", "Y"))
    text = answered(["a"], "")
    check("a and Enter: back to the list, nothing run", "RUN" not in text and text.count("Claude Code accounts") == 2)
    text = answered(["a"], "x")
    check("a and neither: says what to type", "Type s, k or t." in text and "RUN" not in text)
    # t keeps a long-lived token of a subscription, which claude setup-token prints, asked as one.
    text = answered(["a"], "t", "tk1", "", token="tk1-secret\n")
    kept = read(key("tk1"))["env"] if key("tk1").is_file() else {}
    check("a: the question offers a long-lived token", "t) A long-lived token of a subscription, from claude setup-token"
          in text)
    check("a, t: kept as a long-lived token, whatever it starts with", "RUN key add tk1 --token\n" in text
          and kept == {"CLAUDE_CODE_OAUTH_TOKEN": "tk1-secret"} and "Kept the long-lived token tk1" in text)
    until = datetime.datetime.fromtimestamp(read(key("tk1"))["valid_until"] / 1000).strftime("%d/%m/%Y")
    check("a, t: its row says token, and until when it works, a year from now",
          any(re.search(rf"\) tk1 +long-lived token +token .*until {until}", line) for line in text.splitlines()))
    check("a, t: prints no token", no_secret(text))
    text = answered(["a"], "T", "gw1")
    check("a, t, a name already used: refused at once", "Another account is already called gw1." in text
          and "RUN" not in text)
    check("a, k and Enter for the name: back to the list", "RUN" not in answered(["a"], "k", ""))
    text = answered(["a"], "k", "gw1")
    check("a name already used: refused before the URL is asked",
          "Another account is already called gw1." in text and "RUN" not in text)
    text = answered(["a"], "k", "bare", "gw6.example")
    check("a URL without https://: refused", "starts with https://" in text and "RUN" not in text
          and not key("bare").exists())
    result = run("key", "import", "other", "--switch")
    check("import --switch: refused, it's the key in use already", result.returncode != 0
          and "Usage: claude-switch key import NAME" in out(result) and not key("other").exists())

    # The key shows as it's typed or pasted: it's asked with input, never with getpass.
    asker = root / "asker.py"
    asker.write_text(
        "import builtins, getpass, importlib.util, sys\n"
        "spec = importlib.util.spec_from_file_location('claude_switch', sys.argv[1])\n"
        "module = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(module)\n"
        "def hidden(*arguments, **options):\n"
        "    raise SystemExit('asked without echo')\n"
        "getpass.getpass = hidden\n"
        "builtins.input = lambda question='': print('ASK', question, flush=True) or 'K9-secret'\n"
        "module.sys.stdin = type('Terminal', (), {'isatty': lambda self: True})()\n"
        "module.lock_store = module.unlock_store = lambda: None\n"
        "print('TOKEN', module.read_token('gw9') == 'K9-secret')\n"
        "print('LONG', module.read_token('tk9', 'Long-lived token') == 'K9-secret')\n", encoding="utf-8")
    text = out(subprocess.run([sys.executable, "-I", str(asker), str(SCRIPT)], env=P.env, cwd=P.home, input="",
                              capture_output=True, text=True, encoding="utf-8", timeout=60))
    check("the key is asked where it shows as it's typed or pasted", "ASK Gateway key for gw9: " in text
          and "TOKEN True" in text)
    check("a long-lived token is asked as one, where it shows too", "ASK Long-lived token for tk9: " in text
          and "LONG True" in text)

    # d deletes the account chosen, a number chooses it, after a question that says no by default.
    fresh("prompt-delete")

    def row_of(path):
        """The number of PATH in the list, where the accounts keep the order of their files without usage.py."""
        return str(sorted(file for file in P.store.glob("*.json") if not file.name.startswith(".")).index(path) + 1)

    text = answered([row_of(key("gw2")), "d"], "")
    check("d: asks whether to delete the account chosen, no by default", "ASK Delete gw2? [y/N] " in text
          and key("gw2").is_file())
    text = answered([row_of(key("gw2")), "d"], "y")
    check("d and yes: deleted", not key("gw2").exists() and "Deleted gw2." in text)
    live = P.store / "a@example.com_org-of-a.json"
    text = answered([row_of(live), "d"], "y")
    check("d on the login in place, under a key: refused, the prompt goes on", live.is_file()
          and "a@example.com is the account Claude Code is on: switch to another one before you delete it." in text
          and text.count("Claude Code accounts") == 2)
    check("a number past the list chooses nothing", "ASK Delete gw1? [y/N] " in answered(
        [row_of(key("gw1")), "9", "d"], ""))
    use("no-account")
    P.home.mkdir(parents=True)
    text = answered(["d"])
    check("d with no account: said", "There is no account to delete." in text and "No account yet: a adds one." in text)

    # Every model name Claude Code reads belongs to the key: kept with it, emptied when the machine leaves it.
    fresh("every-model")
    models = {"ANTHROPIC_DEFAULT_FABLE_MODEL": "vertex/fable", "ANTHROPIC_DEFAULT_SONNET_MODEL_NAME": "Sonnet here",
              "ANTHROPIC_CUSTOM_MODEL_OPTION": "vertex/custom", "CLAUDE_CODE_AUTO_MODE_MODEL": "vertex/auto",
              "ANTHROPIC_DEFAULT_MODEL": "vertex/default"}
    set_env(lambda data: data["env"].update(models))
    run("a@example.com")
    check("every model name: kept with the key",
          all(read(key("gw1"))["env"].get(name) == value for name, value in models.items()))
    check("every model name: emptied when the machine leaves the key", emptied(*models))
    run("gw1")
    check("every model name: back with the key", all(env_of(name) == value for name, value in models.items()))
    run("key", "add", "gw5", "--like", "gw1", "--env", "ANTHROPIC_DEFAULT_FABLE_MODEL_DESCRIPTION=Fable here",
        token="G5-secret\n")
    check("every model name: key add --env takes them",
          key("gw5").is_file() and read(key("gw5"))["env"].get("ANTHROPIC_DEFAULT_FABLE_MODEL_DESCRIPTION") == "Fable here")

    # A model name of yours, set on a claude.ai account: a switch to a key keeps it aside, and it's back once no key is in
    # use, at a switch to a claude.ai account or once the key in use is removed. An entry you never had stays unset.
    fresh("own-values")
    own_env = P.store / ".own-env"
    run("b@example.com")
    set_env(lambda data: data["env"].update(ANTHROPIC_MODEL="mine/main", ANTHROPIC_DEFAULT_SONNET_MODEL="mine/sonnet"))
    run("gw2")
    check("to a key: your model name unset there, kept aside without a token", env_of("ANTHROPIC_MODEL") == ""
          and env_of("ANTHROPIC_DEFAULT_SONNET_MODEL") == "vertex/sonnet" and marked("gw2")
          and read(own_env) == {"env": {"ANTHROPIC_MODEL": "mine/main", "ANTHROPIC_DEFAULT_SONNET_MODEL": "mine/sonnet"}})
    set_env(lambda data: data["env"].update(ANTHROPIC_DEFAULT_OPUS_MODEL="picked/opus"))
    run("gw1")
    check("from that key to another: your values still away, the one picked on the first kept with it",
          env_of("ANTHROPIC_MODEL") == "" and read(key("gw2"))["env"].get("ANTHROPIC_DEFAULT_OPUS_MODEL") == "picked/opus")
    result = run("b@example.com")
    check("back on a claude.ai account: your values back, what you never had unset, once",
          env_of("ANTHROPIC_MODEL") == "mine/main" and env_of("ANTHROPIC_DEFAULT_SONNET_MODEL") == "mine/sonnet"
          and env_of("ANTHROPIC_DEFAULT_OPUS_MODEL") == "" and emptied("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL")
          and not own_env.exists())
    run("gw2")
    result = run("key", "remove", "gw2")
    check("the key in use removed: your model name back", env_of("ANTHROPIC_MODEL") == "mine/main"
          and emptied("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL") and marked("b@example.com"))
    # A value changed since, then a key another program wrote: the older value never comes back.
    set_env(lambda data: data["env"].update(ANTHROPIC_MODEL="later/main"))
    set_env(lambda data: data["env"].update(ANTHROPIC_AUTH_TOKEN="W-secret", ANTHROPIC_BASE_URL="https://written.example"))
    run("list")
    run("b@example.com")
    check("a key another program wrote, then back on the claude.ai account: no older value comes back",
          env_of("ANTHROPIC_AUTH_TOKEN") == "" and env_of("ANTHROPIC_MODEL") == "")

    # A long-lived token, which claude setup-token prints, is the login of a subscription. It's kept as a key, goes to the
    # Anthropic API as it is, and a switch puts it in .credentials.json as the login, where every session reads it, a
    # sandbox that copied settings.json once too.
    fresh("token")
    tok = key("tok")
    T1, T4 = "sk-ant-oat01-T1-secret", "sk-ant-oat01-T4-secret"

    def token_login_is(token):
        """The login of .credentials.json is the long-lived token TOKEN, as such a login comes: no refresh token, a year
        ahead, for inference only."""
        login = read(P.credentials).get("claudeAiOauth") or {}
        moment = int(time.time() * 1000)
        return (sorted(login) == ["accessToken", "expiresAt", "refreshToken", "scopes"] and login["accessToken"] == token
                and login["refreshToken"] is None and login["scopes"] == ["user:inference"]
                and moment + 364 * 86400000 < login["expiresAt"] < moment + 366 * 86400000)

    def in_settings(text):
        return text in P.settings.read_text(encoding="utf-8")

    result = run("key", "add", "tok", token=f"{T1}\n")
    check("token: known by its prefix, kept in CLAUDE_CODE_OAUTH_TOKEN alone",
          tok.is_file() and read(tok)["env"] == {"CLAUDE_CODE_OAUTH_TOKEN": T1})
    check("token: says what it kept",
          "Kept the long-lived token tok. Switch to it with: claude-switch tok" in out(result).splitlines())
    check("token: kept with an id of its own", re.fullmatch(r"[0-9a-f]{12}", read(tok).get("id", "")) is not None)
    check("token: add prints no token", no_secret(out(result)))
    check("token: listed as a long-lived token",
          any(re.match(r"^  tok +long-lived token +token ", line) for line in run("list").stdout.splitlines()))
    # Beside the login, .credentials.json holds the logins of MCP servers, which are no account's.
    data = read(P.credentials)
    data.update(mcpOAuth={"srv": {"accessToken": "M-access"}}, organizationUuid="org-of-a-0000")
    write(P.credentials, data)
    result = run("tok", cwd=root)
    check("token: switched, and said Remote Control doesn't run on it",
          "Switched to tok, a long-lived token. Remote Control doesn't run on one, and claude.ai in Chrome and"
          in out(result).splitlines())
    check("token: the login of .credentials.json, as such a login comes", token_login_is(T1))
    check("token: out of settings.json, the gateway entries there emptied", not in_settings("sk-ant-oat")
          and emptied("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "ANTHROPIC_DEFAULT_SONNET_MODEL"))
    check("token: marked, the login it replaced kept by its account, no account of claude.ai named", marked("tok")
          and read(P.store / "a@example.com_org-of-a.json")["login"]["claudeAiOauth"]["accessToken"] == "A-access"
          and read(P.config).get("oauthAccount") is None and read(P.config).get("hasCompletedOnboarding") is True)
    check("token: what is no login stays in .credentials.json, the rest of the login it replaced goes",
          read(P.credentials).get("mcpOAuth") == {"srv": {"accessToken": "M-access"}}
          and "organizationUuid" not in read(P.credentials))
    check("token: the account question off for new sessions", env_of("CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG") == "1")
    check("token: the switch prints no token", no_secret(out(result)))
    check("token: the same token again", "Already on tok" in out(run("tok")))
    result = run("b@example.com")
    check("token to a login: the login in its place, its account named, the token still kept",
          live_access() == "B-access" and read(P.config)["oauthAccount"]["emailAddress"] == "b@example.com"
          and read(tok)["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == T1 and marked("b@example.com"))
    run("tok")
    run("gw1")
    check("token to a gateway key: the key in settings.json, which claude takes before the token, still the login",
          env_of("ANTHROPIC_AUTH_TOKEN") == "G1-secret" and marked("gw1") and token_login_is(T1))
    result = run("key", "add", "tok2", "--base-url", "https://gw.example", token="sk-ant-oat01-T2-secret\n")
    check("token: an option of a gateway is refused", not key("tok2").exists()
          and "A long-lived token goes to the Anthropic API as it is" in out(result))
    run("key", "add", "tok3", "--token", token="other-T3-secret\n")
    check("token: --token keeps one whatever it starts with",
          key("tok3").is_file() and read(key("tok3"))["env"] == {"CLAUDE_CODE_OAUTH_TOKEN": "other-T3-secret"})
    result = run("key", "add", "like-tok", "--like", "tok", token="x\n")
    check("token: --like a token is refused", not key("like-tok").exists() and "tok is a long-lived token" in out(result))
    result = run("tok")
    check("a gateway key to the token that is the login behind it: the key emptied, the login as it was",
          "Switched to tok, a long-lived token. Remote Control doesn't run on one, and claude.ai in Chrome and"
          in out(result).splitlines() and emptied("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL")
          and token_login_is(T1) and marked("tok"))
    result = run("key", "renew", "tok", token=f"{T4}\n")
    check("token renew: the new token in the same entry, and in the login",
          read(tok)["env"] == {"CLAUDE_CODE_OAUTH_TOKEN": T4} and token_login_is(T4) and not in_settings("sk-ant-oat")
          and marked("tok")
          and "Renewed tok. Running sessions take the new token at their next request." in out(result).splitlines())
    check("token renew: prints no token", no_secret(out(result)))
    write(P.store / ".usage" / "key_tok3.json", {"rejected": 1})
    result = run("key", "renew", "tok3", token="sk-ant-oat01-T5-secret\n")
    check("token renew: what the old token was read to have, a refusal of it, goes",
          "Renewed the long-lived token tok3." in out(result).splitlines()
          and not (P.store / ".usage" / "key_tok3.json").exists())
    result = run("key", "renew", "gw2", token="sk-ant-oat01-T6-secret\n")
    check("renew a gateway key with a long-lived token: refused",
          read(key("gw2"))["env"]["ANTHROPIC_AUTH_TOKEN"] == "G2-secret" and "gw2 is a gateway key, nothing changed" in out(result))
    calls.unlink(missing_ok=True)
    result = run("login", "tok")
    check("login with a token: refused, says what renews it", "tok is a long-lived token, it has no sign-in" in out(result)
          and "key renew tok" in out(result) and not calls.exists())
    # The token Claude Code is signed in with would come back as an account at the next run: it goes once another is in
    # use.
    result = run("key", "remove", "tok")
    check("token remove while it's the login: refused, it stays",
          "tok is the account Claude Code is on: switch to another one before you remove it." in out(result)
          and tok.is_file() and token_login_is(T4))
    result = run("delete", "tok")
    check("token delete while it's the login: refused too",
          "tok is the account Claude Code is on: switch to another one before you delete it." in out(result)
          and tok.is_file())
    # A token another tool writes in settings.json, or one written there by hand: kept as an account first.
    set_env(lambda data: data["env"].update(CLAUDE_CODE_OAUTH_TOKEN="sk-ant-oat01-T7-secret"))
    result = run("list")
    lived = key("long-lived_token")
    check("an unkept token: kept as long-lived token",
          lived.is_file() and read(lived)["env"].get("CLAUDE_CODE_OAUTH_TOKEN") == "sk-ant-oat01-T7-secret"
          and "held a long-lived token no account kept: it is kept as long-lived token" in out(result)
          and marked("long-lived token"))
    check("an unkept token in settings.json: its own entry there is no override", "which claude uses before" not in out(result))
    set_env(lambda data: data.update(apiKeyHelper="echo helper"))
    check("an unkept token in settings.json: apiKeyHelper goes before it there, said",
          "sets apiKeyHelper, which claude uses before long-lived token" in out(run("list")))
    set_env(lambda data: data.pop("apiKeyHelper"))
    check("an unkept token: prints no token", no_secret(out(result)))
    result = run("key", "remove", "long-lived token")
    check("token remove: the active one emptied in settings, the login behind it in use again",
          "Removed the long-lived token long-lived token, and emptied its entries in ~/.claude/settings.json."
          in out(result).splitlines() and emptied("CLAUDE_CODE_OAUTH_TOKEN") and marked("tok"))
    # A token an older claude-switch put in settings.json goes to .credentials.json at the next switch to it.
    run("b@example.com")
    set_env(lambda data: data["env"].update(CLAUDE_CODE_OAUTH_TOKEN=T4))
    result = run("tok")
    check("a token in settings.json, as an older version put it there: the login now, emptied there",
          "Switched to tok, a long-lived token. Remote Control doesn't run on one, and claude.ai in Chrome and"
          in out(result).splitlines() and token_login_is(T4) and emptied("CLAUDE_CODE_OAUTH_TOKEN") and marked("tok")
          and read(P.store / "b@example.com_org-of-b.json")["login"]["claudeAiOauth"]["accessToken"] == "B-access")
    # Behind a token, what settings.json sets that claude takes first: apiKeyHelper and a profile, which go before any
    # login, not CLAUDE_CODE_OAUTH_TOKEN emptied.
    run("tok")
    check("token: its own entry is no override", "which claude uses before" not in out(run("list")))
    set_env(lambda data: data.update(apiKeyHelper="echo helper"))
    check("token: apiKeyHelper goes before it, said", "sets apiKeyHelper, which claude uses before tok" in out(run("list")))
    set_env(lambda data: (data.pop("apiKeyHelper"), data["env"].update(ANTHROPIC_PROFILE="work")))
    check("token: a profile goes before it, as before any login, said",
          "sets ANTHROPIC_PROFILE, which claude uses before tok" in out(run("list")))
    set_env(lambda data: data["env"].pop("ANTHROPIC_PROFILE"))
    run("b@example.com", ANTHROPIC_API_KEY="shell-key")
    result = run("tok", ANTHROPIC_API_KEY="shell-key")
    check("token: an API key in the shell that settings.json doesn't cancel, warned",
          "ANTHROPIC_API_KEY is set in this shell" in out(result))
    run("b@example.com", CLAUDE_CODE_OAUTH_TOKEN="shell-token")
    result = run("tok", CLAUDE_CODE_OAUTH_TOKEN="shell-token")
    check("token: another token in the shell that settings.json empties, no warning", "set in this shell" not in out(result))
    set_env(lambda data: data["env"].pop("CLAUDE_CODE_OAUTH_TOKEN"))
    run("b@example.com", CLAUDE_CODE_OAUTH_TOKEN="shell-token")
    result = run("tok", CLAUDE_CODE_OAUTH_TOKEN="shell-token")
    check("token: another token in the shell that nothing empties, warned: claude takes it before the login",
          "CLAUDE_CODE_OAUTH_TOKEN is set in this shell" in out(result))

    # Each account keeps an id that stays across renames: a claude.ai account's comes from its account and organization,
    # as bin/claude-switch makes it, a key's is random. A long-lived token backs up a claude.ai account, the login of the
    # same subscription, by that id: backup NAME --of ACCOUNT or --none. A call that changes nothing says so.
    fresh("backup")
    a_file, b_file = P.store / "a@example.com_org-of-a.json", P.store / "b@example.com_org-of-b.json"
    run("key", "add", "maxtok", token="sk-ant-oat01-B1-secret\n")
    id_a, id_b = read(a_file).get("id"), read(b_file).get("id")
    check("ids: a claude.ai account's comes from its account and organization",
          id_a == hashlib.sha256(b"acct-a/org-of-a-0000\n").hexdigest()[:12])
    check("ids: a store of an earlier version gets them, 12 hex digits each",
          id_b == hashlib.sha256(b"acct-b/org-of-b-0000\n").hexdigest()[:12]
          and all(re.fullmatch(r"[0-9a-f]{12}", read(path).get("id", "")) for path in (key("gw1"), key("gw2"), key("maxtok")))
          and len({read(path)["id"] for path in (key("gw1"), key("gw2"), key("maxtok"))}) == 3)
    result = run("backup", "maxtok", "--of", "a@example.com")
    check("backup --of: the token names the account by its id, and says so", read(key("maxtok")).get("backup_of") == id_a
          and "maxtok backs up a@example.com now: it comes right after it, and takes its place when its sign-in ends."
          in result.stdout.splitlines())
    before = key("maxtok").read_bytes()
    result = run("backup", "maxtok", "--of", "a@example.com")
    check("backup --of the account it backs up already: nothing changed", result.returncode == 0
          and key("maxtok").read_bytes() == before
          and "maxtok backs up a@example.com now: it comes right after it, and takes its place when its sign-in ends."
          in result.stdout.splitlines())
    run("rename", "a@example.com", "max")
    check("ids: a rename keeps the id, so the backup still names its account",
          read(a_file).get("id") == id_a and read(key("maxtok")).get("backup_of") == id_a)
    result = run("backup", "maxtok", "--of", "b@example.com")
    check("backup --of another account: backs up that one now", read(key("maxtok")).get("backup_of") == id_b
          and "maxtok backs up b@example.com now: it comes right after it, and takes its place when its sign-in ends."
          in result.stdout.splitlines())
    run("maxtok")
    kept = read(P.credentials)["claudeAiOauth"]
    check("token kept as a backup: its login names the plan of that account, which claude takes its default model from",
          [kept.get("accessToken"), kept.get("refreshToken"), kept.get("subscriptionType"), "rateLimitTier" in kept]
          == ["sk-ant-oat01-B1-secret", None, "pro", False] and marked("maxtok"))
    run("gw1")
    result = run("backup", "maxtok", "--none")
    check("backup --none: backs up no account", "backup_of" not in read(key("maxtok"))
          and "maxtok backs up no account now." in result.stdout.splitlines())
    before = key("maxtok").read_bytes()
    result = run("backup", "maxtok", "--none")
    check("backup --none of a token that backs up none: nothing changed", result.returncode == 0
          and key("maxtok").read_bytes() == before
          and "maxtok backs up no account now." in result.stdout.splitlines())
    result = run("backup", "b@example.com", "--of", "max")
    check("backup with a claude.ai account: refused, only a long-lived token backs up", result.returncode == 1
          and "b@example.com is no long-lived token: only one backs up a claude.ai account, nothing changed." in result.stderr)
    result = run("backup", "maxtok", "--of", "gw1")
    check("backup of a gateway key: refused, a long-lived token backs up a claude.ai account", result.returncode == 1
          and "gw1 is no claude.ai account: a long-lived token backs up the sign-in of its subscription." in result.stderr
          and "backup_of" not in read(key("maxtok")))
    result = run("backup", "maxtok")
    check("backup with neither --of nor --none: says how", result.returncode == 1
          and "Usage: claude-switch backup NAME --of ACCOUNT, or claude-switch backup NAME --none" in result.stderr)
    run("key", "add", "backup", token="x\n")
    check("backup is a command: no account takes its name", not key("backup").exists())
    # An account named like a command that came since: renamed at the first run, and said.
    write(P.store / "key_old.json", {"kind": "key", "name": "backup", "env": {"ANTHROPIC_AUTH_TOKEN": "O-secret"}})
    result = run("list")
    check("an account named like a command: renamed, and said", read(P.store / "key_old.json")["name"] == "backup 2"
          and "backup is a command of claude-switch now, so that account is called backup 2. Rename it with: "
          "claude-switch rename 'backup 2' NEW_NAME" in result.stderr
          and re.fullmatch(r"[0-9a-f]{12}", read(P.store / "key_old.json").get("id", "")) is not None)

    # What only Windows does to the keys, checked on Linux as well where it means the same.
    # Windows PowerShell can put a BOM before what it pipes into a program.
    fresh("bom-token")
    run("key", "add", "bom", token=chr(0xFEFF) + "B1-secret\r\n")
    check("a BOM and a Windows line end around a piped token: not kept",
          key("bom").is_file() and read(key("bom"))["env"]["ANTHROPIC_AUTH_TOKEN"] == "B1-secret")
    # A Windows editor may save settings.json with a BOM and Windows line ends.
    fresh("bom-settings")
    P.settings.write_bytes(b"\xef\xbb\xbf" + json.dumps(read(P.settings), indent=2).replace("\n", "\r\n").encode())
    run("gw2")
    check("settings with a BOM: read", env_of("ANTHROPIC_AUTH_TOKEN") == "G2-secret" and env_of("ENABLE_TOOL_SEARCH") == "true")
    check("settings with a BOM: written back without it", P.settings.read_bytes()[:1] == b"{")
    # A colon names a stream of the file on NTFS, and * ? < > | can't be in a file name at all.
    fresh("names")
    run("key", "add", "gw:x*", "--like", "gw1", token="X1-secret\n")
    check("a name a file name can't hold: kept under a file name that can", key("gw_x_").is_file())
    result = run("gw:x*")
    check("a name a file name can't hold: switched to by its name", "Switched to gw:x*, a gateway key" in out(result)
          and env_of("ANTHROPIC_AUTH_TOKEN") == "X1-secret")
    # A key renamed keeps its file, so the old name is still taken by it.
    run("rename", "gw1", "first")
    set_env(lambda data: data["env"].update(ANTHROPIC_AUTH_TOKEN="G7-secret"))
    result = run("key", "import", "gw1")
    check("import under the file name of a renamed key: refused, the key stays",
          "Another account is kept as key_gw1.json" in out(result)
          and read(key("gw1"))["env"]["ANTHROPIC_AUTH_TOKEN"] == "G1-secret")
    if WINDOWS:
        # NTFS takes key_GW1.json and key_gw1.json for the same file.
        fresh("case")
        run("key", "add", "GW1", "--base-url", "https://other.example", token="C1-secret\n")
        check("a name that differs only by case: refused, the first key stays",
              read(key("gw1"))["env"]["ANTHROPIC_AUTH_TOKEN"] == "G1-secret" and marked("gw1"))
        # Windows can't rename a file over one marked read-only.
        fresh("read-only-file")
        P.settings.chmod(stat.S_IREAD)
        read_only.append(P.settings)
        before = P.settings.read_bytes()
        result = run("gw2")
        check("settings marked read-only: a key switch refuses and says why", result.returncode == 1
              and "read-only" in result.stderr and P.settings.read_bytes() == before)
        result = run("b@example.com")
        check("settings marked read-only: a login switch from a key refuses first", result.returncode == 1
              and live_access() == "A-access")
        P.settings.chmod(stat.S_IREAD | stat.S_IWRITE)
        run("b@example.com")
        check("settings writable again: the switch goes on", live_access() == "B-access" and emptied("ANTHROPIC_AUTH_TOKEN"))
        # An ACL that keeps this user from making files in ~/.claude, where settings.json is written aside.
        fresh("acl")
        deny_writes(P.home / ".claude")
        result = run("b@example.com")
        check("a folder an ACL keeps from writing: a login switch refuses first",
              live_access() == "A-access" and "can't write" in out(result))
        allow_writes(P.home / ".claude")
finally:
    for folder in list(denied):
        allow_writes(folder)
    for path in read_only:
        with contextlib.suppress(OSError):
            path.chmod(stat.S_IREAD | stat.S_IWRITE)
    shutil.rmtree(root, ignore_errors=True)

print(f"{passes} passed, {len(failures)} failed")
sys.exit(1 if failures else 0)
