#!/usr/bin/env python3
"""Usage: test-model-sets.py SCRIPT USAGE [CASES]. The cases of model sets that dev-ai shares with claude-switch: what
follows an event on a list of accounts, as dev-ai's decision function answers it (dev_ai_providers/model_sets.py,
written by `python -m dev_ai_providers.model_sets cases` into tests/fixtures/model_sets/cases.json). This copy comes
from dev-ai's commit de82be4c. Each case that names claude-switch in its "for" gets a scratch HOME where its list is,
its event goes through claude-switch's own command, and what follows is compared with what the case expects: the
account in use, rotation, the model of settings.json, the model of the list, what it is exactly and the accounts that
serve it, as list --json gives them, the model the notice of a wait names, the order, the keys' own models, a refusal,
and the words of a switch by hand that turned rotation off. A list of gateway keys alone runs in both groups.

A case's list is a group: its entries in their order are an order of your own, its rotation the group's automatic
switching, the entry in use the account the machine is on, its model settings.json's model, the person's own model
the one kept aside where they differ, learned what Claude Code ran on Anthropic's own accounts. An entry without room
is a claude.ai account or a long-lived token whose week is used up, a gateway key whose budget is spent, or an
Anthropic API key a session found out of credit; a signed-out one is a claude.ai account whose sign-in ended or a
token the API refused, a refused one an account a session met a limit on. The events: check is the timer's watch,
refused the hook Claude Code runs on a limit, use a switch by hand, rotation auto on --now or auto off, order an order
of your own, default set ID --field default_model=..., enter group use of the group from the other one."""
import concurrent.futures
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

SCRIPT, USAGE = (pathlib.Path(argument).resolve() for argument in sys.argv[1:3])
TESTS = pathlib.Path(__file__).resolve().parent
CASES = pathlib.Path(sys.argv[3]).resolve() if len(sys.argv) > 3 else TESTS / "fixtures" / "model_sets" / "cases.json"
FAR = 4102444800000
DAY = 86400000
TIER_ENV = {family: f"ANTHROPIC_DEFAULT_{family.upper()}_MODEL" for family in ("opus", "fable", "sonnet", "haiku")}
OTHER = {"own": "proxy", "proxy": "own"}

T = pathlib.Path(tempfile.mkdtemp(prefix="claude-switch-model-sets."))
BIN = T / "bin"
BIN.mkdir()
# claude answers what a switch may ask it; the timer and the desktop are stand-ins, the notices a log in the HOME.
(BIN / "claude").write_text('#!/bin/sh\n[ "$1 $2" != "auth status" ] || echo \'{"loggedIn": true}\'\nexit 0\n')
(BIN / "systemctl").write_text("#!/bin/sh\nexit 0\n")
(BIN / "notify-send").write_text('#!/bin/sh\nprintf "%s\\t" "$@" >> "$HOME/notices"\nprintf "\\n" >> "$HOME/notices"\n')
for tool in BIN.iterdir():
    tool.chmod(0o755)
BASE_ENV = {name: value for name, value in os.environ.items()
            if not name.startswith(("CLAUDE", "ANTHROPIC", "TMUX")) and name not in ("HOME", "PATH")}
# Nothing reaches the Anthropic API or a gateway: every reading is fresh, and a request fails at once.
BASE_ENV.update(PATH=f"{BIN}:{os.environ['PATH']}", PYTHONDONTWRITEBYTECODE="1",
                CLAUDE_SWITCH_ANTHROPIC_URL="http://127.0.0.1:9")
SECRETS = set()
OUTPUTS = []


def claude_switch(home, *arguments, stdin=""):
    """claude-switch ARGUMENTS in HOME: its exit status and what it printed, with its answer when --json is among them."""
    result = subprocess.run([str(SCRIPT), *arguments], input=stdin, capture_output=True, text=True, timeout=120,
                            cwd="/", env={**BASE_ENV, "HOME": str(home)})
    OUTPUTS.append(result.stdout + result.stderr)
    answer = None
    if "--json" in arguments:
        try:
            answer = json.loads(result.stdout)
        except ValueError:
            answer = None
    return result.returncode, result.stdout + result.stderr, answer


