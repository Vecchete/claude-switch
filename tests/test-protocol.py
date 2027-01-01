#!/usr/bin/env python3
"""Usage: test-protocol.py SCRIPT USAGE SIGNIN. The protocol other programs drive claude-switch with: its commands with
--json, on scratch HOMEs. Every answer is one JSON object on the standard output, checked against
docs/protocol.schema.json with its exit status and its code. The groups own and proxy and the entries of settings.json
each owns, both ways of a mode switch and back, ids, adds and their refusals, a store another run holds, a store of an
earlier version, and the sign-in login start leads, with a stand-in claude on a pseudo-terminal. No secret is ever in
what claude-switch prints."""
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

SCRIPT, USAGE, SIGNIN = (pathlib.Path(argument).resolve() for argument in sys.argv[1:4])
TESTS = pathlib.Path(__file__).resolve().parent
SCHEMA = json.loads((TESTS.parent / "docs" / "protocol.schema.json").read_text())
try:
    import jsonschema
except ImportError:
    print("FAIL the suite needs python3-jsonschema")
    sys.exit(1)

# claude for these checks: auth login as Claude Code 2.1.340 shows it, a link then a prompt for the code, which it
# takes on its standard input; a code that starts with good signs in an account, any other is refused.
FAKE_CLAUDE = r'''#!/usr/bin/env python3
import json, os, pathlib, sys
args = sys.argv[1:]
if os.environ.get("FAKE_CLAUDE_LOG"):
    with open(os.environ["FAKE_CLAUDE_LOG"], "a") as log:
        log.write(" ".join(args) + "\n")
if args[:2] == ["auth", "login"]:
    email = args[args.index("--email") + 1] if "--email" in args else os.environ.get("FAKE_LOGIN_EMAIL", "n@example.com")
    print("Opening browser to sign in…")
    print("If the browser didn't open, visit:")
    print("https://claude.ai/oauth/authorize?code=true&client_id=c1&state=s1")
    sys.stdout.write("Paste code here if prompted > ")
    sys.stdout.flush()
    code = sys.stdin.readline().strip()
    if not code.startswith("good"):
        print("Couldn't log in: That code wasn't accepted. It may be incomplete, expired, already used, or from an "
              "earlier sign-in attempt. Sign in again to get a new code.")
        sys.exit(1)
    folder = pathlib.Path(os.environ["CLAUDE_CONFIG_DIR"])
    user = email.split("@")[0]
    (folder / ".credentials.json").write_text(json.dumps({"claudeAiOauth": {
        "accessToken": "N-access", "refreshToken": "N-refresh", "expiresAt": 4102444800000,
        "refreshTokenExpiresAt": 4102444800000, "scopes": ["user:inference", "user:profile"],
        "subscriptionType": "max"}}))
    (folder / ".claude.json").write_text(json.dumps({"oauthAccount": {
        "emailAddress": email, "accountUuid": f"acct-{user}", "organizationUuid": f"org-of-{user}"}}))
    print("Login successful.")
    sys.exit(0)
if args[:2] == ["auth", "status"]:
    print('{"loggedIn": true}')
sys.exit(0)
'''
FAR = 4102444800000

T = pathlib.Path(tempfile.mkdtemp(prefix="claude-switch-protocol."))
BIN = T / "bin"
BIN.mkdir()
(BIN / "claude").write_text(FAKE_CLAUDE)
(BIN / "systemctl").write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> {T}/systemctl.log\n')
for tool in BIN.iterdir():
    tool.chmod(0o755)
# The commands of this PATH but claude, for the checks of a machine without it.
NO_CLAUDE = T / "no-claude"
NO_CLAUDE.mkdir()
for folder in [BIN] + [pathlib.Path(part) for part in os.environ["PATH"].split(":") if part]:
    if folder.is_dir():
        for tool in folder.iterdir():
            if tool.name != "claude" and not (NO_CLAUDE / tool.name).exists():
                (NO_CLAUDE / tool.name).symlink_to(tool)
BASE_ENV = {name: value for name, value in os.environ.items()
            if not name.startswith(("CLAUDE", "ANTHROPIC")) and name not in ("HOME", "PATH")}
# Nothing here reaches the Anthropic API: a reading, of a token kept as a backup too, fails at once.
BASE_ENV.update(PATH=f"{BIN}:{os.environ['PATH']}", PYTHONDONTWRITEBYTECODE="1", FAKE_CLAUDE_LOG=str(T / "claude.log"),
                CLAUDE_SWITCH_ANTHROPIC_URL="http://127.0.0.1:9")

passes = fails = 0
# Every secret given to claude-switch, which nothing it prints may hold, and everything it printed.
SECRETS = set()
OUTPUTS = []
NOT_ONE = []


def check(name, ok):
    global passes, fails
    try:
        ok = bool(ok() if callable(ok) else ok)
    except Exception as error:
        print(f"  ({type(error).__name__}: {error})")
        ok = False
    if ok:
        passes += 1
    else:
        fails += 1
        print(f"FAIL {name}")


def valid(answer, definition):
    validator = jsonschema.Draft7Validator({"$ref": f"#/definitions/{definition}",
                                            "definitions": SCHEMA["definitions"]})
    errors = list(validator.iter_errors(answer))
    for error in errors[:2]:
        print(f"  schema {definition}: {error.message} at {list(error.absolute_path)}")
    return not errors


def valid_until(account):
    """The moment until which the long-lived token ACCOUNT of list is valid, None when list says none."""
    return next((fact.get("at") for fact in (account or {}).get("facts", []) if fact.get("label") == "Valid until"), None)


def a_year_ahead(moment):
    """True for a moment a year from now, the time a run of these checks takes aside."""
    year = 365 * 86400
    return isinstance(moment, int) and time.time() + year - 600 < moment <= time.time() + year


def fresh(name):
    """A new HOME: the claude.ai account a live, b kept, settings.json with an entry of the user's, and claude-switch's
    helpers where install.sh puts them."""
    home = T / name
    claude = home / ".claude"
    store = home / ".claude-accounts"
    share = home / ".local" / "share" / "claude-switch"
    for folder in (claude, store, share):
        folder.mkdir(parents=True)
    store.chmod(0o700)
    login = {"accessToken": "A-access", "refreshToken": "A-refresh", "expiresAt": FAR, "refreshTokenExpiresAt": FAR,
             "scopes": ["user:inference", "user:profile"], "subscriptionType": "max"}
    (claude / ".credentials.json").write_text(json.dumps({"claudeAiOauth": login}))
    (home / ".claude.json").write_text(json.dumps({"oauthAccount": {
        "emailAddress": "a@example.com", "accountUuid": "acct-a", "organizationUuid": "org-of-a-0000"},
        "hasCompletedOnboarding": True}))
    (store / "b@example.com_org-of-b.json").write_text(json.dumps({"name": "", "login": {"claudeAiOauth": {
        **login, "accessToken": "B-access", "refreshToken": "B-refresh", "subscriptionType": "pro"}},
        "oauthAccount": {"emailAddress": "b@example.com", "accountUuid": "acct-b", "organizationUuid": "org-of-b-0000"}}))
    (claude / "settings.json").write_text(json.dumps({"env": {"ENABLE_TOOL_SEARCH": "true"}, "model": "opus"}))
    for path in [claude / ".credentials.json", home / ".claude.json", claude / "settings.json", *store.glob("*.json")]:
        path.chmod(0o600)
    for helper, target in ((USAGE, "usage.py"), (SIGNIN, "signin.py")):
        shutil.copy(helper, share / target)
        (share / target).chmod(0o755)
    (share / "version").write_text("0123456789abcdef0123456789abcdef01234567\n")
    return home


def run(home, *arguments, stdin="", env=None, timeout=120):
    """claude-switch ARGUMENTS --json in HOME: its exit status and its answer, None when its standard output is not one
    JSON object alone."""
    result = subprocess.run([str(SCRIPT), *arguments, "--json"], input=stdin, capture_output=True, text=True,
                            timeout=timeout, cwd="/", env={**BASE_ENV, "HOME": str(home), **(env or {})})
    OUTPUTS.append(result.stdout + result.stderr)
    try:
        answer = json.loads(result.stdout)
        if not isinstance(answer, dict) or result.stdout.count("\n") != 1:
            raise ValueError("not one object on one line")
    except ValueError:
        NOT_ONE.append(f"{' '.join(arguments)}: {result.stdout[:200]!r}")
        answer = None
    run.last = result
    return result.returncode, answer


def plain(home, *arguments, env=None):
    """claude-switch ARGUMENTS for people, without --json: what it printed."""
    result = subprocess.run([str(SCRIPT), *arguments], capture_output=True, text=True, timeout=120, cwd="/",
                            env={**BASE_ENV, "HOME": str(home), **(env or {})}, stdin=subprocess.DEVNULL)
    OUTPUTS.append(result.stdout + result.stderr)
    return result.stdout + result.stderr


def code_of(answer):
    return (answer or {}).get("error", {}).get("code")


def env_of(home):
    return json.loads((home / ".claude" / "settings.json").read_text()).get("env", {})


def set_env(home, entries):
    """What another program writes in the env of settings.json."""
    path = home / ".claude" / "settings.json"
    settings = json.loads(path.read_text())
    settings.setdefault("env", {}).update(entries)
    path.write_text(json.dumps(settings))


def stored(home, name):
    return json.loads((home / ".claude-accounts" / f"key_{name}.json").read_text())


def by_detail(answer, ending):
    return [account for account in answer["accounts"] if account["detail"].endswith(ending)]


def reading(home, stem, data):
    usage = home / ".claude-accounts" / ".usage"
    usage.mkdir(exist_ok=True)
    (usage / f"{stem}.json").write_text(json.dumps(data))


def wait_state(home, flow, states, seconds=20):
    answer = None
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        _, answer = run(home, "login", "state", flow)
        if answer and answer["flow"]["state"] in states:
            return answer
        time.sleep(0.3)
    return answer


def workers(flow):
    """The processes that lead the sign-in FLOW."""
    found = []
    for entry in pathlib.Path("/proc").iterdir():
        try:
            if f"login worker {flow}" in (entry / "cmdline").read_bytes().replace(b"\0", b" ").decode():
                found.append(entry.name)
        except OSError:
            pass
    return found


def gone(predicate, seconds=10):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.2)
    return predicate()


now = int(time.time() * 1000)

# What claude-switch is and what it takes, with or without claude.
home = fresh("protocol")
status, answer = run(home, "protocol")
check("protocol: exit 0, as the schema says", status == 0 and valid(answer, "protocol"))
check("protocol: claude-switch, the version install.sh wrote, Claude Code", answer["tool"] == {
    "name": "claude-switch", "version": "0123456789abcdef0123456789abcdef01234567", "harness": "claude"})
check("protocol: version 1", answer["versions"] == [1] and answer["protocol"] == 1)
check("protocol: the groups own and proxy", answer["groups"] == ["own", "proxy"])
check("protocol: copies, a key kept once in each group", "copies" in answer["capabilities"])
check("protocol: the four ways to add an account",
      [method["id"] for method in answer["methods"]] == ["claude-ai", "long-lived-token", "api-key", "gateway-key"])
check("protocol: a sign-in with a code, the others with a secret",
      [method["flow"] for method in answer["methods"]] == ["code", "secret", "secret", "secret"])
fields = {field["id"] for method in answer["methods"] if method["id"] == "gateway-key" for field in method["fields"]}
check("protocol: a gateway key takes its URL, how it's sent, headers and every model name",
      {"secret", "base_url", "auth", "custom_headers", "model", "default_model", "default_sonnet_model",
       "default_fable_model_name", "custom_model_option_supported_capabilities",
       "claude_code_auto_mode_model"} <= fields)
check("protocol: proxy takes gateway keys only",
      [method["id"] for method in answer["methods"] if "proxy" in method["groups"]] == ["gateway-key"])
check("protocol: the prefixes of a token and of an API key",
      [field.get("prefix") for method in answer["methods"] for field in method["fields"] if field["id"] == "secret"]
      == ["sk-ant-oat", "sk-ant-", None])
status, answer = run(home, "protocol", env={"PATH": str(NO_CLAUDE)})
check("protocol without claude: answered", status == 0 and answer and answer["ok"])
status, answer = run(home, "list", env={"PATH": str(NO_CLAUDE)})
check("list without claude: not-installed", status == 1 and code_of(answer) == "not-installed" and valid(answer, "error"))

# Wrong calls.
status, answer = run(home, "list", "--bogus")
check("an option list doesn't take: usage, exit 2", status == 2 and code_of(answer) == "usage")
status, answer = run(home, "--bogus")
check("an option claude-switch doesn't have: usage, exit 2", status == 2 and code_of(answer) == "usage")
status, answer = run(home)
check("no command: usage, exit 2", status == 2 and code_of(answer) == "usage")
status, answer = run(home, "nobody")
check("an account it doesn't keep: not-found, exit 1", status == 1 and code_of(answer) == "not-found")
status, answer = run(home, "protocol", "extra")
check("protocol with more: usage", status == 2 and code_of(answer) == "usage")
status, answer = run(home, "login")
check("login with --json: usage, a sign-in goes through login start", status == 2 and code_of(answer) == "usage")

# The accounts, with what they have left: a from Claude Code's own reading of the account it's on, which costs
# nothing, b from the reading kept.
config = json.loads((home / ".claude.json").read_text())
config["cachedUsageUtilization"] = {"accountUuid": "acct-a", "fetchedAtMs": now, "utilization": {
    "seven_day": {"utilization": 20, "resets_at": "2099-01-01T00:00:00Z"},
    "five_hour": {"utilization": 5, "resets_at": "2099-01-01T00:00:00Z"}}}
(home / ".claude.json").write_text(json.dumps(config))
reading(home, "b@example.com_org-of-b", {"at": now, "source": "endpoint", "error": None,
                                         "weekly": {"used": 40, "resets": now + 3 * 86400000},
                                         "window": {"used": 10.5, "resets": now + 7200000}, "scoped": []})
