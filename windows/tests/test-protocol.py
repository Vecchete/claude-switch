#!/usr/bin/env python3
"""The protocol other programs drive the Windows port with, on Windows: its commands with --json, on scratch profiles,
with a stand-in claude. Every answer is one JSON object on one line of the standard output, checked against
docs/protocol.schema.json with its exit status and its code: protocol and the version install.ps1 wrote, the wrong
calls, list, rename, add and its refusals, use, the groups own and proxy both ways and back, group move, order, auto,
renew, delete, backup, add --last, watch --open, a store another run holds, refresh, a login of a long-lived token, and
the sign-in login start leads on a pseudo console with the stand-in claude: the link, a wrong code, a good one, --renew,
cancel and a sign-in past its time, its worker ending each time. No secret is ever in what claude-switch prints.
tests/test-protocol.py is the contract itself, run against the port on Linux. These run on Windows, and on Linux.
Usage: test-protocol.py [SCRIPT], windows/claude-switch.py by default."""
import contextlib
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time

WINDOWS = os.name == "nt"
if WINDOWS:
    import msvcrt
else:
    import fcntl
HERE = pathlib.Path(__file__).resolve().parent
SCRIPT = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else HERE.parent / "claude-switch.py").resolve()
SCHEMA = json.loads((HERE.parent.parent / "docs" / "protocol.schema.json").read_text(encoding="utf-8"))
FAR = 4102444800000
NO_WINDOW = subprocess.CREATE_NO_WINDOW if WINDOWS else 0
failures = []
passes = 0
SECRETS = set()
OUTPUTS = []
NOT_ONE = []


def check(name, condition):
    global passes
    try:
        condition = bool(condition() if callable(condition) else condition)
    except Exception as error:
        print(f"  ({type(error).__name__}: {error})")
        condition = False
    if condition:
        passes += 1
    else:
        failures.append(name)
        print("FAIL", name)
        if os.environ.get("CLAUDE_SWITCH_FAIL_FAST"):
            sys.exit(1)


def errors_of(instance, schema, path="$"):
    """What INSTANCE breaks of SCHEMA, as far as docs/protocol.schema.json goes: $ref, allOf, anyOf, const, enum, type,
    required, properties, items, minItems, minLength and minimum of Draft 7. jsonschema isn't installed here."""
    if "$ref" in schema:
        return errors_of(instance, SCHEMA["definitions"][schema["$ref"].rsplit("/", 1)[1]], path)
    found = []
    for part in schema.get("allOf", []):
        found += errors_of(instance, part, path)
    if "anyOf" in schema and all(errors_of(instance, part, path) for part in schema["anyOf"]):
        found.append(f"{path}: none of anyOf")
    if "const" in schema and instance != schema["const"]:
        found.append(f"{path}: not {schema['const']!r}")
    if "enum" in schema and instance not in schema["enum"]:
        found.append(f"{path}: {instance!r} not in {schema['enum']}")
    kinds = schema.get("type")
    if kinds is not None:
        tests = {"object": lambda value: isinstance(value, dict), "array": lambda value: isinstance(value, list),
                 "string": lambda value: isinstance(value, str), "boolean": lambda value: isinstance(value, bool),
                 "null": lambda value: value is None,
                 "integer": lambda value: isinstance(value, int) and not isinstance(value, bool),
                 "number": lambda value: isinstance(value, (int, float)) and not isinstance(value, bool)}
        if not any(tests[kind](instance) for kind in (kinds if isinstance(kinds, list) else [kinds])):
            found.append(f"{path}: {instance!r} is not {kinds}")
            return found
    if isinstance(instance, dict):
        found += [f"{path}: no {key}" for key in schema.get("required", []) if key not in instance]
        for key, part in schema.get("properties", {}).items():
            if key in instance:
                found += errors_of(instance[key], part, f"{path}.{key}")
    if isinstance(instance, list):
        if len(instance) < schema.get("minItems", 0):
            found.append(f"{path}: fewer than {schema['minItems']} items")
        if "items" in schema:
            for index, item in enumerate(instance):
                found += errors_of(item, schema["items"], f"{path}[{index}]")
    if isinstance(instance, str) and len(instance) < schema.get("minLength", 0):
        found.append(f"{path}: shorter than {schema['minLength']}")
    if isinstance(instance, (int, float)) and not isinstance(instance, bool) and "minimum" in schema \
            and instance < schema["minimum"]:
        found.append(f"{path}: below {schema['minimum']}")
    return found


def valid(answer, definition):
    found = errors_of(answer, {"$ref": f"#/definitions/{definition}"})
    for error in found[:2]:
        print(f"  schema {definition}: {error}")
    return not found


def executable(path, text):
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


def running(pid):
    """True while the process PID runs."""
    if not isinstance(pid, int) or pid <= 0:
        return False
    if not WINDOWS:
        return pathlib.Path(f"/proc/{pid}").exists()
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return False
    try:
        code = wintypes.DWORD()
        return bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259
    finally:
        kernel.CloseHandle(handle)


def gone(predicate, seconds=15):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.2)
    return predicate()