def private(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.write_text(json.dumps(data))
    path.chmod(0o600)


def bare_home(name):
    home = T / name
    share = home / ".local" / "share" / "claude-switch"
    for folder in (home / ".claude", home / ".claude-accounts", share):
        folder.mkdir(parents=True)
    (home / ".claude-accounts").chmod(0o700)
    private(home / ".claude" / "settings.json", {"env": {"ENABLE_TOOL_SEARCH": "true"}})
    private(home / ".claude.json", {"hasCompletedOnboarding": True})
    shutil.copy(USAGE, share / "usage.py")
    (share / "usage.py").chmod(0o755)
    (share / "version").write_text("0123456789abcdef0123456789abcdef01234567\n")
    return home


def template(group, keys):
    """A HOME whose store keeps every key of the cases, as add keeps them, in GROUP: a gateway key, a long-lived token
    or an Anthropic API key by its id. The group a list enters from keeps one more, Elsewhere, when it is proxy."""
    home = bare_home(f"template-{group}")
    for ident, kind in sorted(keys.items()):
        if kind == "gateway-key":
            secret = f"sk-{ident.lower()}-0123456789abcd"
            arguments = ("--method", "gateway-key", "--group", group, "--field", f"base_url=http://127.0.0.1:9/{ident}")
        elif group == "own" and kind == "long-lived-token":
            secret = f"sk-ant-oat01-{ident.lower()}-0123456789"
            arguments = ("--method", "long-lived-token")
        elif group == "own" and kind == "api-key":
            secret = f"sk-ant-api03-{ident.lower()}-0123456789ab"
            arguments = ("--method", "api-key")
        else:
            continue
        SECRETS.add(secret)
        status, said, _ = claude_switch(home, "add", *arguments, "--name", ident, stdin=f"{secret}\n")
        if status != 0:
            sys.exit(f"FAIL add {ident} in {group}: {said.strip()}")
    if group == "own":
        SECRETS.add("sk-elsewhere-0123456789abcd")
        status, said, _ = claude_switch(home, "add", "--method", "gateway-key", "--group", "proxy", "--field",
                                        "base_url=http://127.0.0.1:9/Elsewhere", "--name", "Elsewhere",
                                        stdin="sk-elsewhere-0123456789abcd\n")
        if status != 0:
            sys.exit(f"FAIL add Elsewhere: {said.strip()}")
    files = {}
    for path in (home / ".claude-accounts").glob("key_*.json"):
        files[json.loads(path.read_text())["name"]] = path
    return files


def login_of(ident):
    """The login and the account of the claude.ai account IDENT, and its file in the store."""
    name = ident.lower()
    organization = f"org-{name}-0000"
    login = {"accessToken": f"{ident}-access", "refreshToken": f"{ident}-refresh", "expiresAt": FAR,
             "refreshTokenExpiresAt": FAR, "scopes": ["user:inference", "user:profile"], "subscriptionType": "max",
             "rateLimitTier": "default_claude_max_20x"}
    account = {"emailAddress": f"{name}@example.com", "accountUuid": f"acct-{name}",
               "organizationUuid": organization, "organizationType": "claude_max",
               "organizationRateLimitTier": "default_claude_max_20x"}
    return login, account, f"{name}@example.com_{organization[:8]}.json"


def reading(home, stem, data):
    private(home / ".claude-accounts" / ".usage" / f"{stem}.json", data)


def build(case, group, templates):
    """The scratch HOME of CASE, its list in GROUP: the machine on the entry in use, everything else as the list
    says. Fails with what went wrong."""
    listed = case["list"]
    home = bare_home(f"{case['id']}-{group}")
    store = home / ".claude-accounts"
    now = int(time.time() * 1000)
    names = {}
    logins = {}
    for entry in listed["entries"]:
        ident, kind = entry["id"], entry["kind"]
        state = entry.get("state", "ok")
        if kind == "claude-ai":
            login, account, name = login_of(ident)
            stored = {"name": ident, "login": {"claudeAiOauth": login}, "oauthAccount": account}
            if state == "signed-out":
                stored["dead"] = True
            private(store / name, stored)
            logins[ident] = (login, account)
            used = 20 if entry["room"] else 100
            reading(home, name[:-5], {"at": now, "source": "endpoint", "error": None,
                                      "weekly": {"used": used, "resets": now + 3 * DAY}, "window": None,
                                      "scoped": []})
        else:
            source = templates[group].get(ident)
            if source is None:
                raise ValueError(f"no {kind} {ident} in the group {group}")
            data = json.loads(source.read_text())
            env = data.setdefault("env", {})
            for variable in ["ANTHROPIC_DEFAULT_MODEL", *TIER_ENV.values()]:
                env.pop(variable, None)
            if entry.get("default_model"):
                env["ANTHROPIC_DEFAULT_MODEL"] = entry["default_model"]
            for family, model in (entry.get("tiers") or {}).items():
                env[TIER_ENV[family]] = model
            if isinstance(entry.get("models"), list):
                data["models"] = sorted(set(entry["models"]))
            else:
                data.pop("models", None)
            name = source.name
            private(store / name, data)
            stem = name[:-5]
            if kind == "gateway-key":
                spend = 1.0 if entry["room"] else 25.0
                reading(home, stem, {"at": now, "source": "gateway", "error": None, "budget": {
                    "spend": spend, "max": 25.0, "resets": now + 10 * DAY, "blocked": False, "increase": None,
                    "increaseEnds": None}})
            elif kind == "long-lived-token":
                used = 20 if entry["room"] else 100
                token = {"at": now, "source": "headers", "error": None, "rejected": None,
                         "weekly": {"used": used, "resets": now + 3 * DAY}, "window": None, "scoped": []}
                if state == "signed-out":
                    token["rejected"] = now
                reading(home, stem, token)
            elif not entry["room"]:
                reading(home, f"{stem}.refused", {"until": now + DAY, "reason": "billing_error",
                                                  "phrase": "ran out of credit", "at": now})
            if state == "signed-out" and kind != "long-lived-token":
                raise ValueError(f"no way to sign {ident} out")
        if state == "refused":
            reading(home, f"{name[:-5]}.refused",
                    {"until": now + DAY, "reason": "rate_limit", "phrase": "hit a usage limit", "at": now})
        names[ident] = name
    # The login Claude Code holds: the entry in use, else the first claude.ai account of the list, else none.
    live = listed["in_use"] if listed["in_use"] in logins else next(iter(logins), None)
    if live is not None:
        login, account = logins[live]
        private(home / ".claude" / ".credentials.json", {"claudeAiOauth": login})
        private(home / ".claude.json", {"oauthAccount": account, "hasCompletedOnboarding": True})
    other = OTHER[group]
    if other == "own":
        # The group a list of keys enters from: a claude.ai account of the person's own.
        login, account, name = login_of("Home")
        private(store / name, {"name": "Home", "login": {"claudeAiOauth": login}, "oauthAccount": account})
        reading(home, name[:-5], {"at": now, "source": "endpoint", "error": None,
                                  "weekly": {"used": 20, "resets": now + 3 * DAY}, "window": None, "scoped": []})
        if live is None:
            private(home / ".claude" / ".credentials.json", {"claudeAiOauth": login})
            private(home / ".claude.json", {"oauthAccount": account, "hasCompletedOnboarding": True})
        names["Home"] = name
    else:
        source = templates["own"]["Elsewhere"]
        private(store / source.name, json.loads(source.read_text()))
        names["Elsewhere"] = source.name
    folder = store if group == "own" else store / ".groups" / group
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    (folder / ".order").write_text("".join(f"{names[entry['id']]}\n" for entry in listed["entries"]))
    if listed.get("learned"):
        private(store / ".anthropic.json", dict(listed["learned"]))
    status, said, _ = claude_switch(home, "use", listed["in_use"])
    if status != 0:
        raise ValueError(f"use {listed['in_use']}: {said.strip()}")
    if case["event"]["type"] == "enter":
        status, said, _ = claude_switch(home, "use", "Home" if other == "own" else "Elsewhere")
        if status != 0:
            raise ValueError(f"use of the other group: {said.strip()}")
    # The model the AI tool reads, and the person's own kept aside where claude-switch wrote another one.
    settings_file = home / ".claude" / "settings.json"
    settings = json.loads(settings_file.read_text())
    settings.pop("modelPicker", None)
    if listed.get("model") is None:
        settings.pop("model", None)
    else:
        settings["model"] = listed["model"]
    private(settings_file, settings)
    for leftover in (".own-model", ".model-written"):
        (store / leftover).unlink(missing_ok=True)
    if listed.get("model") != listed.get("own_model"):
        private(store / ".own-model", {"model": listed.get("own_model"), "modelPicker": None})
        private(store / ".model-written", {"model": listed.get("model"), "modelPicker": None})
    if listed["rotation"]:
        (folder / ".auto").write_text("")
    # The last switch a minute ago: a refused request came after it.
    (store / ".switched").write_text(f"{now - 60000}\n")
    (home / "notices").unlink(missing_ok=True)
    return home, names


def event_of(case, group):
    """The command of claude-switch the event of CASE is, in GROUP, and its standard input."""
    event = case["event"]
    kind = event["type"]
    if kind == "check":
        return ("watch", "--open"), ""
    if kind == "refused":
        return ("hook",), json.dumps({"error": "rate_limit", "session_id": case["id"], "transcript_path": ""})
    if kind == "use":
        return ("use", event["entry"], "--json"), ""
    if kind == "rotation":
        return (("auto", "on", "--now") if event["on"] else ("auto", "off")) + ("--group", group, "--json"), ""
    if kind == "order":
        return ("order", "--group", group, *event["order"], "--json"), ""
    if kind == "default":
        return ("set", event["entry"], "--field", f"default_model={event.get('model') or ''}", "--json"), ""
    if kind == "enter":
        return ("group", "use", group, "--json"), ""
    raise ValueError(f"no command for the event {kind}")


def waiting_of(said, notices, list_model):
    """The model claude-switch says it waits for, from what it printed or a desktop notice: the model it names, the
    model of the list when it says no account has room at all, None when it waits for nothing."""
    for line in said.splitlines() + notices.splitlines():
        for start, end in (("No account that serves ", " has room now."), ("No account with room serves ", "\t")):
            if start in line:
                rest = line.split(start, 1)[1]
                return rest.split(end, 1)[0] if end in rest else rest.strip()
        if "No account has room now." in line or "No Claude account has room" in line:
            return list_model
    return None


def run_case(case, group, templates):
    """The differences between what CASE expects and what claude-switch did, in GROUP: [] when none."""
    try:
        home, _ = build(case, group, templates)
    except ValueError as error:
        return [f"setup: {error}"]
    command, stdin = event_of(case, group)
    status, said, answer = claude_switch(home, *command, stdin=stdin)
    notices = (home / "notices").read_text() if (home / "notices").exists() else ""
    words = said + ((answer or {}).get("message") or "")
    _, listed_text, listed = claude_switch(home, "list", "--json", "--all-groups")
    if listed is None:
        return [f"list --json: {listed_text.strip()[:300]}"]
    name_of = {account["id"]: account["name"] for account in listed["accounts"]}
    state = next(each for each in listed["groups"] if each["name"] == group)
    settings = json.loads((home / ".claude" / "settings.json").read_text())
    found = {
        "in_use": name_of.get(listed["active"], listed["active"]),
        "rotation": state["auto"],
        "model": settings.get("model"),
        "list_model": state["model"],
        "resolved": state["model_resolved"],
        "serving": [name_of.get(ident, ident) for ident in state["serving"]],
        "waiting": waiting_of(words, notices, state["model"]),
        "order": [account["name"] for account in listed["accounts"] if account.get("group", "own") == group],
    }
    expect = case["expect"]
    differs = [f"{key}: expected {expect.get(key)!r}, got {value!r}" for key, value in found.items()
               if expect.get(key) != value]
    if "defaults" in expect:
        defaults = {account["name"]: account.get("default_model") for account in listed["accounts"]
                    if account.get("kind") == "gateway-key" and account.get("group", "own") == group}
        if defaults != expect["defaults"]:
            differs.append(f"defaults: expected {expect['defaults']!r}, got {defaults!r}")
    error = ((answer or {}).get("error") or {}).get("code")
    if expect.get("refused") == "not-a-key":
        if error != "invalid" or status != 1:
            differs.append(f"refused: expected not-a-key, got exit {status} and {error!r}")
    elif expect.get("refused"):
        differs.append(f"refused: no command of claude-switch refuses {expect['refused']}")
    elif error is not None:
        differs.append(f"refused: expected none, got {error!r}: {said.strip()[:200]}")
    turned_off = "is off now, since you chose" in words
    if ("rotation-off" in (expect.get("notes") or [])) != turned_off:
        differs.append(f"notes: expected rotation-off {'rotation-off' in (expect.get('notes') or [])}, "
                       f"said {turned_off}")
    if not differs:
        shutil.rmtree(home, ignore_errors=True)
    return differs


def main():
    data = json.loads(CASES.read_text())
    # CLAUDE_SWITCH_CASES=claude-0001,claude-0007 runs those cases alone.
    chosen = {ident for ident in os.environ.get("CLAUDE_SWITCH_CASES", "").split(",") if ident}
    cases = [case for case in data["cases"] if "claude-switch" in case["for"] and (not chosen or case["id"] in chosen)]
    keys = {}
    for case in cases:
        for entry in case["list"]["entries"]:
            if entry["kind"] != "claude-ai":
                keys[entry["id"]] = entry["kind"]
    templates = {"own": template("own", keys), "proxy": template("proxy", keys)}
    runs = [(case, "own") for case in cases]
    runs += [(case, "proxy") for case in cases
             if all(entry["kind"] == "gateway-key" for entry in case["list"]["entries"])]
    jobs = int(os.environ.get("CLAUDE_SWITCH_TEST_JOBS") or min(8, os.cpu_count() or 1))
    passes = fails = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        results = pool.map(lambda run: (run, run_case(run[0], run[1], templates)), runs)
        for (case, group), differs in results:
            if differs:
                fails += 1
                print(f"FAIL {case['id']} in {group}, {case['title']}")
                for line in differs:
                    print(f"  {line}")
            else:
                passes += 1
    if not cases:
        fails += 1
        print(f"FAIL no case for claude-switch in {CASES}")
    leaked = [secret for secret in SECRETS if any(secret in output for output in OUTPUTS)]
    if leaked:
        fails += 1
        print("FAIL a secret in what claude-switch printed")
    else:
        passes += 1
    print(f"{passes} passed, {fails} failed ({len(cases)} cases of claude-switch, {len(runs)} runs)")
    if fails and os.environ.get("CLAUDE_SWITCH_KEEP_HOMES"):
        print(f"The HOMEs of the failed cases are in {T}")
    else:
        shutil.rmtree(T, ignore_errors=True)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