status, answer = run(home, "list")
check("list: exit 0, as the schema says", status == 0 and valid(answer, "list"))
check("list: changed nothing", answer["changed"] is False)
check("list: both claude.ai accounts, in own", sorted(account["detail"] for account in answer["accounts"])
      == ["a@example.com", "b@example.com"] and all(account["group"] == "own" and account["kind"] == "claude-ai"
                                                   and account["logo"] == "claude" for account in answer["accounts"]))
a = by_detail(answer, "a@example.com")[0]
b = by_detail(answer, "b@example.com")[0]
check("list: the live one is active", a["active"] and not b["active"] and answer["active"] == a["id"])
check("list: ids are 12 hex digits", all(re.fullmatch(r"[0-9a-f]{12}", account["id"]) for account in answer["accounts"]))
check("list: the plans", (a["title"], b["title"]) == ("Max", "Pro"))
check("list: the limits of b, the 5 hours first", [(limit["id"], limit["used"]) for limit in b["limits"]]
      == [("five_hour", 10.5), ("weekly", 40.0)] and b["limits"][1]["resets_at"] == (now + 3 * 86400000) // 1000)
check("list: b has room, its words say what's left", b["room"] and b["state"] == "ok" and "60% left" in b["words"])
check("list: when b was read, and from where", b["reading"] == {"at": now // 1000, "source": "endpoint", "error": None})
check("list: a, as Claude Code read it", a["state"] == "ok" and a["room"] and a["reading"]["source"] == "claude"
      and [(limit["id"], limit["used"]) for limit in a["limits"]] == [("five_hour", 5.0), ("weekly", 20.0)])
check("list: the sign-in's end as a fact", {"label": "Sign-in ends", "at": FAR // 1000} in a["facts"])
check("list: the account in use is not removable", not a["removable"] and b["removable"])
own_state = (answer["groups"] or [{}])[0]
check("list: the group own", answer["group"] == "own" and len(answer["groups"]) == 1 and {
    key: own_state.get(key) for key in ("name", "active", "auto", "five_hour", "order", "accounts")} == {
    "name": "own", "active": True, "auto": False, "five_hour": False, "order": "kind", "accounts": 2})
check("list: no model of its list, rotation keeps each session's model, and nothing waits with rotation off",
      not {"model", "model_resolved", "serving"} & set(own_state) and own_state.get("waiting", "absent") is None)

# An id stays across a rename.
status, answer = run(home, "rename", b["id"], "work")
check("rename by id: the same id, the new name",
      status == 0 and valid(answer, "account-answer") and answer["account"]["id"] == b["id"]
      and answer["account"]["name"] == "work" and answer["changed"])
status, answer = run(home, "rename", "work", "work")
check("rename to the name it has: nothing changed", status == 0 and answer["changed"] is False)
status, answer = run(home, "rename", "work", "list")
check("rename to a command: invalid", status == 1 and code_of(answer) == "invalid")
status, answer = run(home, "rename", "work", a["id"] if False else "a@example.com")
check("rename to another's name: exists", status == 1 and code_of(answer) == "exists")

# Adding keys.
GW1 = "sk-gw1-0123456789abcdef"
SECRETS.add(GW1)
status, answer = run(home, "add", "--method", "gateway-key", "--name", "gw1", "--field", "base_url=https://gw1.example",
                     "--field", "default_sonnet_model=own/sonnet", stdin=f"{GW1}\n")
check("add a gateway key: exit 0, as the schema says, changed",
      status == 0 and valid(answer, "account-answer") and answer["changed"])
gw1 = answer["account"]
check("add: its kind, its key masked, its gateway", gw1["kind"] == "gateway-key" and gw1["logo"] == "gateway"
      and gw1["detail"] == "sk-…cdef · gw1.example" and gw1["group"] == "own")
check("add: kept with its URL and its model name, private",
      stored(home, "gw1")["env"] == {"ANTHROPIC_AUTH_TOKEN": GW1, "ANTHROPIC_BASE_URL": "https://gw1.example",
                                     "ANTHROPIC_DEFAULT_SONNET_MODEL": "own/sonnet"}
      and (home / ".claude-accounts" / "key_gw1.json").stat().st_mode & 0o777 == 0o600)
check("add: no switch without --switch", "ANTHROPIC_AUTH_TOKEN" not in env_of(home))
status, answer = run(home, "add", "--method", "gateway-key", "--name", "again", "--field",
                     "base_url=https://gw9.example", stdin=f"{GW1}\n")
check("the same key under another name: exists, naming the account that keeps it",
      status == 1 and valid(answer, "error") and code_of(answer) == "exists" and answer["error"]["account"] == gw1["id"])
status, answer = run(home, "add", "--method", "long-lived-token", "--name", "t1", stdin="sk-nope-0123456789abcdef\n")
check("a long-lived token that isn't one: invalid", status == 1 and code_of(answer) == "invalid")
K1 = "sk-ant-api03-0123456789abcdefghij"
SECRETS.add(K1)
status, answer = run(home, "add", "--method", "api-key", "--name", "k1", stdin=f"{K1}\n")
check("add an Anthropic API key: its kind, its prefix shown", status == 0 and answer["account"]["kind"] == "api-key"
      and answer["account"]["detail"] == "sk-ant-api03-…ghij" and answer["account"]["logo"] == "anthropic"
      and answer["account"]["state"] == "unreadable" and answer["account"]["room"])
k1 = answer["account"]
# The Claude Console's keys of a person and of a service account start otherwise than those of a workspace (seen on
# 2027-01-01), and the next kind will too.
for kind, name in (("usr", "of a person"), ("svc", "of a service account"), ("new01", "of a kind to come")):
    secret = f"sk-ant-{kind}-0123456789abcdefghij"
    SECRETS.add(secret)
    status, answer = run(home, "add", "--method", "api-key", "--name", "k2", stdin=f"{secret}\n")
    check(f"add an Anthropic API key {name}: kept as one, its prefix shown", status == 0
          and answer["account"]["kind"] == "api-key" and answer["account"]["detail"] == f"sk-ant-{kind}-…ghij"
          and stored(home, "k2")["env"] == {"ANTHROPIC_API_KEY": secret})
    run(home, "delete", "k2")
for arguments, stdin, code, name in (
        (("--method", "claude-ai", "--name", "x"), "", "usage", "a claude.ai account signs in: usage"),
        (("--method", "nope", "--name", "x"), "x\n", "not-found", "a method it doesn't have: not-found"),
        (("--method", "gateway-key", "--name", "x"), "sk-x-0123456789abcdef\n", "invalid", "a gateway key without URL"),
        (("--method", "gateway-key", "--name", "use", "--field", "base_url=https://x.example"),
         "sk-x-0123456789abcdef\n", "invalid", "a name that is a command"),
        (("--method", "gateway-key", "--name", "gw1", "--field", "base_url=https://x.example"),
         "sk-x-0123456789abcdef\n", "exists", "a name taken"),
        (("--method", "gateway-key", "--name", "p0", "--group", "proxy", "--field", "base_url=https://p.example",
          "--field", "models=proxy/main"), "sk-p0-0123456789abcdef\n", "invalid", "models that aren't a JSON list"),
        (("--method", "gateway-key", "--name", "p0", "--field", "base_url=https://p.example",
          "--field", 'model_picker={"options": [{"label": "x"}]}'), "sk-p0-0123456789abcdef\n", "invalid",
         "rows of the picker without a model"),
        (("--method", "long-lived-token", "--name", "x", "--field", 'models=["opus"]'),
         "sk-ant-oat01-0123456789abcdef\n", "invalid", "models of a long-lived token"),
        (("--method", "gateway-key", "--name", "x", "--field", "secret=sk-x"), "", "usage", "a secret as a field"),
        (("--method", "gateway-key", "--name", "x", "--field", "base_url=https://x.example"), "", "invalid",
         "no secret on stdin"),
        (("--method", "gateway-key", "--name", "x", "--group", "elsewhere", "--field", "base_url=https://x.example"),
         "sk-x-0123456789abcdef\n", "not-found", "a group it doesn't have"),
        (("--method", "api-key", "--name", "x", "--group", "proxy"), "sk-ant-api03-0123456789abcdefghij\n", "invalid",
         "an API key in proxy"),
        (("--method", "api-key", "--name", "x"), "sk-x-0123456789abcdef\n", "invalid", "an API key of another vendor"),
        (("--method", "api-key", "--name", "x"), "sk-ant-oat01-0123456789abcdefghij\n", "invalid",
         "a long-lived token as an API key"),
        (("--method", "api-key", "--name", "x"), "sk-ant-admin01-0123456789abcdefghij\n", "invalid",
         "an Admin API key, which can't call Claude"),
        (("--method", "gateway-key", "--name", "x", "--field", "base_url=https://x.example", "--field", "nope=1"),
         "sk-x-0123456789abcdef\n", "invalid", "a field it doesn't take")):
    status, answer = run(home, "add", *arguments, stdin=stdin)
    check(f"add, {name}: {code}", code_of(answer) == code and status == (2 if code == "usage" else 1)
          and valid(answer, "error"))
check("refused adds kept nothing", sorted(path.name for path in (home / ".claude-accounts").glob("key_*.json"))
      == ["key_gw1.json", "key_k1.json"])

# Switching.
status, answer = run(home, "use", "gw1")
env = env_of(home)
check("use a key: changed, active, as the schema says", status == 0 and valid(answer, "account-answer")
      and answer["changed"] and answer["account"]["active"] and answer["account"]["id"] == gw1["id"])
check("use a key: its entries in settings.json, the user's stay",
      env["ANTHROPIC_AUTH_TOKEN"] == GW1 and env["ANTHROPIC_DEFAULT_SONNET_MODEL"] == "own/sonnet"
      and env["ENABLE_TOOL_SEARCH"] == "true")
status, answer = run(home, "use", "gw1")
check("use it again: nothing changed", status == 0 and answer["changed"] is False)

# The groups: a mode switch both ways and back, as another program makes it, which writes the model names of proxy.
status, answer = run(home, "group")
check("group: own alone, the machine on it", status == 0 and valid(answer, "groups") and answer["active"] == "own"
      and [group["name"] for group in answer["groups"]] == ["own"])
before = (home / ".claude" / "settings.json").read_bytes()
status, answer = run(home, "group", "use", "proxy")
check("group use of a group without accounts: empty, nothing changed",
      status == 1 and code_of(answer) == "empty" and (home / ".claude" / "settings.json").read_bytes() == before)
P1, P2 = "sk-p1-0123456789abcdef", "sk-p2-fedcba9876543210"
SECRETS.update((P1, P2))
status, answer = run(home, "add", "--method", "gateway-key", "--name", "p1", "--group", "proxy", "--field",
                     "base_url=https://proxy.example", stdin=f"{P1}\n")
p1 = answer["account"]
check("add to proxy: in proxy, not switched", status == 0 and p1["group"] == "proxy" and not p1["active"]
      and env_of(home)["ANTHROPIC_AUTH_TOKEN"] == GW1)
status, answer = run(home, "group")
check("group: proxy too, once an account names it", [group["name"] for group in answer["groups"]] == ["own", "proxy"])
status, answer = run(home, "group", "use", "proxy")
env = env_of(home)
check("Lock: on p1, proxy active, as the schema says", status == 0 and valid(answer, "group-use") and answer["changed"]
      and answer["account"]["id"] == p1["id"] and answer["group"]["name"] == "proxy" and answer["group"]["active"])
check("Lock: p1's credential and URL", env["ANTHROPIC_AUTH_TOKEN"] == P1
      and env["ANTHROPIC_BASE_URL"] == "https://proxy.example")
check("Lock: the model name of own emptied, the user's entry kept",
      env["ANTHROPIC_DEFAULT_SONNET_MODEL"] == "" and env["ENABLE_TOOL_SEARCH"] == "true")
set_env(home, {"ANTHROPIC_DEFAULT_SONNET_MODEL": "proxy/sonnet", "ANTHROPIC_MODEL": "proxy/main"})
status, answer = run(home, "list")
check("list in proxy: the group proxy, p1 in use", answer["group"] == "proxy" and answer["active"] == p1["id"]
      and [account["id"] for account in answer["accounts"]] == [p1["id"]])
check("a key of proxy never takes the model names another program wrote",
      stored(home, "p1")["env"] == {"ANTHROPIC_AUTH_TOKEN": P1, "ANTHROPIC_BASE_URL": "https://proxy.example"})
check("list for people in proxy: says where your accounts went", re.search(
    r"The group own keeps \d+ accounts too: claude-switch group use own goes there", plain(home, "list")))
status, answer = run(home, "add", "--method", "gateway-key", "--name", "p2", "--group", "proxy", "--field",
                     "base_url=https://proxy.example", "--field", "auth=x-api-key", stdin=f"{P2}\n")
p2 = answer["account"]
status, answer = run(home, "use", "p2")
env = env_of(home)
check("a switch within proxy: p2's credential, sent as x-api-key, p1's gone",
      status == 0 and env["ANTHROPIC_API_KEY"] == P2 and env["ANTHROPIC_AUTH_TOKEN"] == "")
check("a switch within proxy: the model names stay as the other program wrote them",
      env["ANTHROPIC_DEFAULT_SONNET_MODEL"] == "proxy/sonnet" and env["ANTHROPIC_MODEL"] == "proxy/main")
check("a switch within proxy: no word of models a session keeps", "keeps it" not in run.last.stderr)
set_env(home, {"ANTHROPIC_DEFAULT_SONNET_MODEL": "", "ANTHROPIC_MODEL": ""})
status, answer = run(home, "group", "use", "own")
env = env_of(home)
check("Unlock: back on gw1, where the machine left own", status == 0 and answer["account"]["id"] == gw1["id"]
      and answer["group"]["name"] == "own")
check("Unlock: gw1's entries, its model name back, nothing of proxy",
      env["ANTHROPIC_AUTH_TOKEN"] == GW1 and env["ANTHROPIC_BASE_URL"] == "https://gw1.example"
      and env["ANTHROPIC_DEFAULT_SONNET_MODEL"] == "own/sonnet" and env["ANTHROPIC_API_KEY"] == ""
      and env.get("ANTHROPIC_MODEL", "") == "")
status, answer = run(home, "group", "use", "proxy")
env = env_of(home)
check("Lock again: back on p2, where the machine left proxy", answer["account"]["id"] == p2["id"]
      and env["ANTHROPIC_API_KEY"] == P2 and env["ANTHROPIC_DEFAULT_SONNET_MODEL"] == "")
check("gw1 kept its model name through all of it",
      stored(home, "gw1")["env"]["ANTHROPIC_DEFAULT_SONNET_MODEL"] == "own/sonnet")
status, answer = run(home, "group", "use", "proxy")
check("group use of the group the machine is on: nothing changed", status == 0 and answer["changed"] is False)

# A key another program writes while proxy is in use is kept in proxy, with what proxy owns of it.
U = "sk-unkept-0123456789abcd"
SECRETS.add(U)
set_env(home, {"ANTHROPIC_API_KEY": "", "ANTHROPIC_AUTH_TOKEN": U, "ANTHROPIC_BASE_URL": "https://proxy2.example",
               "ANTHROPIC_MODEL": "proxy/main"})
status, answer = run(home, "list")
adopted = by_detail(answer, "proxy2.example")
check("a key no account keeps, in proxy: kept in proxy, in use", len(adopted) == 1
      and adopted[0]["group"] == "proxy" and adopted[0]["active"])
check("...with its credential and URL only", json.loads(next(
    (home / ".claude-accounts").glob("key_proxy2.example*.json")).read_text())["env"]
      == {"ANTHROPIC_AUTH_TOKEN": U, "ANTHROPIC_BASE_URL": "https://proxy2.example"})
check("...and a note says so", any("no account kept" in note for note in answer["notes"]))

# Moving an account between the groups.
status, answer = run(home, "group", "move", a["id"], "proxy")
check("a claude.ai account goes to proxy: invalid", status == 1 and code_of(answer) == "invalid")
status, answer = run(home, "group", "move", "k1", "proxy")
check("an API key goes to proxy: invalid", status == 1 and code_of(answer) == "invalid")
status, answer = run(home, "group", "move", "gw1", "proxy")
check("a gateway key to proxy: moved, as the schema says", status == 0 and valid(answer, "account-answer")
      and answer["account"]["group"] == "proxy" and answer["changed"])
check("...without the model names proxy doesn't own", "ANTHROPIC_DEFAULT_SONNET_MODEL" not in stored(home, "gw1")["env"])
status, answer = run(home, "group", "move", "gw1", "own")
check("and back to own", status == 0 and answer["account"]["group"] == "own")
status, answer = run(home, "group", "move", "gw1", "own")
check("moved where it is: nothing changed", status == 0 and answer["changed"] is False)
status, answer = run(home, "group", "move", "gw1", "nowhere")
check("a group it doesn't have: not-found", status == 1 and code_of(answer) == "not-found")
# The kinds chosen in a group that has no setting yet.
bare = fresh("bare-group")
status, answer = run(bare, "order", "--group", "proxy", "--by-kind")
check("order --by-kind in a group without settings: kept", status == 0
      and (bare / ".claude-accounts" / ".groups" / "proxy" / ".auto-order").is_file())

# Deleting.
status, answer = run(home, "delete", adopted[0]["id"])
check("delete the account in use: active, nothing deleted", status == 1 and code_of(answer) == "active"
      and list((home / ".claude-accounts").glob("key_proxy2.example*.json")))
status, answer = run(home, "delete", "k1")
check("delete another: its id, gone", status == 0 and valid(answer, "delete") and answer["account"] == k1["id"]
      and not (home / ".claude-accounts" / "key_k1.json").exists())

# The order of a group: adding made one of its own, until the kinds are chosen.
status, answer = run(home, "order", "--group", "own")
check("accounts added: the group has an order of its own", answer["group"]["order"] == "own")
status, answer = run(home, "order", "--group", "own", "--by-kind")
check("order --by-kind without a kind: by kind, changed", answer["group"]["order"] == "kind" and answer["changed"])
status, answer = run(home, "order", "--group", "own", "--by-kind")
check("...a choice already kept: nothing changed", answer["changed"] is False)
status, answer = run(home, "order", "--group", "own")
own_ids = sorted((a["id"], b["id"], gw1["id"]))
check("order: the accounts of own, by kind, as the schema says", status == 0 and valid(answer, "order")
      and sorted(answer["accounts"]) == own_ids and answer["group"]["order"] == "kind" and answer["changed"] is False)
status, answer = run(home, "order", "--group", "own", b["id"], a["id"])
check("order NAME...: those first, an order of your own", answer["accounts"][:2] == [b["id"], a["id"]]
      and answer["group"]["order"] == "own" and answer["changed"])
status, answer = run(home, "order", "--group", "own", "--by-kind", "key", "max")
check("order --by-kind: by kind again, the keys first", answer["group"]["order"] == "kind" and answer["changed"]
      and answer["accounts"][0] == gw1["id"])
status, answer = run(home, "order", "--group", "own", p1["id"])
check("an account of another group in the order: invalid", status == 1 and code_of(answer) == "invalid")

# Rotation and the 5-hour limit, a group at a time.
status, answer = run(home, "auto", "on", "--group", "proxy")
check("auto on in proxy: said of proxy, as the schema says", status == 0 and valid(answer, "auto")
      and answer["group"]["name"] == "proxy" and answer["group"]["auto"] and answer["changed"])
check("auto on: the watch timer and the hook", "--user enable --now claude-switch-watch.timer"
      in (T / "systemctl.log").read_text() and "StopFailure" in json.dumps(json.loads(
          (home / ".claude" / "settings.json").read_text()).get("hooks", {})))
status, answer = run(home, "auto", "5-hour", "on", "--group", "proxy")
check("5-hour in proxy: counted", answer["group"]["five_hour"] and answer["group"]["name"] == "proxy")
status, answer = run(home, "auto", "on", "--group", "own")
(T / "systemctl.log").write_text("")
status, answer = run(home, "auto", "off", "--group", "own")
check("auto off in own while proxy rotates: the timer and the hook stay",
      not answer["group"]["auto"] and "disable" not in (T / "systemctl.log").read_text()
      and "StopFailure" in json.dumps(json.loads((home / ".claude" / "settings.json").read_text()).get("hooks", {})))
status, answer = run(home, "auto", "off", "--group", "proxy")
check("auto off in the last group: the timer and the hook go",
      "--user disable --now claude-switch-watch.timer" in (T / "systemctl.log").read_text()
      and "StopFailure" not in json.dumps(json.loads((home / ".claude" / "settings.json").read_text())))

# dev-ai's Use turns rotation off in the group of the account chosen itself, then switches, and shows the message of use
# as it is (dev-ai, 2026-12-16): with rotation off already, use says nothing of rotation and names no command, and auto
# off again changes nothing.
used = fresh("use-after-auto-off")
run(used, "auto", "on")
run(used, "auto", "off", "--group", "own")
status, answer = run(used, "auto", "off", "--group", "own")
check("auto off with rotation off already: nothing changed, as the schema says", lambda: status == 0
      and valid(answer, "auto") and answer["changed"] is False and not answer["group"]["auto"])
status, answer = run(used, "use", "b@example.com")
check("use with rotation off: switched, as the schema says, its message without a word of rotation or a command",
      lambda: status == 0 and valid(answer, "account-answer") and answer["changed"] and answer["account"]["active"]
      and "utomatic switching" not in answer["message"] and "claude-switch" not in answer["message"])
status, answer = run(used, "list")
check("...and rotation stays off in its group", lambda: status == 0
      and [group["auto"] for group in answer["groups"] if group["name"] == "own"] == [False])

# Renewing a key.
NEW = "sk-p1-renewed-0123456789wxyz"
SECRETS.add(NEW)
status, answer = run(home, "renew", "p1", stdin=f"{NEW}\n")
check("renew: the new secret kept, as the schema says", status == 0 and valid(answer, "account-answer")
      and stored(home, "p1")["env"]["ANTHROPIC_AUTH_TOKEN"] == NEW and answer["account"]["detail"].startswith("sk-…wxyz"))
status, answer = run(home, "renew", a["id"], stdin="x\n")
check("renew a claude.ai account: invalid, login start --renew signs it in", status == 1
      and code_of(answer) == "invalid" and "login start --renew" in answer["error"]["message"])

# A store another run holds.
# flock waits for sleep with the lock, which goes with flock: sleep has no copy of it.
holder = subprocess.Popen(["flock", "-o", str(home / ".claude-accounts" / ".lock"), "sleep", "60"])
time.sleep(0.5)
started = time.monotonic()
status, answer = run(home, "list", env={"CLAUDE_SWITCH_LOCK_WAIT": "1"})
check("a store another run holds: busy, exit 75, within the wait", status == 75 and code_of(answer) == "busy"
      and valid(answer, "error") and time.monotonic() - started < 15)
status, answer = run(home, "protocol", env={"CLAUDE_SWITCH_LOCK_WAIT": "1"})
check("protocol while it's held: answered", status == 0)
holder.kill()
holder.wait()

# A run stopped before it answers, here while add waits for its secret: internal, and exit 1 as any refusal.
stopped = subprocess.Popen([str(SCRIPT), "add", "--method", "gateway-key", "--name", "stopped", "--field",
                            "base_url=https://gw8.example", "--json"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, text=True, cwd="/", env={**BASE_ENV, "HOME": str(home)})
LOCK = str(home / ".claude-accounts" / ".lock")
gone(lambda: subprocess.run(["flock", "-n", LOCK, "true"]).returncode != 0)
stopped.terminate()
output, errors = stopped.communicate(timeout=60)
OUTPUTS.append(output + errors)
try:
    answer = json.loads(output) if output.count("\n") == 1 else None
except ValueError:
    answer = None
check("a run stopped before it answers: internal, exit 1, one answer", stopped.returncode == 1 and answer is not None
      and valid(answer, "error") and code_of(answer) == "internal"
      and not (home / ".claude-accounts" / "key_stopped.json").exists())

# Readings: a budget spent.
reading(home, "key_gw1", {"at": now, "source": "gateway", "error": None,
                          "budget": {"spend": 100.0, "max": 100.0, "resets": now + 86400000, "blocked": False}})
status, answer = run(home, "list", "--group", "own")
gw1 = next(account for account in answer["accounts"] if account["id"] == gw1["id"])
check("a spent budget: no room until it resets, the budget shown", not gw1["room"] and gw1["state"] == "no-room"
      and gw1["until"] == (now + 86400000) // 1000 and gw1["budget"] == {
          "spent": 100.0, "max": 100.0, "currency": "USD", "resets_at": (now + 86400000) // 1000, "increase": 0.0,
          "increase_ends_at": None})
# A temporary increase of the budget, which the gateway adds until it ends: max is what the key may spend now.
reading(home, "key_gw1", {"at": now, "source": "gateway", "error": None,
                          "budget": {"spend": 100.0, "max": 100.0, "resets": now + 86400000, "blocked": False,
                                     "increase": 50.0, "increaseEnds": now + 3600000}})
status, answer = run(home, "list", "--group", "own")
gw1 = next(account for account in answer["accounts"] if account["id"] == gw1["id"])
check("a temporary increase: room, max with the increase, and its end", status == 0 and valid(answer, "list")
      and gw1["room"] and gw1["state"] == "ok" and gw1["budget"] == {
          "spent": 100.0, "max": 150.0, "currency": "USD", "resets_at": (now + 86400000) // 1000, "increase": 50.0,
          "increase_ends_at": (now + 3600000) // 1000})
reading(home, "key_gw1", {"at": now, "source": "gateway", "error": None,
                          "budget": {"spend": 100.0, "max": 100.0, "resets": now + 86400000, "blocked": False,
                                     "increase": 50.0, "increaseEnds": now - 1000}})
status, answer = run(home, "list", "--group", "own")
gw1 = next(account for account in answer["accounts"] if account["id"] == gw1["id"])
check("a temporary increase that ended: the budget alone, no room", not gw1["room"] and gw1["budget"]["max"] == 100.0
      and gw1["budget"]["increase"] == 0.0 and gw1["budget"]["increase_ends_at"] is None)
status, answer = run(home, "list", "--all-groups")
check("list --all-groups: every account", status == 0 and valid(answer, "list")
      and {account["group"] for account in answer["accounts"]} == {"own", "proxy"} and len(answer["accounts"]) == 6)

# The sign-in login start leads.
FLOWS = home / ".claude-accounts" / ".flows"
status, answer = run(home, "login", "start", "--method", "claude-ai", "--name", "fresh",
                     env={"FAKE_LOGIN_EMAIL": "n@example.com"})
check("login start: the link, waiting for the code, as the schema says", status == 0 and valid(answer, "login")
      and answer["flow"]["state"] == "enter-code" and answer["changed"]
      and answer["flow"]["url"] == "https://claude.ai/oauth/authorize?code=true&client_id=c1&state=s1")
flow = answer["flow"]["id"]
check("login start: 15 minutes to sign in", abs(answer["flow"]["expires_at"] - (time.time() + 900)) < 60)
status, answer = run(home, "login", "start", "--method", "claude-ai")
check("a second sign-in meanwhile: in-progress", status == 1 and code_of(answer) == "in-progress")
# flock waits for sleep with the lock, which goes with flock: sleep has no copy of it.
holder = subprocess.Popen(["flock", "-o", str(home / ".claude-accounts" / ".lock"), "sleep", "60"])
time.sleep(0.5)
status, answer = run(home, "login", "state", flow, env={"CLAUDE_SWITCH_LOCK_WAIT": "1"})
check("login state while another run holds the store: answered", status == 0 and answer["flow"]["state"] == "enter-code")
holder.kill()
holder.wait()
status, answer = run(home, "login", "input", flow, stdin="bad-code#s1\n")
check("a wrong code: failed, in Claude Code's words", status == 0 and valid(answer, "login")
      and answer["flow"]["state"] == "failed" and "wasn't accepted" in answer["flow"]["words"])
check("the code is in no file of the store", gone(lambda: not any(
    b"bad-code" in path.read_bytes() for path in (home / ".claude-accounts").rglob("*") if path.is_file())))
check("no sign-in folder left", gone(lambda: not list((home / ".claude-accounts").glob(".signin.*"))))
status, answer = run(home, "login", "input", flow, stdin="good\n")
check("a code for a sign-in that ended: invalid", status == 1 and code_of(answer) == "invalid")
status, answer = run(home, "login", "start", "--method", "claude-ai", "--name", "fresh",
                     env={"FAKE_LOGIN_EMAIL": "n@example.com"})
flow = answer["flow"]["id"]
status, answer = run(home, "login", "input", flow, stdin="good-code#s1\n")
answer = wait_state(home, flow, ("done", "failed"))
check("a good code: done, as the schema says", valid(answer, "login") and answer["flow"]["state"] == "done"
      and re.fullmatch(r"[0-9a-f]{12}", answer["flow"]["account"] or ""))
kept = answer["flow"]["account"]
status, answer = run(home, "list", "--group", "own")
new = [account for account in answer["accounts"] if account["id"] == kept]
check("the account signed in: kept in own, named, not switched to", len(new) == 1 and new[0]["name"] == "fresh"
      and new[0]["detail"] == "n@example.com" and not new[0]["active"])
check("its id comes from its account and organization, the same when it comes back",
      kept == hashlib.sha256(b"acct-n/org-of-n\n").hexdigest()[:12])
check("its worker ended, its folder gone", gone(lambda: not workers(flow)
                                                and not list((home / ".claude-accounts").glob(".signin.*"))))
status, answer = run(home, "login", "start", "--renew", kept)
flow = answer["flow"]["id"]
check("login start --renew: the sign-in asks for its email", status == 0 and answer["flow"]["state"] == "enter-code"
      and "auth login --email n@example.com" in (T / "claude.log").read_text())
status, answer = run(home, "login", "cancel", flow)
check("login cancel: cancelled, as the schema says", status == 0 and valid(answer, "login")
      and answer["flow"]["state"] == "cancelled" and answer["changed"])
check("login cancel: its worker and Claude Code's sign-in end", gone(lambda: not workers(flow)))
status, answer = run(home, "login", "cancel", flow)
check("cancel again: nothing changed", status == 0 and answer["changed"] is False)
status, answer = run(home, "login", "start", "--method", "claude-ai", env={"CLAUDE_SWITCH_SIGNIN_TIMEOUT": "2"})
flow = answer["flow"]["id"]
answer = wait_state(home, flow, ("expired",), seconds=15)
check("a sign-in past its time: expired", answer and answer["flow"]["state"] == "expired")
check("an expired sign-in: its worker ended", gone(lambda: not workers(flow)))
# An account signed in for the first time goes to the end of the order, one signed in again stays where it is.
signed = fresh("signed")


def sign_in(*arguments, email):
    flow = run(signed, "login", "start", *arguments, env={"FAKE_LOGIN_EMAIL": email})[1]["flow"]["id"]
    run(signed, "login", "input", flow, stdin="good-code#s1\n")
    return wait_state(signed, flow, ("done", "failed"))["flow"]["account"]


newest = sign_in("--method", "claude-ai", email="0@example.com")
status, answer = run(signed, "order")
check("signed in for the first time: last, in an order of the group, whatever its file name",
      answer["group"]["order"] == "own" and len(answer["accounts"]) == 3 and answer["accounts"][-1] == newest)


# The accounts of signed, in their order: the stand-in's sign-in gives an account another id than fresh wrote.
def emails():
    return [account["detail"] for account in run(signed, "list")[1]["accounts"]]


before = emails()
sign_in("--renew", answer["accounts"][0], email=before[0])
check("signed in again: it stays where it is", emails() == before)

status, answer = run(home, "login", "state", "0123456789abcdef")
check("a sign-in it doesn't have: not-found", status == 1 and code_of(answer) == "not-found")
status, answer = run(home, "login", "start", "--method", "long-lived-token")
check("a sign-in of a method without one: not-found", status == 1 and code_of(answer) == "not-found")
status, answer = run(home, "login", "start", "--renew", "gw1")
check("login start --renew of a key: invalid", status == 1 and code_of(answer) == "invalid")

# A refresh, with nothing to do, then with an account signed out, which another program learns from a note.
home = fresh("refresh")
status, answer = run(home, "refresh")
check("refresh with nothing to do: nothing changed", status == 0 and valid(answer, "envelope")
      and answer["changed"] is False)
b_file = home / ".claude-accounts" / "b@example.com_org-of-b.json"
b_file.write_text(json.dumps({**json.loads(b_file.read_text()), "dead": "01/12/2026"}))
status, answer = run(home, "refresh")
check("refresh with an account signed out: done, a note says so", status == 0 and answer["ok"]
      and any("signed out" in note for note in answer["notes"]))
status, answer = run(home, "list")
check("list: the account signed out has no room", [(account["state"], account["room"]) for account in
                                                  answer["accounts"] if account["detail"] == "b@example.com"]
      == [("signed-out", False)])
status, answer = run(home, "use", "b@example.com")
check("use an account signed out: signed-out", status == 1 and code_of(answer) == "signed-out")

# A store of an earlier version, with a token another program wrote in settings.json and an account named like a
# command that came since: the first run gives ids, renames, and keeps the token in own.
home = fresh("upgrade")
(home / ".claude-accounts" / "key_use.json").write_text(json.dumps({"kind": "key", "name": "use", "env": {
    "ANTHROPIC_AUTH_TOKEN": "sk-old-0123456789abcd", "ANTHROPIC_BASE_URL": "https://old.example"}}))
PX = "sk-proxy-0123456789abcd"
SECRETS.update(("sk-old-0123456789abcd", PX))
set_env(home, {"ANTHROPIC_AUTH_TOKEN": PX, "ANTHROPIC_BASE_URL": "https://llm-proxy.example",
               "ANTHROPIC_DEFAULT_SONNET_MODEL": "proxy/sonnet"})
status, answer = run(home, "list", "--all-groups")
check("an earlier store: every account gets an id", status == 0 and valid(answer, "list")
      and all(re.fullmatch(r"[0-9a-f]{12}", account["id"]) for account in answer["accounts"])
      and re.fullmatch(r"[0-9a-f]{12}", stored(home, "use").get("id", "")))
check("an account named like a command: renamed, and said", "use 2" in [account["name"] for account in answer["accounts"]]
      and any("command of claude-switch" in note for note in answer["notes"]))
adopted = by_detail(answer, "llm-proxy.example")
check("the token another program wrote: kept in own, in use", len(adopted) == 1 and adopted[0]["group"] == "own"
      and adopted[0]["active"])
mine = adopted[0] if adopted else {}
MINE = next((home / ".claude-accounts").glob("key_llm-proxy.example*.json"))


def account_of(answer, ident):
    return next((account for account in (answer or {}).get("accounts", []) if account["id"] == ident), {})


# A key is kept once in each group: the same key goes to proxy as an account of its own, and own keeps its copy.
status, answer = run(home, "add", "--method", "gateway-key", "--name", "proxy-1", "--group", "proxy", "--field",
                     "base_url=https://llm-proxy.example", stdin=f"{PX}\n")
copy = (answer or {}).get("account") or {}
check("the same key added to proxy: an account of proxy, with an id of its own, not in use", lambda: status == 0
      and valid(answer, "account-answer") and copy["group"] == "proxy" and copy["id"] != mine["id"] and not copy["active"])
check("...and own's copy stays as it was, with its model name", lambda: json.loads(MINE.read_text())["env"] == {
    "ANTHROPIC_AUTH_TOKEN": PX, "ANTHROPIC_BASE_URL": "https://llm-proxy.example",
    "ANTHROPIC_DEFAULT_SONNET_MODEL": "proxy/sonnet"})
status, answer = run(home, "add", "--method", "gateway-key", "--name", "proxy-2", "--group", "proxy", "--field",
                     "base_url=https://llm-proxy.example", stdin=f"{PX}\n")
check("the same key to proxy again: exists, naming proxy's copy", lambda: status == 1 and code_of(answer) == "exists"
      and answer["error"]["account"] == copy.get("id"))
status, answer = run(home, "add", "--method", "gateway-key", "--name", "own-2", "--field",
                     "base_url=https://llm-proxy.example", stdin=f"{PX}\n")
check("the same key to own again: exists, naming own's copy", lambda: status == 1 and code_of(answer) == "exists"
      and answer["error"]["account"] == mine.get("id"))
status, answer = run(home, "group", "move", mine.get("id", "none"), "proxy")
check("own's copy moved to proxy, which keeps the key: exists, naming proxy's copy, nothing moved", lambda: status == 1
      and code_of(answer) == "exists" and answer["error"]["account"] == copy.get("id")
      and "group" not in json.loads(MINE.read_text()))

# Lock: the machine goes to proxy's copy, then the other program writes its model names.
status, answer = run(home, "group", "use", "proxy")
check("Lock: on proxy's copy, proxy active", lambda: status == 0 and answer["account"]["id"] == copy.get("id")
      and answer["group"]["active"] and env_of(home)["ANTHROPIC_AUTH_TOKEN"] == PX
      and (home / ".claude-accounts" / ".group").read_text().strip() == "proxy")
check("Lock: the model name of own's copy emptied", lambda: env_of(home).get("ANTHROPIC_DEFAULT_SONNET_MODEL") == "")
set_env(home, {"ANTHROPIC_DEFAULT_SONNET_MODEL": "lock/sonnet"})
status, answer = run(home, "list", "--all-groups")
check("list: proxy's copy in use, own's not, and own's may be deleted", lambda: status == 0
      and answer["active"] == copy.get("id") and account_of(answer, copy.get("id")).get("active")
      and not account_of(answer, mine["id"]).get("active") and account_of(answer, mine["id"]).get("removable"))
check("own's copy never takes the model name written for proxy, nor proxy's copy", lambda:
      json.loads(MINE.read_text())["env"]["ANTHROPIC_DEFAULT_SONNET_MODEL"] == "proxy/sonnet"
      and "ANTHROPIC_DEFAULT_SONNET_MODEL" not in stored(home, "proxy-1")["env"])

# Unlock: the other program empties its model names, and own comes back as it was.
set_env(home, {"ANTHROPIC_DEFAULT_SONNET_MODEL": ""})
status, answer = run(home, "group", "use", "own")
check("Unlock: back on own's copy, with its model name", lambda: status == 0 and answer["account"]["id"] == mine["id"]
      and env_of(home)["ANTHROPIC_AUTH_TOKEN"] == PX and env_of(home)["ANTHROPIC_DEFAULT_SONNET_MODEL"] == "proxy/sonnet")
set_env(home, {"ANTHROPIC_DEFAULT_OPUS_MODEL": "mine/opus"})
status, answer = run(home, "list", "--all-groups")
check("a model name changed by hand in own: saved to own's copy alone", lambda:
      json.loads(MINE.read_text())["env"].get("ANTHROPIC_DEFAULT_OPUS_MODEL") == "mine/opus"
      and "ANTHROPIC_DEFAULT_OPUS_MODEL" not in stored(home, "proxy-1")["env"])


def waiting(process):
    """True once PROCESS waits for the store: its flock runs."""
    for entry in pathlib.Path("/proc").iterdir():
        try:
            parent = int((entry / "stat").read_text().rpartition(")")[2].split()[1])
            if parent == process.pid and (entry / "cmdline").read_bytes().startswith(b"flock\0"):
                return True
        except (OSError, ValueError, IndexError):
            pass
    return False


# A run that waits for the store while another run takes the machine to proxy goes on in proxy: what it saves is
# proxy's copy's, never own's.
LOCK = str(home / ".claude-accounts" / ".lock")
holder = subprocess.Popen(["flock", "-o", LOCK, "sleep", "60"])
gone(lambda: subprocess.run(["flock", "-n", LOCK, "true"]).returncode != 0)
waiter = subprocess.Popen([str(SCRIPT), "list", "--json"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                          cwd="/", env={**BASE_ENV, "HOME": str(home)})
check("a run that waits for the store: its flock runs", gone(lambda: waiting(waiter)))
# What group use proxy and the other program wrote meanwhile.
(home / ".claude-accounts" / ".group").write_text("proxy\n")
set_env(home, {"ANTHROPIC_DEFAULT_SONNET_MODEL": "lock/sonnet", "ANTHROPIC_DEFAULT_OPUS_MODEL": ""})
holder.kill()
holder.wait()
output, errors = waiter.communicate(timeout=60)
OUTPUTS.append(output + errors)
check("...it saves nothing of proxy's into own's copy", lambda: waiter.returncode == 0
      and json.loads(MINE.read_text())["env"].get("ANTHROPIC_DEFAULT_SONNET_MODEL") == "proxy/sonnet"
      and json.loads(MINE.read_text())["env"].get("ANTHROPIC_DEFAULT_OPUS_MODEL") == "mine/opus"
      and json.loads(output)["active"] == copy.get("id"))
set_env(home, {"ANTHROPIC_DEFAULT_SONNET_MODEL": ""})
status, answer = run(home, "group", "use", "own")
check("and own comes back with its model names", lambda: status == 0 and answer["account"]["id"] == mine["id"]
      and env_of(home)["ANTHROPIC_DEFAULT_SONNET_MODEL"] == "proxy/sonnet"
      and env_of(home)["ANTHROPIC_DEFAULT_OPUS_MODEL"] == "mine/opus")

# A new key at the gateway: each copy renewed.
PX2 = "sk-proxy-new-0123456789ab"
SECRETS.add(PX2)
status, answer = run(home, "renew", copy.get("id", "none"), stdin=f"{PX2}\n")
check("renew proxy's copy: its new key, the key in use left as it is", lambda: status == 0
      and stored(home, "proxy-1")["env"]["ANTHROPIC_AUTH_TOKEN"] == PX2 and env_of(home)["ANTHROPIC_AUTH_TOKEN"] == PX)
status, answer = run(home, "renew", mine.get("id", "none"), stdin=f"{PX2}\n")
check("renew own's copy, the one in use: its new key, in settings.json too", lambda: status == 0
      and json.loads(MINE.read_text())["env"]["ANTHROPIC_AUTH_TOKEN"] == PX2 and env_of(home)["ANTHROPIC_AUTH_TOKEN"] == PX2)

# Deleting one copy leaves the other.
status, answer = run(home, "delete", copy.get("id", "none"))
check("delete proxy's copy: gone, own's stays in use, settings.json as it was", lambda: status == 0
      and not (home / ".claude-accounts" / "key_proxy-1.json").exists() and MINE.exists()
      and env_of(home)["ANTHROPIC_AUTH_TOKEN"] == PX2 and env_of(home)["ANTHROPIC_DEFAULT_OPUS_MODEL"] == "mine/opus")

# A key the group the machine is on doesn't keep is kept there, though the other group keeps it.
OTHER = "sk-proxy-other-0123456789"
SECRETS.add(OTHER)
run(home, "add", "--method", "gateway-key", "--name", "proxy-3", "--group", "proxy", "--field",
    "base_url=https://other.example", stdin=f"{OTHER}\n")
status, answer = run(home, "group", "use", "proxy")
set_env(home, {"ANTHROPIC_AUTH_TOKEN": PX2, "ANTHROPIC_BASE_URL": "https://llm-proxy.example"})
status, answer = run(home, "list", "--all-groups")
kept = [account for account in by_detail(answer or {"accounts": []}, "llm-proxy.example") if account["group"] == "proxy"]
check("a key own alone keeps, written while proxy is in use: kept in proxy too, in use", lambda: status == 0
      and len(kept) == 1 and kept[0]["active"] and kept[0]["id"] != mine["id"]
      and not account_of(answer, mine["id"]).get("active"))

# The key in use, moved out of the group the machine is on: that group keeps it again, and says so.
run(home, "use", "proxy-3")
status, answer = run(home, "group", "move", "proxy-3", "own")
check("the key in use moved to own: moved", lambda: status == 0 and answer["account"]["group"] == "own")
notes = (answer or {}).get("notes", [])
status, answer = run(home, "list", "--all-groups")
again = [account for account in by_detail(answer or {"accounts": []}, "other.example") if account["group"] == "proxy"]
check("...and proxy, which the machine is on, keeps it again, in use, as a note of the move says", lambda:
      len(again) == 1 and again[0]["active"] and any("keeps it as" in note for note in notes))

# Another program that comes once the machine is back in own: the key it keeps in proxy goes to own too, with its
# model names.
home = fresh("both")
KEY = "sk-both-0123456789abcd"
SECRETS.add(KEY)
status, answer = run(home, "add", "--method", "gateway-key", "--name", "llm-proxy", "--group", "proxy", "--field",
                     "base_url=https://both.example", stdin=f"{KEY}\n")
status, answer = run(home, "add", "--method", "gateway-key", "--name", "llm-proxy-own", "--field",
                     "base_url=https://both.example", "--field", "default_sonnet_model=both/sonnet", "--field",
                     "model=both/main", stdin=f"{KEY}\n")
check("the key proxy keeps, added to own with model names: an account of own with them", lambda: status == 0
      and answer["account"]["group"] == "own" and stored(home, "llm-proxy-own")["env"] == {
          "ANTHROPIC_AUTH_TOKEN": KEY, "ANTHROPIC_BASE_URL": "https://both.example",
          "ANTHROPIC_DEFAULT_SONNET_MODEL": "both/sonnet", "ANTHROPIC_MODEL": "both/main"}
      and stored(home, "llm-proxy")["env"] == {"ANTHROPIC_AUTH_TOKEN": KEY, "ANTHROPIC_BASE_URL": "https://both.example"})
status, answer = run(home, "use", "llm-proxy-own")
check("rotation in own can go to it: on it, with its model names, in own", lambda: status == 0
      and answer["account"]["group"] == "own" and env_of(home)["ANTHROPIC_MODEL"] == "both/main"
      and not (home / ".claude-accounts" / ".group").exists())

# A long-lived token is own's alone: one written while proxy is in use is kept in own.
run(home, "group", "use", "proxy")
TOKEN = "sk-ant-oat01-written-0123456789"
SECRETS.add(TOKEN)
set_env(home, {"ANTHROPIC_AUTH_TOKEN": "", "ANTHROPIC_BASE_URL": "", "CLAUDE_CODE_OAUTH_TOKEN": TOKEN})
status, answer = run(home, "list", "--all-groups")
tokens = [account for account in (answer or {}).get("accounts", []) if account["kind"] == "long-lived-token"]
check("a long-lived token written while proxy is in use: kept in own, the key in use", lambda: status == 0
      and len(tokens) == 1 and tokens[0]["group"] == "own" and tokens[0]["active"])

# Claude Code signed in with a long-lived token in .credentials.json: no refresh token, no account of claude.ai in
# .claude.json. claude-switch keeps it as a long-lived token, the account in use, and a switch never loses it.
home = fresh("token-login")
LIVE = "sk-ant-oat01-signed-in-0123456789"
SECRETS.add(LIVE)
CREDENTIALS = home / ".claude" / ".credentials.json"
CREDENTIALS.write_text(json.dumps({"claudeAiOauth": {"accessToken": LIVE, "refreshToken": None, "expiresAt": FAR,
                                                     "scopes": ["user:inference"], "subscriptionType": None}}))
(home / ".claude.json").write_text(json.dumps({"hasCompletedOnboarding": True}))
status, answer = run(home, "list")
tokens = [account for account in (answer or {}).get("accounts", []) if account["kind"] == "long-lived-token"]
check("signed in with a long-lived token: kept as one, the account in use", lambda: status == 0 and len(tokens) == 1
      and tokens[0]["active"] and answer["active"] == tokens[0]["id"])
check("...valid a year from the moment it's kept", lambda: a_year_ahead(valid_until(tokens[0])))
check("...and a note says so", lambda: any(".credentials.json held a long-lived token" in note for note in answer["notes"]))
status, answer = run(home, "refresh")
check("a refresh leaves it: nothing signed out", lambda: status == 0 and not any("signed out" in note
                                                                                 for note in answer["notes"]))
status, answer = run(home, "use", "b@example.com")
status2, listed = run(home, "list")
check("a switch to a claude.ai account: done, the token still kept, once", lambda: status == 0
      and json.loads(CREDENTIALS.read_text())["claudeAiOauth"]["accessToken"] == "B-access"
      and [account["id"] for account in listed["accounts"] if account["kind"] == "long-lived-token"] == [tokens[0]["id"]])
status, answer = run(home, "use", tokens[0]["id"] if tokens else "none")
login = json.loads(CREDENTIALS.read_text()).get("claudeAiOauth") or {}
check("back on the token: the login of .credentials.json again, as it came, and never in settings.json", lambda:
      status == 0 and answer["account"]["active"] and login.get("accessToken") == LIVE and login.get("refreshToken", 0) is None
      and login.get("scopes") == ["user:inference"] and login.get("expiresAt", 0) > (time.time() + 364 * 86400) * 1000
      and env_of(home).get("CLAUDE_CODE_OAUTH_TOKEN", "") == "")

# The same token, with the account of claude.ai another login left in .claude.json: still a token, never that account's
# login.
home = fresh("token-over-an-account")
(home / ".claude" / ".credentials.json").write_text(json.dumps({"claudeAiOauth": {
    "accessToken": LIVE, "refreshToken": None, "expiresAt": FAR, "scopes": ["user:inference"]}}))
status, answer = run(home, "list")
check("a token where .claude.json names an account: kept as a token, the account's file never takes it", lambda:
      status == 0 and not list((home / ".claude-accounts").glob("a@example.com_*.json"))
      and [account["kind"] for account in answer["accounts"] if account["active"]] == ["long-lived-token"])

# A key another program adds to the person's own group as a fallback, --last: it ranks after the person's accounts,
# whatever the kinds, so rotation goes there only once they have no room, and the machine stays where it is at the add.
home = fresh("last")
run(home, "auto", "on")
FALLBACK = "sk-fallback-0123456789"
SECRETS.add(FALLBACK)
status, answer = run(home, "protocol")
check("the protocol says an account can be added last", lambda: "last" in answer["capabilities"])
check("the protocol says watch takes --open", lambda: "watch-open" in answer["capabilities"])
status, answer = run(home, "add", "--method", "gateway-key", "--name", "proxy-copy", "--group", "own", "--last",
                     "--field", "base_url=https://proxy.example", stdin=FALLBACK + "\n")
status2, listed = run(home, "list")
ranked = [(account.get("kind"), account.get("active"), account.get("last")) for account in (listed or {}).get("accounts", [])]
check("a key added --last with rotation on: kept, last, the machine still on its account", lambda: status == 0
      and answer["account"]["last"] is True and ranked == [("claude-ai", True, False), ("claude-ai", False, False),
                                                          ("gateway-key", False, True)]
      and "ANTHROPIC_AUTH_TOKEN" not in env_of(home))
# Several fallbacks stand among themselves in the order they were added, whatever their file names, one kept before
# that was written down first. They make no order, and one another add makes names them, the new one behind them.
SECOND = "sk-fallback-second-0123456789"
PERSONS = "sk-ant-api03-persons-0123456789abcdefghij"
SECRETS.update((SECOND, PERSONS))
status, answer = run(home, "add", "--method", "gateway-key", "--name", "aaa-copy", "--last",
                     "--field", "base_url=https://proxy.example", stdin=SECOND + "\n")
store = home / ".claude-accounts"
check("add --last: when it was added, in milliseconds",
      lambda: abs(stored(home, "aaa-copy")["added_at"] - time.time() * 1000) < 60000)
(store / "key_zzz-old.json").write_text(json.dumps({"kind": "key", "name": "zzz-old", "id": "0" * 11 + "1",
    "last": True, "env": {"ANTHROPIC_AUTH_TOKEN": "sk-old", "ANTHROPIC_BASE_URL": "https://old.example"}}))


def marked_ones():
    return [account["name"] for account in run(home, "list")[1]["accounts"] if account["last"]]


check("fallbacks: in the order they were added, one from before first",
      lambda: marked_ones() == ["zzz-old", "proxy-copy", "aaa-copy"])
check("add --last fixes no order", lambda: not (store / ".order").exists())
status, answer = run(home, "add", "--method", "api-key", "--name", "persons", stdin=PERSONS + "\n")
ordered = (store / ".order").read_text().split() if (store / ".order").exists() else []
check("an order another add makes names every account, the new one behind the fallbacks", lambda: len(ordered) == 6
      and ordered[2:] == ["key_zzz-old.json", "key_proxy-copy.json", "key_aaa-copy.json", "key_persons.json"])
check("...said by add: the group has an order, the new account last", lambda: status == 0
      and answer["account"]["position"] == 6 and run(home, "order")[1]["group"]["order"] == "own"
      and marked_ones() == ["zzz-old", "proxy-copy", "aaa-copy"])
status, answer = run(home, "order", ((listed or {}).get("accounts") or [{}])[-1].get("id", "none"))
status2, listed = run(home, "list")
check("...named first in an order of the person's own, it goes there", lambda: status == 0
      and listed["accounts"][0]["name"] == "proxy-copy" and listed["accounts"][0]["position"] == 1)

# A long-lived token as the backup of a claude.ai account, the same subscription: add --backup-of, backup ID --of ID or
# --none, list gives backup_of.
home = fresh("backup")
BACKUP = "sk-ant-oat01-backup-0123456789"
SECRETS.add(BACKUP)
status, answer = run(home, "protocol")
check("the protocol says a long-lived token can back up an account", lambda: "backup" in answer["capabilities"])
status, listed = run(home, "list")
ids = {account.get("detail"): account.get("id") for account in (listed or {}).get("accounts", [])}
status, answer = run(home, "add", "--method", "long-lived-token", "--name", "max-token", "--backup-of",
                     ids.get("a@example.com") or "none", stdin=BACKUP + "\n")
check("add --backup-of: kept as the backup of that account", lambda: status == 0
      and answer["account"]["backup_of"] == ids["a@example.com"] and valid(answer, "account-answer"))
check("add of a long-lived token: its answer says until when it's valid, a year from that moment",
      lambda: status == 0 and a_year_ahead(valid_until(answer["account"])))
token_id = ((answer or {}).get("account") or {}).get("id") or "none"
status, answer = run(home, "backup", token_id, "--of", ids.get("b@example.com") or "none")
check("backup --of: backs up that account now", lambda: status == 0 and answer["account"]["backup_of"] == ids["b@example.com"]
      and answer["changed"] is True)
status, answer = run(home, "backup", token_id, "--of", ids.get("b@example.com") or "none")
check("backup --of the account it backs up already: nothing changed", lambda: status == 0
      and answer["changed"] is False and answer["account"]["backup_of"] == ids["b@example.com"])
status, answer = run(home, "backup", token_id, "--none")
check("backup --none: backs up no account", lambda: status == 0 and answer["account"]["backup_of"] is None
      and answer["changed"] is True)
status, answer = run(home, "backup", token_id, "--none")
check("backup --none of a token that backs up none: nothing changed", lambda: status == 0 and answer["changed"] is False)
status, answer = run(home, "backup", ids.get("b@example.com") or "none", "--of", ids.get("a@example.com") or "none")
check("backup with a claude.ai account: refused, only a long-lived token backs up", lambda: status == 1
      and code_of(answer) == "invalid")
status, answer = run(home, "backup", token_id, "--of", token_id)
check("backup of a long-lived token: refused, it backs up a claude.ai account", lambda: status == 1
      and code_of(answer) == "invalid")
status, answer = run(home, "backup", token_id)
check("backup with neither --of nor --none: usage", lambda: status == 2 and code_of(answer) == "usage")
status, answer = run(home, "add", "--method", "gateway-key", "--name", "gk", "--field", "base_url=https://g.example",
                     "--backup-of", ids.get("a@example.com") or "none", stdin="sk-g-0123456789\n")
check("add --backup-of with a gateway key: refused", lambda: status == 1 and code_of(answer) == "invalid"
      and not list((home / ".claude-accounts").glob("key_gk.json")))

# Until when a long-lived token is valid, a fact of list: a year from the moment it's kept, the year claude setup-token
# gives one, since nothing reads the date from the token. A token an older claude-switch kept gets a year from the last
# change of its file, the latest that day can be.
status, listed = run(home, "list")
kept_token = next((account for account in (listed or {}).get("accounts", []) if account["id"] == token_id), None)
check("a long-lived token: valid a year from the moment it was kept, a fact of list", lambda: status == 0
      and a_year_ahead(valid_until(kept_token)) and valid(listed, "list"))
TOKEN_FILE = home / ".claude-accounts" / "key_max-token.json"
TOKEN_FILE.write_text(json.dumps({**json.loads(TOKEN_FILE.read_text()), "valid_until": 1000}))
RENEWED = "sk-ant-oat01-renewed-0123456789"
SECRETS.add(RENEWED)
status, answer = run(home, "renew", token_id, stdin=RENEWED + "\n")
check("renew of a long-lived token: valid a year from the new one", lambda: status == 0
      and a_year_ahead(valid_until(answer["account"])))
OLD = "sk-ant-oat01-kept-before-0123456789"
SECRETS.add(OLD)
OLD_FILE = home / ".claude-accounts" / "key_before.json"
OLD_FILE.write_text(json.dumps({"kind": "key", "name": "before", "env": {"CLAUDE_CODE_OAUTH_TOKEN": OLD}}))
OLD_FILE.chmod(0o600)
OLD_CHANGED = int(time.time()) - 3 * 86400
os.utime(OLD_FILE, (OLD_CHANGED, OLD_CHANGED))
status, listed = run(home, "list")
check("a long-lived token an older claude-switch kept: valid a year from the last change of its file",
      lambda: status == 0 and valid(listed, "list") and [
          valid_until(account) for account in listed["accounts"] if account["name"] == "before"]
      == [OLD_CHANGED + 365 * 86400])

# The account signed in again: the machine leaves the token that backs it up for it, rotation on or off. The token
# stood in for it, and the login of claude.ai is the one Remote Control and the connectors of claude.ai take. A token
# that backs up no account stays where it's put.
status, answer = run(home, "login", "start", "--method", "claude-ai", "--name", "maxed",
                     env={"FAKE_LOGIN_EMAIL": "m@example.com"})
flow = (answer or {}).get("flow", {}).get("id", "none")
run(home, "login", "input", flow, stdin="good-code#s1\n")
answer = wait_state(home, flow, ("done", "failed"))
maxed = ((answer or {}).get("flow") or {}).get("account") or "none"
run(home, "backup", token_id, "--of", maxed)
status, answer = run(home, "use", token_id)
check("on the token, which backs up maxed", lambda: status == 0 and answer["account"]["active"])


def sign_in_again(account):
    """The sign-in again of ACCOUNT, as another program leads it, and the list after."""
    status, answer = run(home, "login", "start", "--renew", account)
    flow = (answer or {}).get("flow", {}).get("id", "none")
    run(home, "login", "input", flow, stdin="good-code#s1\n")
    answer = wait_state(home, flow, ("done", "failed"))
    return answer, run(home, "list")[1]


answer, listed = sign_in_again(maxed)
check("its account signed in again, rotation off: the machine leaves the token for it", lambda:
      answer["flow"]["state"] == "done" and listed["active"] == maxed)
run(home, "backup", token_id, "--none")
run(home, "use", token_id)
answer, listed = sign_in_again(maxed)
check("a token that backs up no account: the machine stays on it", lambda:
      answer["flow"]["state"] == "done" and listed["active"] == token_id)


# The sign-in of the account in use ended: Claude Code empties both tokens, and ~/.claude.json goes on naming the account.
def sign_in_ends():
    path = home / ".claude" / ".credentials.json"
    login = json.loads(path.read_text())
    login["claudeAiOauth"].update(accessToken="", refreshToken="", expiresAt=0)
    path.write_text(json.dumps(login))


def token_in_place():
    return json.loads((home / ".claude" / ".credentials.json").read_text())["claudeAiOauth"]["accessToken"]


run(home, "use", maxed)
sign_in_ends()
status, listed = run(home, "list")
check("the sign-in of the account in use ended: still the one in use, signed out", lambda: status == 0
      and listed["active"] == maxed and valid(listed, "list")
      and [account["state"] for account in listed["accounts"] if account["id"] == maxed] == ["signed-out"])
answer, listed = sign_in_again(maxed)
check("signed in again, rotation off: its new login is the one in use at once", lambda:
      answer["flow"]["state"] == "done" and token_in_place() and listed["active"] == maxed
      and [account["state"] for account in listed["accounts"] if account["id"] == maxed] != ["signed-out"])
run(home, "use", token_id)


# A link the token's first reading took away, the token made by another claude.ai account than the one it backed up:
# list says it until the token is linked again or set to back up none, with that account's name now, else the one it
# had then, and since when (dev-ai, 2026-12-10).
def dropped(of, name, at):
    """The link of the token taken away, as the switch keeps it."""
    TOKEN_FILE.write_text(json.dumps({**json.loads(TOKEN_FILE.read_text()),
                                      "backup_dropped": {"of": of, "name": name, "at": at}}))


def dropped_of(listed, ident):
    return next((account.get("backup_dropped", "none") for account in (listed or {}).get("accounts", [])
                 if account["id"] == ident), "none")


DROPPED_AT = int(time.time() * 1000) - 86400000
dropped(maxed, "then", DROPPED_AT)
status, listed = run(home, "list")
check("a link taken away: list says the account it was, by its name now, and since when", lambda: status == 0
      and dropped_of(listed, token_id) == {"of": maxed, "name": "maxed", "at": DROPPED_AT // 1000}
      and valid(listed, "list"))
check("...and nothing of the other accounts", lambda: [
    account["name"] for account in listed["accounts"] if account.get("backup_dropped", "none") is not None] == ["max-token"])
dropped("0123456789ab", "gone@example.com", DROPPED_AT)
status, listed = run(home, "list")
check("...of an account deleted since: the name it had then", lambda: status == 0
      and dropped_of(listed, token_id)["name"] == "gone@example.com")
status, answer = run(home, "backup", token_id, "--none")
check("backup --none of that token: it backs up none, and list says nothing more of the link", lambda: status == 0
      and answer["changed"] is True and answer["account"]["backup_dropped"] is None and valid(answer, "account-answer"))
status, answer = run(home, "backup", token_id, "--none")
check("...asked again: nothing changed", lambda: status == 0 and answer["changed"] is False)
dropped(maxed, "maxed", DROPPED_AT)
status, answer = run(home, "backup", token_id, "--of", maxed)
check("backup --of: linked again, list says nothing more of the link taken away", lambda: status == 0
      and answer["account"]["backup_of"] == maxed and answer["account"]["backup_dropped"] is None)
run(home, "backup", token_id, "--none")
run(home, "use", maxed)
status, answer = run(home, "delete", maxed)
check("delete the account in use: active", lambda: status == 1 and code_of(answer) == "active")
sign_in_ends()
status, answer = run(home, "delete", maxed)
check("...once its sign-in ended: its id, gone", lambda: status == 0 and answer["account"] == maxed
      and maxed not in [account["id"] for account in run(home, "list")[1]["accounts"]])

# The values a person set by hand on a claude.ai account, of the entries a key carries: a switch to a key keeps them, a
# switch back from the keys puts them back, and an entry they never had stays unset.
home = fresh("own-values")
set_env(home, {"ANTHROPIC_MODEL": "mine/main", "ANTHROPIC_DEFAULT_SONNET_MODEL": "mine/sonnet"})
OWN_KEY = "sk-own-values-0123456789"
SECRETS.add(OWN_KEY)
run(home, "add", "--method", "gateway-key", "--name", "copy", "--field", "base_url=https://copy.example", "--field",
    "default_sonnet_model=proxy/sonnet", stdin=f"{OWN_KEY}\n")
run(home, "add", "--method", "gateway-key", "--name", "proxy-copy", "--group", "proxy", "--field",
    "base_url=https://copy.example", stdin=f"{OWN_KEY}\n")
status, answer = run(home, "use", "copy")
check("from a claude.ai account to a key: its model name, the person's model unset", lambda: status == 0
      and env_of(home)["ANTHROPIC_DEFAULT_SONNET_MODEL"] == "proxy/sonnet" and env_of(home)["ANTHROPIC_MODEL"] == "")
set_env(home, {"ANTHROPIC_DEFAULT_OPUS_MODEL": "picked/opus"})
status, answer = run(home, "group", "use", "proxy")
check("from that key to another, proxy's: the person's values still away", lambda: status == 0
      and env_of(home)["ANTHROPIC_MODEL"] == "" and env_of(home)["ANTHROPIC_DEFAULT_SONNET_MODEL"] == "")
status, answer = run(home, "use", "a@example.com")
check("back on a claude.ai account: the person's values back, what they never had unset", lambda: status == 0
      and env_of(home)["ANTHROPIC_MODEL"] == "mine/main" and env_of(home)["ANTHROPIC_DEFAULT_SONNET_MODEL"] == "mine/sonnet"
      and env_of(home)["ANTHROPIC_DEFAULT_OPUS_MODEL"] == "" and env_of(home)["ANTHROPIC_BASE_URL"] == "")
check("...and the model name picked on the copy, kept in the copy", lambda:
      stored(home, "copy")["env"].get("ANTHROPIC_DEFAULT_OPUS_MODEL") == "picked/opus")
# A value changed since, then a key another program wrote: the older value never comes back.
set_env(home, {"ANTHROPIC_MODEL": "later/main"})
WRITTEN = "sk-written-in-0123456789"
SECRETS.add(WRITTEN)
set_env(home, {"ANTHROPIC_AUTH_TOKEN": WRITTEN, "ANTHROPIC_BASE_URL": "https://written.example"})
run(home, "list")
status, answer = run(home, "use", "a@example.com")
check("a key another program wrote, then back on the claude.ai account: no older value comes back", lambda:
      status == 0 and env_of(home)["ANTHROPIC_AUTH_TOKEN"] == "" and env_of(home)["ANTHROPIC_MODEL"] != "mine/main")

# Model sets (dev-ai, 2026-12-16): a key's default model, its rows of /model and the models it serves, which set
# changes. While a key is in use claude-switch owns the model and the modelPicker of settings.json, the person's own kept
# aside, and rotation keeps the model new sessions start on (R9').
home = fresh("model-sets")
SETTINGS_FILE = home / ".claude" / "settings.json"
ASIDE = home / ".claude-accounts" / ".own-model"


def models_now():
    settings = json.loads(SETTINGS_FILE.read_text())
    return settings.get("model"), settings.get("modelPicker")


MA, MB = "sk-model-a-0123456789ab", "sk-model-b-0123456789ab"
SECRETS.update((MA, MB))
PICKER = {"options": [{"model": "openai/gpt-6.2-sol", "label": "GPT-6.2 Sol", "description": "OpenAI on the gateway"}]}
SERVED = ["openai/gpt-6.2-sol", "vertex_ai/claude-opus-5-5", "vertex_ai/claude-sonnet-5-5", "vertex_ai/claude-haiku-5-5"]
TIERS = ("--field", "default_opus_model=vertex_ai/claude-opus-5-5", "--field",
         "default_sonnet_model=vertex_ai/claude-sonnet-5-5", "--field", "default_haiku_model=vertex_ai/claude-haiku-5-5")
status, answer = run(home, "add", "--method", "gateway-key", "--name", "ma", "--group", "proxy", "--field",
                     "base_url=https://gw.example", *TIERS, "--field", "default_model=openai/gpt-6.2-sol", "--field",
                     f"models={json.dumps(SERVED)}", "--field", f"model_picker={json.dumps(PICKER)}", stdin=f"{MA}\n")
ma = (answer or {}).get("account") or {}
check("add to proxy with model names, the models it serves and rows of /model: kept, as the schema says", lambda:
      status == 0 and valid(answer, "account-answer") and ma["default_model"] == "openai/gpt-6.2-sol"
      and ma["models"] == sorted(SERVED) and stored(home, "ma")["model_picker"] == PICKER)
status, answer = run(home, "add", "--method", "gateway-key", "--name", "mb", "--group", "proxy", "--field",
                     "base_url=https://gw.example", *TIERS, stdin=f"{MB}\n")
mb = (answer or {}).get("account") or {}
check("a key without models: its model names, no default", lambda: status == 0 and mb["default_model"] is None
      and mb["models"] == ["vertex_ai/claude-opus-5-5", "vertex_ai/claude-sonnet-5-5", "vertex_ai/claude-haiku-5-5"])
status, answer = run(home, "protocol")
check("protocol: set, owns-models, session-models and auto-now, no model-set", lambda:
      {"set", "owns-models", "session-models", "auto-now"} <= set(answer["capabilities"])
      and "model-set" not in answer["capabilities"])
check("protocol: models and model_picker, as JSON, and the model names in both groups", lambda: [
    (field["id"], field["type"]) for method in answer["methods"] if method["id"] == "gateway-key"
    for field in method["fields"] if field["id"] in ("models", "model_picker")] == [("models", "json"),
                                                                                   ("model_picker", "json")]
    and not any("groups" in field for method in answer["methods"] for field in method["fields"]))

# What use, auto on, order and set would do, without doing it: dev-ai's page asks before an act that moves running
# sessions to another model (model sets, Lucas's Q6), and only a dry run tells it. The act runs on a copy, which goes.
check("protocol: dry-run", lambda: "dry-run" in answer["capabilities"])


def machine(home):
    """What a dry run must leave as it was: settings.json, the login, the account in use and its group, each group's
    rotation and order, the accounts and what each holds."""
    _, listed = run(home, "list", "--all-groups")
    store = home / ".claude-accounts"
    accounts = [path for path in sorted(store.rglob("*.json"))
                if not any(part.startswith(".") for part in path.relative_to(store).parts)]
    files = [home / ".claude" / "settings.json", home / ".claude" / ".credentials.json", home / ".claude.json", *accounts]
    shown = ({group["name"]: (group["active"], group["auto"], group["order"]) for group in listed["groups"]},
             [(account["id"], account.get("active"), account.get("default_model")) for account in listed["accounts"]])
    return shown, {str(path): path.read_bytes() for path in files}


before = machine(home)
in_use = next((ident for ident, active, _ in before[0][1] if active), None)
status, answer = run(home, "use", "ma", "--dry-run")
would = (answer or {}).get("would") or {}
check("use --dry-run: the account and the model it would start, no running session here, as the schema says",
      lambda: status == 0 and valid(answer, "dry-run") and answer["changed"] is False
      and would == {"account": ma["id"], "model": "openai/gpt-6.2-sol", "sessions": []})
check("use --dry-run: nothing changed, and no copy left", lambda: machine(home) == before
      and not list((home / ".claude-accounts").glob(".dry-run.*")))
status, answer = run(home, "use", "mb", "--dry-run")
check("use --dry-run of a key without a default: the person's own model", lambda: status == 0
      and answer["would"]["account"] == mb["id"] and answer["would"]["model"] == "opus")
status, answer = run(home, "set", "ma", "--field", "default_model=vertex_ai/claude-opus-5-5", "--dry-run")
check("set --dry-run on a key not in use: the machine and its model stay, the key as it was", lambda: status == 0
      and answer["would"] == {"account": in_use, "model": "opus", "sessions": []}
      and stored(home, "ma")["env"]["ANTHROPIC_DEFAULT_MODEL"] == "openai/gpt-6.2-sol")
status, answer = run(home, "auto", "on", "--group", "proxy", "--dry-run")
check("auto on --dry-run: rotation stays off", lambda: status == 0 and "would" in answer and machine(home) == before)
status, answer = run(home, "order", "--group", "proxy", mb["id"], ma["id"], "--dry-run")
check("order --dry-run: the order stays", lambda: status == 0 and "would" in answer and machine(home) == before)
status, answer = run(home, "use", "nobody", "--dry-run")
check("use --dry-run: the refusal the act would meet", lambda: status == 1 and code_of(answer) == "not-found"
      and machine(home) == before)
status, answer = run(home, "list", "--dry-run")
check("--dry-run with another command: refused, a wrong call", lambda: status == 2 and code_of(answer) == "usage")
check("--dry-run without --json: refused", lambda: "--json" in plain(home, "use", "ma", "--dry-run")
      and machine(home) == before)

status, answer = run(home, "use", "ma")
check("by hand to a key with a default model: that model, its rows, its model names", lambda: status == 0
      and models_now() == ("openai/gpt-6.2-sol", PICKER) and env_of(home)["ANTHROPIC_DEFAULT_MODEL"] == "openai/gpt-6.2-sol"
      and env_of(home)["ANTHROPIC_DEFAULT_OPUS_MODEL"] == "vertex_ai/claude-opus-5-5")
check("...the person's own model kept aside", lambda: json.loads(ASIDE.read_text()) == {"model": "opus",
                                                                                         "modelPicker": None})
status, answer = run(home, "use", "mb")
check("by hand to a key without a default: the person's own model back, no rows, ma's default gone", lambda:
      status == 0 and models_now() == ("opus", None) and env_of(home)["ANTHROPIC_DEFAULT_MODEL"] == ""
      and env_of(home)["ANTHROPIC_AUTH_TOKEN"] == MB and env_of(home)["ANTHROPIC_DEFAULT_OPUS_MODEL"] == "vertex_ai/claude-opus-5-5")
run(home, "use", "ma")
settings = json.loads(SETTINGS_FILE.read_text())
settings["model"] = "vertex_ai/claude-sonnet-5-5"
SETTINGS_FILE.write_text(json.dumps(settings))
run(home, "list")
check("a /model on the key in use: its default model, in the key and in settings.json", lambda:
      stored(home, "ma")["env"]["ANTHROPIC_DEFAULT_MODEL"] == "vertex_ai/claude-sonnet-5-5"
      and env_of(home)["ANTHROPIC_DEFAULT_MODEL"] == "vertex_ai/claude-sonnet-5-5"
      and json.loads(ASIDE.read_text())["model"] == "opus")
status, answer = run(home, "set", "ma", "--field", "default_model=openai/gpt-6.2-sol")
check("set on the key in use, rotation off: its new default model at once, as the schema says", lambda: status == 0
      and answer["changed"] and valid(answer, "account-answer") and models_now()[0] == "openai/gpt-6.2-sol"
      and env_of(home)["ANTHROPIC_DEFAULT_MODEL"] == "openai/gpt-6.2-sol")
status, answer = run(home, "set", "ma", "--field", "default_model=openai/gpt-6.2-sol")
check("set again: nothing changed", lambda: status == 0 and answer["changed"] is False)
status, answer = run(home, "set", "ma", "--field", "model_picker=")
check("set, a field emptied: taken away, its rows out of settings.json at once", lambda: status == 0
      and models_now()[1] is None and "model_picker" not in stored(home, "ma"))
for arguments, code, name in (
        (("ma", "--field", "secret=x"), "usage", "a secret"),
        (("ma", "--field", "base_url=https://x.example"), "invalid", "its URL"),
        (("ma", "--field", "models=nope"), "invalid", "models that aren't JSON"),
        (("ma", "--field", 'model_picker={"options": [{}]}'), "invalid", "rows without a model"),
        (("ma", "--field", "nope=1"), "invalid", "a field it doesn't change"),
        (("a@example.com", "--field", "ANTHROPIC_DEFAULT_OPUS_MODEL=x"), "invalid",
         "a claude.ai account, another field than its default_model"),
        (("ma",), "usage", "no field"),
        (("nobody", "--field", "default_model=x"), "not-found", "an account it doesn't keep")):
    status, answer = run(home, "set", *arguments)
    check(f"set, {name}: {code}", lambda: code_of(answer) == code and status == (2 if code == "usage" else 1)
          and valid(answer, "error"))
status, answer = run(home, "use", "a@example.com")
check("back on a claude.ai account by hand: the person's own model, no rows, nothing aside", lambda: status == 0
      and models_now() == ("opus", None) and not ASIDE.exists())

# Rotation in proxy (dev-ai's model sets, R8', R9', R11', R12', R13'): the first account with room, whatever models it
# serves; a move keeps the model new sessions start on where the account it goes to serves it, else starts what a
# switch by hand there starts; where the machine stays nothing changes.
run(home, "group", "use", "proxy")
run(home, "order", "--group", "proxy", "ma", "mb")
run(home, "use", "ma")
status, answer = run(home, "auto", "on", "--now", "--group", "proxy")
check("auto on --now: ma first with room and in use already: nothing moves, its GPT stays", lambda: status == 0
      and env_of(home)["ANTHROPIC_AUTH_TOKEN"] == MA and models_now()[0] == "openai/gpt-6.2-sol")
status, answer = run(home, "list", "--group", "proxy")
state = next((group for group in (answer or {}).get("groups", []) if group["name"] == "proxy"), {})
check("list: proxy has no model of its list, and waits for nothing, as the schema says", lambda: valid(answer, "list")
      and not {"model", "model_resolved", "serving"} & set(state) and state["waiting"] is None)
reading(home, "key_ma.refused", {"until": now + 3600000, "reason": "budget", "at": now})
status, answer = run(home, "auto", "on", "--group", "proxy")
check("ma used up: on mb, which has room though it doesn't serve GPT, on what a switch by hand there starts",
      lambda: status == 0 and env_of(home)["ANTHROPIC_AUTH_TOKEN"] == MB and models_now() == ("opus", None)
      and "Switched to mb" in answer["message"])
status, answer = run(home, "set", "mb", "--field", 'models=["openai/gpt-6.2-sol", "vertex_ai/claude-haiku-5-5"]')
check("mb serves GPT now, its models changed but not its default: the machine stays on its model", lambda: status == 0
      and env_of(home)["ANTHROPIC_AUTH_TOKEN"] == MB and models_now()[0] == "opus")
status, answer = run(home, "set", "mb", "--field", "default_model=vertex_ai/claude-sonnet-5-5")
check("a default model for mb, the key in use, rotation on: it takes it at once (D3)", lambda: status == 0
      and models_now()[0] == "vertex_ai/claude-sonnet-5-5")
# Rotation off, a key not in use keeps its new default model for a switch to it (D4); the models of the key in use
# change but its default model: its model stays.
run(home, "auto", "off", "--group", "proxy")
status, answer = run(home, "set", "ma", "--field", "default_model=openai/gpt-6.1-terra")
check("rotation off, the default model of a key not in use changes: the model in use stays", lambda:
      status == 0 and answer["changed"] and env_of(home)["ANTHROPIC_AUTH_TOKEN"] == MB
      and models_now()[0] == "vertex_ai/claude-sonnet-5-5")
status, answer = run(home, "set", "mb", "--field",
                     'models=["openai/gpt-6.1-terra", "openai/gpt-6.2-sol", "vertex_ai/claude-haiku-5-5"]')
check("...and the models of the key in use change but its default model: that model stays too", lambda: status == 0
      and answer["changed"] and models_now()[0] == "vertex_ai/claude-sonnet-5-5")
run(home, "set", "mb", "--field", 'models=["openai/gpt-6.2-sol", "vertex_ai/claude-haiku-5-5"]')
run(home, "set", "ma", "--field", "default_model=openai/gpt-6.2-sol")
status, answer = run(home, "auto", "on", "--group", "proxy")
check("rotation on again, ma still used up: still on mb, on its model", lambda: status == 0
      and env_of(home)["ANTHROPIC_AUTH_TOKEN"] == MB and models_now()[0] == "vertex_ai/claude-sonnet-5-5")
status, answer = run(home, "order", "--group", "proxy", "mb", "ma")
check("mb first, in use already: nothing moves, its model stays", lambda: status == 0
      and env_of(home)["ANTHROPIC_AUTH_TOKEN"] == MB and models_now()[0] == "vertex_ai/claude-sonnet-5-5")
reading(home, "key_mb.refused", {"until": now + 3600000, "reason": "budget", "at": now})
status, answer = run(home, "auto", "on", "--group", "proxy")
check("nothing has room: the machine stays on mb, and says so (R13')", lambda: status == 0
      and env_of(home)["ANTHROPIC_AUTH_TOKEN"] == MB and "No account has room now." in answer["message"])
status, answer = run(home, "list", "--group", "proxy")
state = next((group for group in (answer or {}).get("groups", []) if group["name"] == "proxy"), {})
check("list: proxy waits, with rotation on and no account that has room", lambda: valid(answer, "list")
      and state["waiting"] == "")
for name in ("key_ma", "key_mb"):
    (home / ".claude-accounts" / ".usage" / f"{name}.refused.json").unlink()
run(home, "auto", "off", "--group", "proxy")

# A home without a model of the person's (dev-ai, 2026-12-16): new sessions start on Claude Code's own default, which
# claude-switch doesn't write, as a model in settings.json would go before an organization's default model. auto on, a
# new order and group use with rotation on leave settings.json without a model and without rows of /model, in own and
# in proxy. A move writes the default of the account it goes to, by rotation as by hand (Lucas, 2026-12-17): a key's
# own default model and rows there, nothing again on a subscription.
home = fresh("no-model")
SETTINGS_FILE = home / ".claude" / "settings.json"
ASIDE = home / ".claude-accounts" / ".own-model"
SETTINGS_FILE.write_text(json.dumps({"env": {"ENABLE_TOOL_SEARCH": "true"}}))


def week_used(**used):
    """The weeks of the claude.ai accounts named, used that much, read a moment ago."""
    moment = int(time.time() * 1000)
    for name, percent in used.items():
        reading(home, f"{name}@example.com_org-of-{name}", {"at": moment, "source": "endpoint", "error": None,
                                                          "weekly": {"used": percent, "resets": moment + 3 * 86400000},
                                                          "window": None, "scoped": []})


def untouched():
    """settings.json without a model and without rows of /model, and nothing kept aside: as the person left it."""
    settings = json.loads(SETTINGS_FILE.read_text())
    return "model" not in settings and "modelPicker" not in settings and not ASIDE.exists()


def login_token():
    return json.loads((home / ".claude" / ".credentials.json").read_text())["claudeAiOauth"]["accessToken"]


week_used(a=20, b=40)
status, answer = run(home, "auto", "on")
check("no model of the person's: auto on in own writes none, nor rows of /model", lambda: status == 0 and untouched())
status, answer = run(home, "list")
state = next((group for group in (answer or {}).get("groups", []) if group["name"] == "own"), {})
ids = {account["detail"]: account["id"] for account in (answer or {}).get("accounts", [])}
check("list: own rotates, has no model of its list, and waits for nothing", lambda: len(ids) == 2 and state["auto"]
      and not {"model", "model_resolved", "serving"} & set(state) and state["waiting"] is None)
status, answer = run(home, "order", "--group", "own", ids.get("b@example.com", "b"), ids.get("a@example.com", "a"))
check("a new order: on b, the first with room, no model written", lambda: status == 0 and login_token() == "B-access"
      and untouched())
PA, PB, KD = "sk-no-model-a-0123456789", "sk-no-model-b-0123456789", "sk-no-model-d-0123456789"
SECRETS.update((PA, PB, KD))
for name, secret in (("pa", PA), ("pb", PB)):
    run(home, "add", "--method", "gateway-key", "--name", name, "--group", "proxy", "--field",
        "base_url=https://gw.example", *TIERS, stdin=f"{secret}\n")
run(home, "order", "--group", "proxy", "pa", "pb")
run(home, "auto", "on", "--group", "proxy")
status, answer = run(home, "group", "use", "proxy")
check("group use proxy with rotation on: on its first key, no model written", lambda: status == 0
      and env_of(home).get("ANTHROPIC_AUTH_TOKEN") == PA and untouched())
reading(home, "key_pa.refused", {"until": int(time.time() * 1000) + 3600000, "reason": "budget",
                                 "at": int(time.time() * 1000)})
status, answer = run(home, "auto", "on", "--group", "proxy")
check("rotation in proxy, to a key that resolves Opus alike: no model written", lambda: status == 0
      and env_of(home).get("ANTHROPIC_AUTH_TOKEN") == PB and untouched())
status, answer = run(home, "group", "use", "own")
check("group use own with rotation on: on b, no model written", lambda: status == 0 and login_token() == "B-access"
      and not env_of(home).get("ANTHROPIC_AUTH_TOKEN") and untouched())
KD_PICKER = {"options": [{"model": "openai/gpt-6.2-sol", "label": "GPT-6.2 Sol"}]}
status, answer = run(home, "add", "--method", "gateway-key", "--name", "kd", "--last", "--field",
                     "base_url=https://gw.example", *TIERS, "--field", "default_model=openai/gpt-6.2-sol", "--field",
                     f"model_picker={json.dumps(KD_PICKER)}", stdin=f"{KD}\n")
check("a key with a default model of its own added last: the machine stays on b, nothing written", lambda: status == 0
      and login_token() == "B-access" and not env_of(home).get("ANTHROPIC_AUTH_TOKEN") and untouched())


def on_the_key_with_its_default():
    """True when the machine is on kd, on its default model and rows, the person's none aside."""
    return (env_of(home).get("ANTHROPIC_AUTH_TOKEN") == KD and models_now() == ("openai/gpt-6.2-sol", KD_PICKER)
            and json.loads(ASIDE.read_text()) == {"model": None, "modelPicker": None})


week_used(a=100, b=100)
status, answer = run(home, "auto", "on")
check("rotation onto a key with a default model: its default and rows, as a switch by hand there",
      lambda: status == 0 and on_the_key_with_its_default())
status, answer = run(home, "set", "pa", "--field", "default_model=vertex_ai/claude-sonnet-5-5")
check("a new default model for a key not in use: the machine stays on kd, on its default (D4)", lambda: status == 0
      and answer["changed"] and on_the_key_with_its_default())
week_used(b=40)
status, answer = run(home, "auto", "on")
check("...and rotation back to a subscription: the person's none again", lambda: status == 0
      and login_token() == "B-access" and not env_of(home).get("ANTHROPIC_AUTH_TOKEN") and untouched())
week_used(b=100)
status, answer = run(home, "auto", "on")
check("rotation onto that key again: its default again", lambda: status == 0 and on_the_key_with_its_default())
status, answer = run(home, "use", "a@example.com")
check("...and a switch by hand to a subscription takes it away again", lambda: status == 0 and login_token() == "A-access"
      and not env_of(home).get("ANTHROPIC_AUTH_TOKEN") and untouched())

# The same home, a key without a default model first, whose Opus is 5.5 while Claude Code ran Opus 5.6 on Anthropic's
# accounts, as learn last saw: rotation goes to the next account with room whatever Opus it runs (R8'), and as nothing
# written there would keep 5.5, it starts its own there, Claude Code's default: nothing written (R9').
home = fresh("no-model-versions")
SETTINGS_FILE = home / ".claude" / "settings.json"
ASIDE = home / ".claude-accounts" / ".own-model"
SETTINGS_FILE.write_text(json.dumps({"env": {"ENABLE_TOOL_SEARCH": "true"}}))
LEARNED = home / ".claude-accounts" / ".anthropic.json"
LEARNED.write_text(json.dumps({"opus": "claude-opus-5-6"}))
KX, TX, AX = "sk-no-model-x-0123456789", "sk-ant-oat01-no-model-0123456789", "sk-ant-api03-no-model-0123456789ab"
SECRETS.update((KX, TX, AX))
run(home, "add", "--method", "gateway-key", "--name", "kx", "--field", "base_url=https://gw.example", *TIERS,
    stdin=f"{KX}\n")
run(home, "add", "--method", "long-lived-token", "--name", "tx", stdin=f"{TX}\n")
run(home, "add", "--method", "api-key", "--name", "ax", stdin=f"{AX}\n")
week_used(a=20, b=40)
status, answer = run(home, "list")
ids = {account["name"] or account["detail"]: account["id"] for account in (answer or {}).get("accounts", [])}
run(home, "order", "--group", "own", *(ids.get(name, name) for name in ("kx", "a@example.com", "b@example.com", "tx",
                                                                       "ax")))
check("five accounts in own, the key first", lambda: len(ids) == 5)
status, answer = run(home, "auto", "on")
check("auto on: on the key, nothing written", lambda: status == 0 and env_of(home).get("ANTHROPIC_AUTH_TOKEN") == KX
      and untouched())
reading(home, "key_kx.refused", {"until": int(time.time() * 1000) + 3600000, "reason": "budget",
                                 "at": int(time.time() * 1000)})
status, answer = run(home, "auto", "on")
check("the key used up: on the next with room, a subscription on another Opus, nothing written", lambda:
      status == 0 and login_token() == "A-access" and not env_of(home).get("ANTHROPIC_AUTH_TOKEN") and untouched())
LEARNED.write_text(json.dumps({"opus": "claude-opus-5-5"}))
status, answer = run(home, "auto", "on")
check("the same Opus on Anthropic's accounts: still on the first of them, nothing written", lambda:
      status == 0 and login_token() == "A-access" and not env_of(home).get("ANTHROPIC_AUTH_TOKEN") and untouched())

# The person's own model and rows of /model, as a program that wrote its own in settings.json gives them (dev-ai,
# 2026-12-16, own-values): they take the place of what claude-switch keeps aside, or count as the person's until its
# next write, so that the program's own never come back on the person's accounts.
home = fresh("own-call")
OWN_SETTINGS = home / ".claude" / "settings.json"
OWN_ASIDE = home / ".claude-accounts" / ".own-model"
MINE = {"options": [{"model": "opus", "label": "Opus, mine"}]}
THEIRS = {"options": [{"model": "openai/gpt-6.2-sol", "label": "GPT-6.2 Sol"}]}


def picked(model, picker):
    """What a program, or a /model of the person's, writes as the model and the modelPicker of settings.json."""
    settings = json.loads(OWN_SETTINGS.read_text())
    for key, value in (("model", model), ("modelPicker", picker)):
        if value is None:
            settings.pop(key, None)
        else:
            settings[key] = value
    OWN_SETTINGS.write_text(json.dumps(settings))


def own_now():
    settings = json.loads(OWN_SETTINGS.read_text())
    return settings.get("model"), settings.get("modelPicker")


def aside_now():
    return json.loads(OWN_ASIDE.read_text()) if OWN_ASIDE.exists() else None


OA, OB = "sk-own-a-0123456789abcd", "sk-own-b-0123456789abcd"
SECRETS.update((OA, OB))
for name, secret in (("oa", OA), ("ob", OB)):
    run(home, "add", "--method", "gateway-key", "--name", name, "--group", "proxy", "--field",
        "base_url=https://gw.example", stdin=f"{secret}\n")
picked("sonnet", THEIRS)
GIVE = ("--field", "model=opus", "--field", f"model_picker={json.dumps(MINE)}")
status, answer = run(home, "own", *GIVE)
check("own: the person's own model and rows, settings.json as it was, as the schema says", lambda:
      status == 0 and valid(answer, "own") and answer["changed"] is True
      and answer["own"] == {"model": "opus", "model_picker": MINE} and own_now() == ("sonnet", THEIRS))
status, answer = run(home, "own", *GIVE)
check("own: the same values again change nothing", lambda: status == 0 and answer["changed"] is False)
status, _ = run(home, "group", "use", "proxy")
check("a key without rows of its own: the person's own kept aside, not the program's", lambda: status == 0
      and aside_now() == {"model": "opus", "modelPicker": MINE} and own_now() == ("opus", None))
status, _ = run(home, "use", "a@example.com")
check("back on the person's claude.ai account: their own model and rows", lambda: status == 0
      and own_now() == ("opus", MINE) and aside_now() is None)
run(home, "use", "oa")
status, answer = run(home, "own", "--field", "model=haiku")
check("own while the person's own are kept aside: the model given in their place", lambda: status == 0
      and answer["changed"] is True and aside_now() == {"model": "haiku", "modelPicker": MINE}
      and own_now() == ("opus", None))
run(home, "use", "a@example.com")
check("back on the claude.ai account: the model given", lambda: own_now() == ("haiku", MINE))
picked("sonnet", THEIRS)
run(home, "own", "--field", "model=opus")
picked("fable", THEIRS)
run(home, "use", "oa")
check("a /model of the person's since own wins over the model given, the rows as settings.json holds them", lambda:
      aside_now() == {"model": "fable", "modelPicker": THEIRS})
status, answer = run(home, "own", "--field", "models=[]")
check("own refuses another field", lambda: status == 1 and answer["error"]["code"] == "invalid")
status, answer = run(home, "own", "--field", "model_picker=[]")
check("own refuses rows that are no modelPicker", lambda: status == 1 and answer["error"]["code"] == "invalid")
status, answer = run(home, "own")
check("own without a field: a wrong call", lambda: status == 2 and answer["error"]["code"] == "usage")
kept_before = aside_now()
status, answer = run(home, "own", "--field", "model=haiku", "--dry-run")
check("own --dry-run: what it would keep, nothing kept", lambda: status == 0 and valid(answer, "own")
      and answer["changed"] is True and answer["own"]["model"] == "haiku" and aside_now() == kept_before)
status, answer = run(home, "protocol")
check("protocol: own-values", lambda: "own-values" in answer["capabilities"])

# A move by rotation writes the default of the account it goes to (Lucas, 2026-12-17): on a subscription the person's
# own, the one own gave, not the program's.
home = fresh("own-rotation")
OWN_SETTINGS = home / ".claude" / "settings.json"
OWN_ASIDE = home / ".claude-accounts" / ".own-model"
picked("sonnet", THEIRS)
run(home, "own", *GIVE)
week_used(a=100, b=20)
status, answer = run(home, "auto", "on")
check("rotation from a used up to b: the person's own model and rows own gave, nothing aside",
      lambda: status == 0 and login_token() == "B-access" and own_now() == ("opus", MINE) and aside_now() is None)

# Every account has a default model of its own (Lucas, 2026-12-17, account-models): set default_model on a claude.ai
# account, the model a session opened while it is in use starts with, written at a switch to it and at once where it
# is in use; list gives it with the models the account offers and the model a session opened there starts with. A
# /model picked there becomes that default, as on a gateway key. It never moves a running session.
home = fresh("account-models")
AM_SETTINGS = home / ".claude" / "settings.json"
AM_ASIDE = home / ".claude-accounts" / ".own-model"
(home / ".claude-accounts" / ".anthropic.json").write_text(json.dumps(
    {"opus": "claude-opus-5-5", "sonnet": "claude-sonnet-5-5"}))
AM_SETTINGS.write_text(json.dumps({**json.loads(AM_SETTINGS.read_text()), "model": "opus"}))


def am_model():
    return json.loads(AM_SETTINGS.read_text()).get("model")


def am_entry(answer, detail):
    return next((account for account in (answer or {}).get("accounts", []) if account["detail"] == detail), {})


status, answer = run(home, "protocol")
check("protocol: account-models", lambda: "account-models" in answer["capabilities"])
status, answer = run(home, "list")
check("list: a subscription offers the aliases of /model and the versions seen, has no default, and a session opened "
      "there starts on the person's own model, the Opus seen", lambda: status == 0 and valid(answer, "list")
      and {"opus", "sonnet", "haiku", "fable", "claude-opus-5-5"} <= set(am_entry(answer, "a@example.com")["models"])
      and am_entry(answer, "a@example.com")["default_model"] is None
      and am_entry(answer, "a@example.com")["starts"] == "claude-opus-5-5")
status, answer = run(home, "set", "a@example.com", "--field", "default_model=sonnet")
check("set on a subscription in use: its default model, in settings.json at once, the person's own kept aside",
      lambda: status == 0 and answer["changed"] and answer["account"]["default_model"] == "sonnet"
      and answer["account"]["starts"] == "claude-sonnet-5-5" and am_model() == "sonnet"
      and json.loads(AM_ASIDE.read_text())["model"] == "opus")
status, answer = run(home, "use", "b@example.com")
check("a switch to a subscription without a default: the person's own model again", lambda: status == 0
      and am_model() == "opus" and not AM_ASIDE.exists())
status, answer = run(home, "list")
check("...and the default of the one it left stays with it", lambda: status == 0
      and am_entry(answer, "a@example.com")["default_model"] == "sonnet")
status, answer = run(home, "use", "a@example.com")
check("a switch back to it: its default model", lambda: status == 0 and am_model() == "sonnet")
AM_SETTINGS.write_text(json.dumps({**json.loads(AM_SETTINGS.read_text()), "model": "haiku"}))
status, answer = run(home, "list")
check("a /model picked on a subscription with a default: its default now, the person's own as it was", lambda:
      status == 0 and am_entry(answer, "a@example.com")["default_model"] == "haiku"
      and json.loads(AM_ASIDE.read_text())["model"] == "opus")
status, answer = run(home, "set", "a@example.com", "--field", "default_model=")
check("set default_model empty: no default any more, the person's own model at once", lambda: status == 0
      and answer["changed"] and answer["account"]["default_model"] is None and am_model() == "opus")
for field, why in (("models=[\"opus\"]", "another field"), ("default_model=two words", "no model name"),
                   ("default_model=vertex_ai/claude-opus-5-5", "a gateway's model")):
    status, answer = run(home, "set", "a@example.com", "--field", field)
    check(f"set on a subscription refuses {why}", lambda: status == 1 and code_of(answer) == "invalid")
check("...a model it doesn't take in dev-ai's own words", lambda:
      answer["error"]["message"] == "a@example.com has no model vertex_ai/claude-opus-5-5.")

# A login no account keeps, without its account in .claude.json: a switch refuses rather than lose it.
home = fresh("login-without-account")
(home / ".claude.json").write_text(json.dumps({"hasCompletedOnboarding": True}))
status, answer = run(home, "use", "b@example.com")
check("a switch over a login no account keeps: unwritable, the login stays", lambda: status == 1
      and code_of(answer) == "unwritable" and valid(answer, "error")
      and json.loads((home / ".claude" / ".credentials.json").read_text())["claudeAiOauth"]["accessToken"] == "A-access")

# Over everything above.
check("every answer: one JSON object alone on the standard output", not NOT_ONE)
for line in NOT_ONE[:5]:
    print(f"  {line}")
check("no secret in anything claude-switch printed", not [secret for secret in SECRETS
                                                         if any(secret in output for output in OUTPUTS)])
shutil.rmtree(T, ignore_errors=True)
print(f"{passes} passed, {fails} failed")
sys.exit(1 if fails else 0)