root = pathlib.Path(tempfile.mkdtemp(prefix="claude-switch-protocol."))
try:
    bin_, state = root / "bin", root / "state"
    for folder in (bin_, state):
        folder.mkdir()
    fake = HERE / "fake-claude.py"
    if WINDOWS:
        executable(bin_ / "claude.cmd", f'@"{sys.executable}" "{fake}" %*\n')
        executable(bin_ / "schtasks.cmd", '@echo %*>>"%FAKE_STATE%\\watch"\n@exit /b 0\n')
    else:
        executable(bin_ / "claude", f'#!/bin/sh\nexec "{sys.executable}" "{fake}" "$@"\n')
        executable(bin_ / "systemctl", '#!/bin/sh\nprintf "%s\\n" "$*" >> "$FAKE_STATE/watch"\n')
    # A PATH without claude: the commands of this one but the folder of the stand-in.
    clean = {key: value for key, value in os.environ.items() if not key.upper().startswith(("CLAUDE", "ANTHROPIC"))}
    clean.update(PATH=f"{bin_}{os.pathsep}{os.environ['PATH']}", FAKE_STATE=str(state), PYTHONDONTWRITEBYTECODE="1")
    no_claude = os.pathsep.join(part for part in os.environ["PATH"].split(os.pathsep)
                                if not (pathlib.Path(part) / ("claude.exe" if WINDOWS else "claude")).exists()
                                and not (pathlib.Path(part) / "claude.cmd").exists())
    calls = state / "calls"
    # The temporary folder of every run, which each leaves as it found it.
    temporary = root / "temp"
    temporary.mkdir()
    clean.update(TEMP=str(temporary), TMP=str(temporary), TMPDIR=str(temporary))

    def fresh(name):
        """A new profile: the claude.ai account a live, b kept, settings.json with an entry of the user's, and the
        helpers of claude-switch where install.ps1 puts them, usage.py and signin.py of this checkout among them."""
        home = root / name
        claude = home / ".claude"
        store = home / ".claude-accounts"
        share = home / ".local" / "share" / "claude-switch"
        for folder in (claude, store, share):
            folder.mkdir(parents=True)
        login = {"accessToken": "A-access", "refreshToken": "A-refresh", "expiresAt": FAR, "refreshTokenExpiresAt": FAR,
                 "scopes": ["user:inference", "user:profile"], "subscriptionType": "max"}
        (claude / ".credentials.json").write_text(json.dumps({"claudeAiOauth": login}), encoding="utf-8")
        (home / ".claude.json").write_text(json.dumps({"oauthAccount": {
            "emailAddress": "a@example.com", "accountUuid": "acct-a", "organizationUuid": "org-of-a-0000"},
            "hasCompletedOnboarding": True}), encoding="utf-8")
        (store / "b@example.com_org-of-b.json").write_text(json.dumps({"name": "", "login": {"claudeAiOauth": {
            **login, "accessToken": "B-access", "refreshToken": "B-refresh", "subscriptionType": "pro"}},
            "oauthAccount": {"emailAddress": "b@example.com", "accountUuid": "acct-b",
                             "organizationUuid": "org-of-b-0000"}}), encoding="utf-8")
        (claude / "settings.json").write_text(json.dumps({"env": {"ENABLE_TOOL_SEARCH": "true"}, "model": "opus"}),
                                              encoding="utf-8")
        for helper in ("usage.py", "signin.py" if WINDOWS else None):
            if helper:
                shutil.copy2(HERE.parent / helper, share / helper)
        if not WINDOWS:
            shutil.copy2(HERE.parent.parent / "share" / "signin.py", share / "signin.py")
        for helper in share.iterdir():
            helper.chmod(0o755)
        (share / "version").write_text("0123456789abcdef0123456789abcdef01234567\n", encoding="utf-8")
        return home

    def environment(home, extra=None):
        return dict(clean, HOME=str(home), USERPROFILE=str(home), APPDATA=str(home / "roaming"),
                    LOCALAPPDATA=str(home / "local"), **(extra or {}))

    def run(home, *arguments, stdin="", env=None, timeout=180):
        """claude-switch ARGUMENTS --json on HOME: its exit status and its answer, None when its standard output isn't one
        JSON object alone on one line."""
        result = subprocess.run([sys.executable, "-I", str(SCRIPT), *arguments, "--json"], input=stdin,
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                                cwd=home, env=environment(home, env))
        OUTPUTS.append(result.stdout + result.stderr)
        try:
            answer = json.loads(result.stdout)
            if not isinstance(answer, dict) or result.stdout.count("\n") != 1 or not result.stdout.endswith("\n"):
                raise ValueError("not one object on one line")
        except ValueError:
            NOT_ONE.append(f"{' '.join(arguments)}: {result.stdout[:200]!r}")
            answer = None
        run.last = result
        return result.returncode, answer

    def code_of(answer):
        return ((answer or {}).get("error") or {}).get("code")

    def env_of(home):
        return json.loads((home / ".claude" / "settings.json").read_text(encoding="utf-8")).get("env", {})

    def set_env(home, entries):
        path = home / ".claude" / "settings.json"
        settings = json.loads(path.read_text(encoding="utf-8"))
        settings.setdefault("env", {}).update(entries)
        path.write_text(json.dumps(settings), encoding="utf-8")

    def stored(home, name):
        return json.loads((home / ".claude-accounts" / f"key_{name}.json").read_text(encoding="utf-8"))

    def by_detail(answer, ending):
        return [account for account in (answer or {}).get("accounts", []) if account["detail"].endswith(ending)]

    def reading(home, stem, data):
        usage = home / ".claude-accounts" / ".usage"
        usage.mkdir(exist_ok=True)
        (usage / f"{stem}.json").write_text(json.dumps(data), encoding="utf-8")

    @contextlib.contextmanager
    def store_held(home):
        """The store held as another run of claude-switch holds it: a byte range lock on Windows, flock elsewhere."""
        handle = open(home / ".claude-accounts" / ".lock", "a+b")
        try:
            if WINDOWS:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_EX)
            yield
        finally:
            handle.close()

    now = int(time.time() * 1000)

    # What claude-switch is and what it takes: the version install.ps1 wrote, and every capability it lists is one the
    # port does.
    home = fresh("protocol")
    status, answer = run(home, "protocol")
    check("protocol: exit 0, as the schema says", status == 0 and valid(answer, "protocol"))
    check("protocol: the version install.ps1 wrote, Claude Code", answer["tool"] == {
        "name": "claude-switch", "version": "0123456789abcdef0123456789abcdef01234567", "harness": "claude"})
    check("protocol: version 1, nothing changed", answer["versions"] == [1] and answer["changed"] is False)
    check("protocol: what the port does", answer["capabilities"] == [
        "groups", "copies", "login", "add", "renew", "usage", "auto", "five-hour", "order", "rename", "refresh", "last",
        "watch-open", "backup", "set", "owns-models", "session-models", "auto-now", "dry-run", "own-values",
        "account-models"])
    check("protocol: the groups and the four ways to add an account", answer["groups"] == ["own", "proxy"]
          and [method["id"] for method in answer["methods"]] == ["claude-ai", "long-lived-token", "api-key", "gateway-key"])
    fields = {field["id"] for method in answer["methods"] if method["id"] == "gateway-key" for field in method["fields"]}
    check("protocol: a gateway key takes every model name",
          {"model", "default_fable_model_name", "claude_code_auto_mode_model", "custom_model_option"} <= fields)
    (home / ".local" / "share" / "claude-switch" / "version").unlink()
    check("protocol: unknown without a version file", run(home, "protocol")[1]["tool"]["version"] == "unknown")
    status, answer = run(home, "protocol", env={"PATH": no_claude})
    check("protocol without claude: answered", status == 0 and answer and answer["ok"])
    status, answer = run(home, "list", env={"PATH": no_claude})
    check("list without claude: not-installed", status == 1 and code_of(answer) == "not-installed"
          and valid(answer, "error"))

    # Wrong calls.
    for arguments, code, number, name in ((("list", "--bogus"), "usage", 2, "an option list doesn't take"),
                                          (("--bogus",), "usage", 2, "an option claude-switch doesn't have"),
                                          ((), "usage", 2, "no command"), (("protocol", "extra"), "usage", 2,
                                                                           "protocol with more"),
                                          (("login",), "usage", 2, "login, a sign-in goes through login start"),
                                          (("watch", "--bogus"), "usage", 2, "watch with an option but --open"),
                                          (("nobody",), "not-found", 1, "an account it doesn't keep")):
        status, answer = run(home, *arguments)
        check(f"{name}: {code}, exit {number}", status == number and code_of(answer) == code and valid(answer, "error"))

    # The accounts.
    reading(home, "b@example.com_org-of-b", {"at": now, "source": "endpoint", "error": None,
                                             "weekly": {"used": 40, "resets": now + 3 * 86400000},
                                             "window": {"used": 10.5, "resets": now + 7200000}, "scoped": []})
    status, answer = run(home, "list")
    check("list: exit 0, as the schema says, nothing changed", status == 0 and valid(answer, "list")
          and answer["changed"] is False and answer["message"] == "2 accounts.")
    a = by_detail(answer, "a@example.com")[0]
    b = by_detail(answer, "b@example.com")[0]
    check("list: the live one active, the other removable", a["active"] and answer["active"] == a["id"]
          and not a["removable"] and b["removable"])
    check("list: ids from the account and organization", a["id"] == hashlib.sha256(b"acct-a/org-of-a-0000\n").hexdigest()[:12])
    check("list: b's limits, the 5 hours first", [(limit["id"], limit["used"]) for limit in b["limits"]]
          == [("five_hour", 10.5), ("weekly", 40.0)])
    check("list: the group own", answer["group"] == "own" and answer["groups"] == [
        {"name": "own", "active": True, "auto": False, "five_hour": False, "order": "kind", "accounts": 2,
         "waiting": None}])

    # An id stays across a rename.
    status, answer = run(home, "rename", b["id"], "work")
    check("rename by id: the same id, the new name, changed", status == 0 and valid(answer, "account-answer")
          and answer["account"]["id"] == b["id"] and answer["account"]["name"] == "work" and answer["changed"])
    check("rename to the name it has: nothing changed", run(home, "rename", "work", "work")[1]["changed"] is False)
    status, answer = run(home, "rename", "work", "group")
    check("rename to a command of the protocol: invalid", status == 1 and code_of(answer) == "invalid")
    status, answer = run(home, "rename", "work", "a@example.com")
    check("rename to another's name: exists", status == 1 and code_of(answer) == "exists")

    # Adding keys, the secret on the standard input.
    GW1 = "sk-gw1-0123456789abcdef"
    SECRETS.add(GW1)
    status, answer = run(home, "add", "--method", "gateway-key", "--name", "gw1", "--field", "base_url=https://gw1.example",
                         "--field", "default_sonnet_model=own/sonnet", stdin=f"{GW1}\n")
    check("add a gateway key: changed, as the schema says", status == 0 and valid(answer, "account-answer")
          and answer["changed"])
    gw1 = (answer or {}).get("account") or {}
    check("add: its kind, its key masked, its gateway", gw1.get("kind") == "gateway-key"
          and gw1.get("detail") == "sk-…cdef · gw1.example" and gw1.get("group") == "own")
    check("add: kept with its URL and model name", stored(home, "gw1")["env"] == {
        "ANTHROPIC_AUTH_TOKEN": GW1, "ANTHROPIC_BASE_URL": "https://gw1.example",
        "ANTHROPIC_DEFAULT_SONNET_MODEL": "own/sonnet"})
    status, answer = run(home, "add", "--method", "gateway-key", "--name", "again", "--field",
                         "base_url=https://gw9.example", stdin=f"{GW1}\n")
    check("the same key again: exists, naming the account that keeps it", status == 1 and code_of(answer) == "exists"
          and answer["error"].get("account") == gw1.get("id"))
    K1 = "sk-ant-api03-0123456789abcdefghij"
    SECRETS.add(K1)
    status, answer = run(home, "add", "--method", "api-key", "--name", "k1", stdin=f"{K1}\n")
    check("add an Anthropic API key: unreadable, with room", status == 0 and answer["account"]["kind"] == "api-key"
          and answer["account"]["state"] == "unreadable" and answer["account"]["room"])
    k1 = answer["account"]
    # The Claude Console's keys of a person and of a service account start otherwise than those of a workspace.
    for kind, name in (("usr", "of a person"), ("svc", "of a service account"), ("new01", "of a kind to come")):
        secret = f"sk-ant-{kind}-0123456789abcdefghij"
        SECRETS.add(secret)
        status, answer = run(home, "add", "--method", "api-key", "--name", "k2", stdin=f"{secret}\n")
        check(f"add an Anthropic API key {name}: kept as one", status == 0 and answer["account"]["kind"] == "api-key"
              and stored(home, "k2")["env"] == {"ANTHROPIC_API_KEY": secret})
        run(home, "delete", "k2")
    for arguments, stdin, code, name in (
            (("--method", "claude-ai", "--name", "x"), "", "usage", "a claude.ai account signs in"),
            (("--method", "nope", "--name", "x"), "x\n", "not-found", "a method it doesn't have"),
            (("--method", "gateway-key", "--name", "x"), "sk-x-0123456789abcdef\n", "invalid", "a gateway key without URL"),
            (("--method", "long-lived-token", "--name", "t1"), "sk-nope-0123456789abcdef\n", "invalid",
             "a long-lived token that isn't one"),
            (("--method", "gateway-key", "--name", "x", "--field", "secret=sk-x"), "", "usage", "a secret as a field"),
            (("--method", "gateway-key", "--name", "x", "--field", "base_url=https://x.example"), "", "invalid",
             "no secret on stdin"),
            (("--method", "api-key", "--name", "x", "--group", "proxy"), f"{K1}x\n", "invalid", "an API key in proxy"),
            (("--method", "api-key", "--name", "x"), "sk-x-0123456789abcdef\n", "invalid", "an API key of another vendor"),
            (("--method", "api-key", "--name", "x"), "sk-ant-oat01-0123456789abcdefghij\n", "invalid",
             "a long-lived token as an API key"),
            (("--method", "api-key", "--name", "x"), "sk-ant-admin01-0123456789abcdefghij\n", "invalid",
             "an Admin API key, which can't call Claude"),
            (("--method", "gateway-key", "--name", "x", "--group", "elsewhere", "--field", "base_url=https://x.example"),
             "sk-x-0123456789abcdef\n", "not-found", "a group it doesn't have")):
        status, answer = run(home, "add", *arguments, stdin=stdin)
        check(f"add, {name}: {code}", code_of(answer) == code and status == (2 if code == "usage" else 1)
              and valid(answer, "error"))

    # Switching, and the groups both ways and back, as another program makes it.
    status, answer = run(home, "use", "gw1")
    check("use a key: changed, active", status == 0 and valid(answer, "account-answer") and answer["changed"]
          and answer["account"]["active"] and env_of(home)["ANTHROPIC_AUTH_TOKEN"] == GW1)
    check("use it again: nothing changed", run(home, "use", "gw1")[1]["changed"] is False)
    before = (home / ".claude" / "settings.json").read_bytes()
    status, answer = run(home, "group", "use", "proxy")
    check("group use of a group without accounts: empty, nothing changed", status == 1 and code_of(answer) == "empty"
          and (home / ".claude" / "settings.json").read_bytes() == before)
    P1 = "sk-p1-0123456789abcdef"
    SECRETS.add(P1)
    status, answer = run(home, "add", "--method", "gateway-key", "--name", "p1", "--group", "proxy", "--field",
                         "base_url=https://proxy.example", stdin=f"{P1}\n")
    p1 = (answer or {}).get("account") or {}
    check("add to proxy: in proxy, not switched", status == 0 and p1.get("group") == "proxy" and not p1.get("active"))
    status, answer = run(home, "group")
    check("group: own and proxy, the machine on own", status == 0 and valid(answer, "groups")
          and answer["active"] == "own" and [group["name"] for group in answer["groups"]] == ["own", "proxy"])
    status, answer = run(home, "group", "use", "proxy")
    env = env_of(home)
    check("Lock: on p1, proxy active, as the schema says", status == 0 and valid(answer, "group-use")
          and answer["account"]["id"] == p1.get("id") and answer["group"]["active"] and env["ANTHROPIC_AUTH_TOKEN"] == P1
          and env["ANTHROPIC_DEFAULT_SONNET_MODEL"] == "" and env["ENABLE_TOOL_SEARCH"] == "true"
          and (home / ".claude-accounts" / ".group").read_text(encoding="utf-8").strip() == "proxy")
    set_env(home, {"ANTHROPIC_MODEL": "proxy/main"})
    status, answer = run(home, "list")
    check("list in proxy: the group proxy, p1 in use, its key without the model names another program wrote",
          answer["group"] == "proxy" and answer["active"] == p1.get("id")
          and stored(home, "p1")["env"] == {"ANTHROPIC_AUTH_TOKEN": P1, "ANTHROPIC_BASE_URL": "https://proxy.example"})
    set_env(home, {"ANTHROPIC_MODEL": ""})
    status, answer = run(home, "group", "use", "own")
    env = env_of(home)
    check("Unlock: back on gw1, where the machine left own, its model name back", status == 0
          and answer["account"]["id"] == gw1.get("id") and env["ANTHROPIC_AUTH_TOKEN"] == GW1
          and env["ANTHROPIC_DEFAULT_SONNET_MODEL"] == "own/sonnet" and not (home / ".claude-accounts" / ".group").exists())
    check("group use of the group the machine is on: nothing changed", run(home, "group", "use", "own")[1]["changed"]
          is False)
    status, answer = run(home, "group", "move", a["id"], "proxy")
    check("a claude.ai account to proxy: invalid", status == 1 and code_of(answer) == "invalid")
    status, answer = run(home, "group", "move", "k1", "proxy")
    check("an API key to proxy: invalid", status == 1 and code_of(answer) == "invalid")
    run(home, "use", "a@example.com")
    status, answer = run(home, "group", "move", "gw1", "proxy")
    check("a gateway key to proxy: moved, without the model names proxy doesn't own", status == 0
          and valid(answer, "account-answer") and answer["account"]["group"] == "proxy"
          and "ANTHROPIC_DEFAULT_SONNET_MODEL" not in stored(home, "gw1")["env"])
    run(home, "group", "move", "gw1", "own")
    check("moved where it is: nothing changed", run(home, "group", "move", "gw1", "own")[1]["changed"] is False)

    # The order of a group, rotation and the 5-hour limit a group at a time. Adding made an order of its own, until
    # the kinds are chosen.
    run(home, "order", "--group", "own", "--by-kind")
    status, answer = run(home, "order", "--group", "own")
    check("order: the accounts of own, by kind, nothing changed", status == 0 and valid(answer, "order")
          and answer["group"]["order"] == "kind" and answer["changed"] is False and len(answer["accounts"]) == 4)
    status, answer = run(home, "order", "--group", "own", b["id"], a["id"])
    check("order NAME...: those first, an order of your own", answer["accounts"][:2] == [b["id"], a["id"]]
          and answer["group"]["order"] == "own" and answer["changed"])
    status, answer = run(home, "order", "--group", "own", "--by-kind", "key", "max")
    check("order --by-kind: by kind again", answer["group"]["order"] == "kind" and answer["changed"])
    status, answer = run(home, "order", "--group", "own", p1.get("id", "none"))
    check("an account of another group in the order: invalid", status == 1 and code_of(answer) == "invalid")
    status, answer = run(home, "auto", "on", "--group", "proxy")
    check("auto on in proxy: said of proxy, as the schema says", status == 0 and valid(answer, "auto")
          and answer["group"]["name"] == "proxy" and answer["group"]["auto"] and answer["changed"]
          and "claude-switch-watch" in (state / "watch").read_text(encoding="utf-8-sig", errors="replace")
          and "StopFailure" in (home / ".claude" / "settings.json").read_text(encoding="utf-8"))
    check("auto 5-hour on in proxy: counted", run(home, "auto", "5-hour", "on", "--group", "proxy")[1]["group"]["five_hour"])
    run(home, "auto", "on", "--group", "own")
    (state / "watch").unlink(missing_ok=True)
    status, answer = run(home, "auto", "off", "--group", "own")
    check("auto off in own while proxy rotates: the task and the hook stay", not answer["group"]["auto"]
          and not (state / "watch").exists() and "StopFailure" in (home / ".claude" / "settings.json").read_text(
              encoding="utf-8"))
    hooked = json.loads((home / ".claude" / "settings.json").read_text(encoding="utf-8"))
    status, answer = run(home, "auto", "off", "--group", "proxy")
    if WINDOWS:
        # hook.py isn't in this profile. Python exits 2 for a file that isn't there, which would wake a session at each
        # limit, so the hook runs claude-switch itself then.
        handler = hooked["hooks"]["StopFailure"][-1]["hooks"][0]
        check("auto on without hook.py: the hook runs claude-switch itself",
              handler["args"][-2:] == [str(SCRIPT), "hook"])
    check("auto off in the last group: the task and the hook go", "StopFailure" not in (
        home / ".claude" / "settings.json").read_text(encoding="utf-8") and (state / "watch").exists())
    check("auto off again: nothing changed", run(home, "auto", "off", "--group", "proxy")[1]["changed"] is False)

    # Renewing and deleting.
    NEW = "sk-p1-renewed-0123456789wxyz"
    SECRETS.add(NEW)
    status, answer = run(home, "renew", "p1", stdin=f"{NEW}\n")
    check("renew: the new secret kept", status == 0 and valid(answer, "account-answer")
          and stored(home, "p1")["env"]["ANTHROPIC_AUTH_TOKEN"] == NEW and answer["account"]["detail"].startswith("sk-…wxyz"))
    status, answer = run(home, "renew", a["id"], stdin="x\n")
    check("renew a claude.ai account: invalid, login start --renew signs it in", status == 1
          and code_of(answer) == "invalid" and "login start --renew" in answer["error"]["message"])
    status, answer = run(home, "delete", "a@example.com")
    check("delete the account in use: active", status == 1 and code_of(answer) == "active")

    # The sign-in of the account in use ended: Claude Code empties both tokens, and ~/.claude.json goes on naming the
    # account. It stays the one in use, signed out, and may be deleted then. In a profile of its own.
    ended = fresh("ended")
    login = ended / ".claude" / ".credentials.json"
    run(ended, "list")
    data = json.loads(login.read_text(encoding="utf-8"))
    data["claudeAiOauth"].update(accessToken="", refreshToken="", expiresAt=0)
    login.write_text(json.dumps(data), encoding="utf-8")
    status, answer = run(ended, "list")
    signed_out = by_detail(answer, "a@example.com")[0]
    check("the sign-in of the account in use ended: still the one in use, signed out", status == 0
          and valid(answer, "list") and answer["active"] == signed_out["id"] and signed_out["state"] == "signed-out")
    status, answer = run(ended, "delete", signed_out["id"])
    check("...and it may be deleted: its id, gone", status == 0 and answer["account"] == signed_out["id"]
          and not by_detail(run(ended, "list")[1], "a@example.com"))
    status, answer = run(home, "delete", "k1")
    check("delete another: its id, gone", status == 0 and valid(answer, "delete") and answer["account"] == k1["id"]
          and not (home / ".claude-accounts" / "key_k1.json").exists())

    # A store another run holds: busy within the wait, protocol and login state answered all the same.
    with store_held(home):
        started = time.monotonic()
        status, answer = run(home, "list", env={"CLAUDE_SWITCH_LOCK_WAIT": "1"})
        check("a store another run holds: busy, exit 75, within the wait", status == 75 and code_of(answer) == "busy"
              and valid(answer, "error") and time.monotonic() - started < 30)
        check("protocol while it's held: answered", run(home, "protocol", env={"CLAUDE_SWITCH_LOCK_WAIT": "1"})[0] == 0)

    # A long-lived token as the backup of a claude.ai account, and a key added last.
    BACKUP = "sk-ant-oat01-backup-0123456789"
    SECRETS.add(BACKUP)
    status, answer = run(home, "add", "--method", "long-lived-token", "--name", "max-token", "--backup-of", a["id"],
                         stdin=f"{BACKUP}\n")
    check("add --backup-of: the backup of that account", status == 0 and valid(answer, "account-answer")
          and answer["account"]["backup_of"] == a["id"])
    token = (answer or {}).get("account", {}).get("id", "none")
    status, answer = run(home, "backup", token, "--of", b["id"])
    check("backup --of: changed", status == 0 and answer["account"]["backup_of"] == b["id"] and answer["changed"])
    check("backup --of again: nothing changed", run(home, "backup", token, "--of", b["id"])[1]["changed"] is False)
    status, answer = run(home, "backup", token, "--none")
    check("backup --none: changed, backs up none", answer["account"]["backup_of"] is None and answer["changed"])
    check("backup --none again: nothing changed", run(home, "backup", token, "--none")[1]["changed"] is False)
    status, answer = run(home, "backup", token)
    check("backup with neither --of nor --none: usage", status == 2 and code_of(answer) == "usage")
    status, answer = run(home, "backup", b["id"], "--of", a["id"])
    check("backup with a claude.ai account: invalid", status == 1 and code_of(answer) == "invalid")

    home = fresh("last")
    run(home, "auto", "on")
    FALLBACK = "sk-fallback-0123456789"
    SECRETS.add(FALLBACK)
    status, answer = run(home, "add", "--method", "gateway-key", "--name", "proxy-copy", "--last", "--field",
                         "base_url=https://proxy.example", stdin=f"{FALLBACK}\n")
    _, listed = run(home, "list")
    check("a key added --last with rotation on: kept last, the machine still on its account", status == 0
          and answer["account"]["last"] is True and [account["last"] for account in listed["accounts"]][-1] is True
          and listed["accounts"][0]["active"] and "ANTHROPIC_AUTH_TOKEN" not in env_of(home))

    # watch --open: the caller says a session is open that this user can't see, and rotation goes as the watch's.
    reading(home, "a@example.com_org-of-a", {"at": now, "source": "endpoint", "error": None,
                                             "weekly": {"used": 100, "resets": now + 3 * 86400000}, "scoped": []})
    reading(home, "b@example.com_org-of-b", {"at": now, "source": "endpoint", "error": None,
                                             "weekly": {"used": 30, "resets": now + 3 * 86400000}, "scoped": []})
    status, answer = run(home, "watch")
    check("watch with no session open: nothing", status == 0 and json.loads(
        (home / ".claude" / ".credentials.json").read_text(encoding="utf-8"))["claudeAiOauth"]["accessToken"] == "A-access")
    status, answer = run(home, "watch", "--open")
    check("watch --open: the machine goes to the best account with room", status == 0 and answer and answer["ok"]
          and json.loads((home / ".claude" / ".credentials.json").read_text(encoding="utf-8"))["claudeAiOauth"]
          ["accessToken"] == "B-access")

    # Claude Code signed in with a long-lived token in .credentials.json: kept as one, the account in use, a note says so.
    home = fresh("token-login")
    LIVE = "sk-ant-oat01-signed-in-0123456789"
    SECRETS.add(LIVE)
    (home / ".claude" / ".credentials.json").write_text(json.dumps({"claudeAiOauth": {
        "accessToken": LIVE, "refreshToken": None, "expiresAt": FAR, "scopes": ["user:inference"]}}), encoding="utf-8")
    (home / ".claude.json").write_text(json.dumps({"hasCompletedOnboarding": True}), encoding="utf-8")
    status, answer = run(home, "list")
    tokens = [account for account in (answer or {}).get("accounts", []) if account["kind"] == "long-lived-token"]
    check("signed in with a long-lived token: kept as one, the account in use, a note says so", status == 0
          and len(tokens) == 1 and answer["active"] == tokens[0]["id"]
          and any(".credentials.json held a long-lived token" in note for note in answer["notes"]))
    status, answer = run(home, "refresh")
    check("refresh: done, nothing signed out", status == 0 and valid(answer, "envelope")
          and not any("signed out" in note for note in answer["notes"]))
    b_file = home / ".claude-accounts" / "b@example.com_org-of-b.json"
    b_file.write_text(json.dumps({**json.loads(b_file.read_text(encoding="utf-8")), "dead": "01/12/2026"}),
                      encoding="utf-8")
    status, answer = run(home, "refresh")
    check("refresh with an account signed out: exit 0, a note says so", status == 0
          and any("signed out" in note for note in answer["notes"]))
    status, answer = run(home, "use", "b@example.com")
    check("use an account signed out: signed-out", status == 1 and code_of(answer) == "signed-out")

    # The sign-in login start leads, on a pseudo console with the stand-in claude, which shows a link, then takes the
    # code at its prompt: FAKE_CODE signs in, any other is refused.
    home = fresh("login")
    FLOWS = home / ".claude-accounts" / ".flows"
    signing = {"FAKE_MODE": "code", "FAKE_CODE": "good-code-1", "FAKE_TOKEN": "N", "FAKE_EMAIL": "n@example.com",
               "FAKE_ACCOUNT": "acct-n", "FAKE_ORG": "org-of-n"}

    def flow_pid(flow):
        with contextlib.suppress(OSError, ValueError):
            return json.loads((FLOWS / f"{flow}.json").read_text(encoding="utf-8")).get("pid")
        return None

    def wait_state(flow, states, seconds=30):
        answer = None
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            _, answer = run(home, "login", "state", flow)
            if answer and answer["flow"]["state"] in states:
                return answer
            time.sleep(0.3)
        return answer

    status, answer = run(home, "login", "start", "--method", "claude-ai", "--name", "fresh", env=signing)
    check("login start: the link, waiting for the code, as the schema says", status == 0 and valid(answer, "login")
          and answer["flow"]["state"] == "enter-code" and answer["changed"]
          and answer["flow"]["url"] == "https://claude.ai/oauth/authorize?code=true&client_id=fake&state=fake")
    flow = (answer or {}).get("flow", {}).get("id", "0" * 16)
    check("login start: 15 minutes to sign in", abs(answer["flow"]["expires_at"] - (time.time() + 900)) < 60)
    entry = json.loads(calls.read_text(encoding="utf-8").splitlines()[-1]) if calls.exists() else {}
    check("login start: claude auth login, in a folder of its own, with a browser that opens nothing",
          entry.get("args") == ["auth", "login"] and pathlib.Path(entry.get("config", "")).name.startswith(".signin.")
          and entry.get("browser") == "true" and entry.get("noUpdate") == "1")
    status, answer = run(home, "login", "start", "--method", "claude-ai", env=signing)
    check("a second sign-in meanwhile: in-progress", status == 1 and code_of(answer) == "in-progress")
    with store_held(home):
        status, answer = run(home, "login", "state", flow, env={"CLAUDE_SWITCH_LOCK_WAIT": "1"})
        check("login state while another run holds the store: answered", status == 0
              and answer["flow"]["state"] == "enter-code")
    status, answer = run(home, "login", "input", flow, stdin="bad-code\n")
    answer = wait_state(flow, ("failed", "done"))
    check("a wrong code: failed, in Claude Code's words", valid(answer, "login") and answer["flow"]["state"] == "failed"
          and "Invalid code" in (answer["flow"]["words"] or ""))
    check("the code is in no file of the store", gone(lambda: not any(
        b"bad-code" in path.read_bytes() for path in (home / ".claude-accounts").rglob("*") if path.is_file())))
    check("a wrong code: its worker ended, no sign-in folder left", gone(lambda: not running(flow_pid(flow))
                                                                         and not list((home / ".claude-accounts").glob(".signin.*"))))
    status, answer = run(home, "login", "input", flow, stdin="good\n")
    check("a code for a sign-in that ended: invalid", status == 1 and code_of(answer) == "invalid")
    status, answer = run(home, "login", "start", "--method", "claude-ai", "--name", "fresh", env=signing)
    flow = (answer or {}).get("flow", {}).get("id", "0" * 16)
    run(home, "login", "input", flow, stdin="good-code-1\n")
    answer = wait_state(flow, ("done", "failed"))
    check("a good code: done, as the schema says", valid(answer, "login") and answer["flow"]["state"] == "done"
          and answer["flow"]["account"] == hashlib.sha256(b"acct-n/org-of-n\n").hexdigest()[:12])
    kept = (answer or {}).get("flow", {}).get("account") or "none"
    _, listed = run(home, "list")
    new = [account for account in listed["accounts"] if account["id"] == kept]
    check("the account signed in: kept in own, named, not switched to", len(new) == 1 and new[0]["name"] == "fresh"
          and new[0]["detail"] == "n@example.com" and not new[0]["active"])
    check("its worker ended, its folder gone", gone(lambda: not running(flow_pid(flow))
                                                    and not list((home / ".claude-accounts").glob(".signin.*"))))
    status, answer = run(home, "login", "start", "--renew", kept, env=signing)
    flow = (answer or {}).get("flow", {}).get("id", "0" * 16)
    check("login start --renew: the sign-in asks for its email", status == 0 and answer["flow"]["state"] == "enter-code"
          and json.loads(calls.read_text(encoding="utf-8").splitlines()[-1])["args"]
          == ["auth", "login", "--email", "n@example.com"])
    worker = flow_pid(flow)
    status, answer = run(home, "login", "cancel", flow)
    check("login cancel: cancelled, as the schema says", status == 0 and valid(answer, "login")
          and answer["flow"]["state"] == "cancelled" and answer["changed"])
    check("login cancel: its worker and Claude Code's sign-in end, its folder gone", gone(
        lambda: not running(worker) and not list((home / ".claude-accounts").glob(".signin.*"))))
    check("cancel again: nothing changed", run(home, "login", "cancel", flow)[1]["changed"] is False)
    status, answer = run(home, "login", "start", "--method", "claude-ai", env=dict(signing, CLAUDE_SWITCH_SIGNIN_TIMEOUT="3"))
    flow = (answer or {}).get("flow", {}).get("id", "0" * 16)
    answer = wait_state(flow, ("expired",))
    check("a sign-in past its time: expired, its worker ended", answer and answer["flow"]["state"] == "expired"
          and gone(lambda: not running(flow_pid(flow))))
    for arguments, code, name in ((("state", "0123456789abcdef"), "not-found", "a sign-in it doesn't have"),
                                  (("start", "--method", "long-lived-token"), "not-found", "a method without one"),
                                  (("start", "--renew", "b@example.com", "--group", "proxy"), "invalid",
                                   "a sign-in to proxy")):
        status, answer = run(home, "login", *arguments)
        check(f"login {name}: {code}", status == 1 and code_of(answer) == code)

    # Over everything above.
    check("every answer: one JSON object alone on one line of the standard output", not NOT_ONE)
    for line in NOT_ONE[:5]:
        print(f"  {line}")
    check("no temporary folder of a run left, which would hold what it said",
          gone(lambda: not list(temporary.glob("claude-switch.*"))))
    check("no secret in anything claude-switch printed", not [secret for secret in SECRETS
                                                             if any(secret in output for output in OUTPUTS)])
finally:
    shutil.rmtree(root, ignore_errors=True)

print(f"{passes} passed, {len(failures)} failed")
sys.exit(1 if failures else 0)
