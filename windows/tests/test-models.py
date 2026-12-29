#!/usr/bin/env python3
"""The models of each account in the Windows port, on Windows: a default model and rows of /model of a key's own, which
set changes and a switch writes, the person's own kept aside while a key is in use, own, which another program gives
claude-switch the person's own with, a default model of a claude.ai account, which model rotation starts new sessions
on, and what --dry-run answers without doing it, on a copy that goes. Every answer is checked against
docs/protocol.schema.json. On scratch profiles, with a stand-in claude and task scheduler: nothing real is touched.
tests/test-protocol.py and tests/test-model-sets.py hold the same in full. These run on Windows, and on Linux.
Usage: test-models.py [SCRIPT], windows/claude-switch.py by default."""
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
NO_WINDOW = subprocess.CREATE_NO_WINDOW if WINDOWS else 0
failures = []
passes = 0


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


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


root = pathlib.Path(tempfile.mkdtemp(prefix="claude-switch-models."))
try:
    bin_ = root / "bin"
    bin_.mkdir()
    fake = HERE / "fake-claude.py"
    if WINDOWS:
        (bin_ / "claude.cmd").write_text(f'@"{sys.executable}" "{fake}" %*\n', encoding="utf-8")
        (bin_ / "schtasks.cmd").write_text("@exit /b 0\n", encoding="utf-8")
    else:
        for name, text in (("claude", f'#!/bin/sh\nexec "{sys.executable}" "{fake}" "$@"\n'),
                           ("systemctl", "#!/bin/sh\nexit 0\n")):
            (bin_ / name).write_text(text, encoding="utf-8")
            (bin_ / name).chmod(0o755)
    # Nothing reaches the Anthropic API or a gateway: a request fails at once.
    clean = {key: value for key, value in os.environ.items() if not key.upper().startswith(("CLAUDE", "ANTHROPIC"))}
    clean.update(PATH=f"{bin_}{os.pathsep}{os.environ['PATH']}", FAKE_STATE=str(root), PYTHONDONTWRITEBYTECODE="1",
                 CLAUDE_SWITCH_ANTHROPIC_URL="http://127.0.0.1:9")
    # The check of an answer against the schema, from the suite of the protocol, whose own checks don't run here.
    source = (HERE / "test-protocol.py").read_text(encoding="utf-8")
    start, end = source.index("def errors_of("), source.index("\n\n\n", source.index("def valid("))
    tools = {"json": json, "SCHEMA": read(HERE.parent.parent / "docs" / "protocol.schema.json")}
    exec(source[start:end], tools)
    valid = tools["valid"]

    class Profile:
        """A scratch profile: a@example.com live, b@example.com kept, MODEL in settings.json."""

        def __init__(self, name, model="opus"):
            self.home = root / name
            self.store = self.home / ".claude-accounts"
            self.settings = self.home / ".claude" / "settings.json"
            self.aside = self.store / ".own-model"
            login = {"accessToken": "A-access", "refreshToken": "A-refresh", "expiresAt": FAR,
                     "refreshTokenExpiresAt": FAR, "scopes": ["user:inference", "user:profile"],
                     "subscriptionType": "max"}
            write(self.home / ".claude" / ".credentials.json", {"claudeAiOauth": login})
            write(self.home / ".claude.json", {"oauthAccount": {
                "emailAddress": "a@example.com", "accountUuid": "acct-a", "organizationUuid": "org-of-a-0000"},
                "hasCompletedOnboarding": True})
            write(self.store / "b@example.com_org-of-b.json", {"name": "", "login": {"claudeAiOauth": {
                **login, "accessToken": "B-access", "refreshToken": "B-refresh"}}, "oauthAccount": {
                    "emailAddress": "b@example.com", "accountUuid": "acct-b", "organizationUuid": "org-of-b-0000"}})
            write(self.settings, {"env": {"ENABLE_TOOL_SEARCH": "true"}, **({"model": model} if model else {})})
            share = self.home / ".local" / "share" / "claude-switch"
            share.mkdir(parents=True)
            shutil.copy2(HERE.parent / "usage.py", share / "usage.py")
            (share / "usage.py").chmod(0o755)

        def raw(self, *arguments, stdin=""):
            return subprocess.run(
                [sys.executable, "-I", str(SCRIPT), *arguments], input=stdin, capture_output=True, encoding="utf-8",
                errors="replace", timeout=180, cwd=self.home, creationflags=NO_WINDOW,
                env=dict(clean, HOME=str(self.home), USERPROFILE=str(self.home), APPDATA=str(self.home / "roaming"),
                         LOCALAPPDATA=str(self.home / "local")))

        def run(self, *arguments, stdin=""):
            """claude-switch ARGUMENTS --json: its exit status and its answer."""
            result = self.raw(*arguments, "--json", stdin=stdin)
            try:
                return result.returncode, json.loads(result.stdout)
            except ValueError:
                return result.returncode, None

        def key(self, name, *fields, group="proxy"):
            """Keeps the gateway key NAME with FIELDS, as another program adds it."""
            pairs = [part for field in ("base_url=https://gw.example", *fields) for part in ("--field", field)]
            return self.run("add", "--method", "gateway-key", "--name", name, "--group", group, *pairs,
                            stdin=f"sk-{name}-0123456789abcdef\n")

        def models(self):
            settings = read(self.settings)
            return settings.get("model"), settings.get("modelPicker")

        def env(self, name):
            return read(self.settings).get("env", {}).get(name)

        def on(self):
            """The token the machine is on: a key's, else the login's."""
            return self.env("ANTHROPIC_AUTH_TOKEN") or read(
                self.home / ".claude" / ".credentials.json")["claudeAiOauth"]["accessToken"]

        def pick(self, model, picker=None):
            """MODEL and PICKER in settings.json, as a /model or another program writes them."""
            settings = read(self.settings)
            for name, value in (("model", model), ("modelPicker", picker)):
                settings.pop(name, None)
                if value is not None:
                    settings[name] = value
            write(self.settings, settings)

        def stored(self, name):
            return read(self.store / f"key_{name}.json")

        def used(self, **weeks):
            """The weeks of the claude.ai accounts named, used that much, read a moment ago."""
            now = int(time.time() * 1000)
            for name, percent in weeks.items():
                write(self.store / ".usage" / f"{name}@example.com_org-of-{name}.json", {
                    "at": now, "source": "endpoint", "error": None, "window": None, "scoped": [],
                    "weekly": {"used": percent, "resets": now + 3 * 86400000}})

        def refused(self, name):
            now = int(time.time() * 1000)
            write(self.store / ".usage" / f"key_{name}.refused.json", {"until": now + 3600000, "reason": "budget",
                                                                       "at": now})

        def account(self, detail):
            """What list --json says of the account whose detail or name is DETAIL."""
            _, listed = self.run("list", "--all-groups")
            return next((account for account in listed["accounts"]
                         if detail in (account["detail"], account["name"])), {})

        def everything(self):
            """What a dry run must leave as it was."""
            files = [self.settings, self.home / ".claude" / ".credentials.json", self.home / ".claude.json",
                     *(path for path in self.store.rglob("*")
                       if path.name in (".auto", ".order", ".group", ".switched")),
                     *self.store.glob("*.json")]
            return {str(path): path.read_bytes() for path in files if path.is_file()}

    TIERS = ("default_opus_model=vertex_ai/claude-opus-5-5", "default_sonnet_model=vertex_ai/claude-sonnet-5-5",
             "default_haiku_model=vertex_ai/claude-haiku-5-5")
    SERVED = ["openai/gpt-6.2-sol", "vertex_ai/claude-opus-5-5", "vertex_ai/claude-sonnet-5-5"]
    PICKER = {"options": [{"model": "openai/gpt-6.2-sol", "label": "GPT-6.2 Sol",
                           "description": "Café, on the gateway"}]}

    # A key's default model and its rows of /model.
    p = Profile("model-sets")
    status, answer = p.key("ma", *TIERS, "default_model=openai/gpt-6.2-sol", f"models={json.dumps(SERVED)}",
                           f"model_picker={json.dumps(PICKER, ensure_ascii=False)}")
    ma = (answer or {}).get("account") or {}
    check("add with a default model, the models it serves and rows of /model: kept, as the schema says", lambda:
          status == 0 and valid(answer, "account-answer") and ma["default_model"] == "openai/gpt-6.2-sol"
          and ma["models"] == sorted(SERVED) and p.stored("ma")["model_picker"] == PICKER)
    status, answer = p.key("mb", *TIERS)
    mb = (answer or {}).get("account") or {}
    check("a key without models: its model names, no default", lambda: status == 0 and mb["default_model"] is None
          and mb["models"] == [f"vertex_ai/claude-{family}-5-5" for family in ("opus", "sonnet", "haiku")])

    # What an act would do, without doing it.
    before = p.everything()
    status, answer = p.run("use", "ma", "--dry-run")
    check("use --dry-run: the account and the model it would start, as the schema says", lambda: status == 0
          and valid(answer, "dry-run") and answer["changed"] is False
          and answer["would"] == {"account": ma["id"], "model": "openai/gpt-6.2-sol", "sessions": []})
    status, answer = p.run("set", "mb", "--field", "default_model=openai/gpt-6.2-sol", "--dry-run")
    check("set --dry-run on a key not in use: the machine and its model stay", lambda: status == 0
          and answer["would"]["model"] == "opus")
    for arguments in (("auto", "on", "--group", "proxy"), ("order", "--group", "proxy", mb["id"], ma["id"])):
        status, answer = p.run(*arguments, "--dry-run")
        check(f"{arguments[0]} --dry-run: answered", lambda: status == 0 and "would" in answer)
    status, answer = p.run("use", "nobody", "--dry-run")
    check("use --dry-run: the refusal the act would meet", lambda: status == 1
          and answer["error"]["code"] == "not-found")
    status, answer = p.run("list", "--dry-run")
    check("--dry-run with another command: a wrong call", lambda: status == 2 and answer["error"]["code"] == "usage")
    check("--dry-run: nothing changed, and no copy left", lambda: p.everything() == before
          and not list(p.store.glob(".dry-run.*")))

    # The switch, by hand.
    status, _ = p.run("use", "ma")
    check("by hand to a key with a default model: that model, its rows, its model names", lambda: status == 0
          and p.models() == ("openai/gpt-6.2-sol", PICKER) and p.env("ANTHROPIC_DEFAULT_MODEL") == "openai/gpt-6.2-sol"
          and p.env("ANTHROPIC_DEFAULT_OPUS_MODEL") == "vertex_ai/claude-opus-5-5")
    check("...the person's own model kept aside", lambda: read(p.aside) == {"model": "opus", "modelPicker": None})
    status, _ = p.run("use", "mb")
    check("by hand to a key without a default: the person's own model back, no rows, the other's default gone", lambda:
          status == 0 and p.models() == ("opus", None) and p.env("ANTHROPIC_DEFAULT_MODEL") == "")
    p.run("use", "ma")
    p.pick("vertex_ai/claude-sonnet-5-5", PICKER)
    p.run("list")
    check("a /model on the key in use: its default model, in the key and in settings.json", lambda:
          p.stored("ma")["env"]["ANTHROPIC_DEFAULT_MODEL"] == "vertex_ai/claude-sonnet-5-5"
          and p.env("ANTHROPIC_DEFAULT_MODEL") == "vertex_ai/claude-sonnet-5-5" and read(p.aside)["model"] == "opus")

    # set.
    status, answer = p.run("set", "ma", "--field", "default_model=openai/gpt-6.2-sol")
    check("set on the key in use: its new default model at once, as the schema says", lambda: status == 0
          and answer["changed"] and valid(answer, "account-answer") and p.models()[0] == "openai/gpt-6.2-sol")
    status, answer = p.run("set", "ma", "--field", "default_model=openai/gpt-6.2-sol")
    check("set again: nothing changed", lambda: status == 0 and answer["changed"] is False)
    status, _ = p.run("set", "ma", "--field", "model_picker=")
    check("set, a field emptied: its rows out of settings.json at once", lambda: status == 0 and p.models()[1] is None
          and "model_picker" not in p.stored("ma"))
    for arguments, code, name in ((("ma", "--field", "secret=x"), "usage", "a secret"),
                                  (("ma", "--field", "models=nope"), "invalid", "models that aren't JSON"),
                                  (("ma",), "usage", "no field"),
                                  (("nobody", "--field", "default_model=x"), "not-found",
                                   "an account it doesn't keep")):
        status, answer = p.run("set", *arguments)
        check(f"set, {name}: {code}", lambda: answer["error"]["code"] == code and valid(answer, "error"))
    status, _ = p.run("use", "a@example.com")
    check("back on a claude.ai account: the person's own model, no rows, nothing aside", lambda: status == 0
          and p.models() == ("opus", None) and not p.aside.exists())

    # Rotation starts new sessions on the model of the account it goes to, and leaves it where the machine stays.
    p.run("group", "use", "proxy")
    p.run("order", "--group", "proxy", "ma", "mb")
    p.run("use", "ma")
    status, _ = p.run("auto", "on", "--now", "--group", "proxy")
    check("auto on --now: the first with room and in use already: nothing moves, its model stays", lambda: status == 0
          and p.on() == "sk-ma-0123456789abcdef" and p.models()[0] == "openai/gpt-6.2-sol")
    p.refused("ma")
    status, answer = p.run("auto", "on", "--group", "proxy")
    check("that key used up: on the next with room, on what a switch by hand there starts", lambda: status == 0
          and p.on() == "sk-mb-0123456789abcdef" and p.models() == ("opus", None)
          and "Switched to mb" in answer["message"])
    p.refused("mb")
    status, answer = p.run("auto", "on", "--group", "proxy")
    _, listed = p.run("list", "--group", "proxy")
    check("nothing has room: the machine stays, says so, and list says the group waits", lambda: status == 0
          and p.on() == "sk-mb-0123456789abcdef" and "No account has room now." in answer["message"]
          and valid(listed, "list")
          and [group["waiting"] for group in listed["groups"] if group["name"] == "proxy"] == [""])

    # own: a program that wrote its own model in settings.json gives the person's.
    p = Profile("own-call")
    MINE = {"options": [{"model": "opus", "label": "Opus, mine"}]}
    THEIRS = {"options": [{"model": "openai/gpt-6.2-sol", "label": "GPT-6.2 Sol"}]}
    p.key("oa")
    p.pick("sonnet", THEIRS)
    give = ("--field", "model=opus", "--field", f"model_picker={json.dumps(MINE)}")
    status, answer = p.run("own", *give)
    check("own: the person's own model and rows, settings.json as it was, as the schema says", lambda: status == 0
          and valid(answer, "own") and answer["changed"] is True and p.models() == ("sonnet", THEIRS)
          and answer["own"] == {"model": "opus", "model_picker": MINE})
    check("own: the same values again change nothing", lambda: p.run("own", *give)[1]["changed"] is False)
    p.run("group", "use", "proxy")
    check("a key without rows of its own: the person's own kept aside, not the program's", lambda:
          read(p.aside) == {"model": "opus", "modelPicker": MINE} and p.models() == ("opus", None))
    status, answer = p.run("own", "--field", "model=haiku", "--dry-run")
    check("own --dry-run: what it would keep, nothing kept", lambda: status == 0 and valid(answer, "own")
          and answer["own"]["model"] == "haiku" and read(p.aside)["model"] == "opus")
    p.run("own", "--field", "model=haiku")
    p.run("use", "a@example.com")
    check("back on the claude.ai account: the model given, the person's rows", lambda: p.models() == ("haiku", MINE)
          and not p.aside.exists())
    check("own without a field: a wrong call", lambda: p.run("own")[1]["error"]["code"] == "usage")

    # A default model of a claude.ai account.
    p = Profile("account-models")
    write(p.store / ".anthropic.json", {"opus": "claude-opus-5-5", "sonnet": "claude-sonnet-5-5"})
    entry = p.account("a@example.com")
    check("list: a subscription offers the aliases of /model and the versions seen, and starts on the person's own "
          "model", lambda: {"opus", "sonnet", "haiku", "fable", "claude-opus-5-5"} <= set(entry["models"])
          and entry["default_model"] is None and entry["starts"] == "claude-opus-5-5")
    status, answer = p.run("set", "a@example.com", "--field", "default_model=sonnet")
    check("set on a subscription in use: its default model at once, the person's own kept aside", lambda: status == 0
          and answer["account"]["starts"] == "claude-sonnet-5-5" and p.models()[0] == "sonnet"
          and read(p.aside)["model"] == "opus")
    p.run("use", "b@example.com")
    check("a switch to a subscription without a default: the person's own model again", lambda: p.models()[0] == "opus"
          and not p.aside.exists() and p.account("a@example.com")["default_model"] == "sonnet")
    p.run("use", "a@example.com")
    check("a switch back to it: its default model", lambda: p.models()[0] == "sonnet")
    status, answer = p.run("set", "a@example.com", "--field", "default_model=vertex_ai/claude-opus-5-5")
    check("set on a subscription refuses a gateway's model", lambda: status == 1
          and answer["error"]["message"] == "a@example.com has no model vertex_ai/claude-opus-5-5.")

    # No model of the person's: nothing is written, and rotation onto a key with a default writes that key's own.
    p = Profile("no-model", model=None)
    untouched = lambda: p.models() == (None, None) and "model" not in read(p.settings) and not p.aside.exists()
    p.used(a=20, b=40)
    p.run("auto", "on")
    check("no model of the person's: auto on writes none", untouched)
    p.key("kd", "default_model=openai/gpt-6.2-sol", f"model_picker={json.dumps(PICKER)}", group="own")
    p.used(a=100, b=100)
    p.run("auto", "on")
    check("rotation onto a key with a default model: its default and rows, as a switch by hand there", lambda:
          p.on() == "sk-kd-0123456789abcdef" and p.models() == ("openai/gpt-6.2-sol", PICKER)
          and read(p.aside) == {"model": None, "modelPicker": None})
    p.used(b=40)
    p.run("auto", "on")
    check("...and rotation back to a subscription: the person's none again",
          lambda: p.on() == "B-access" and untouched())
finally:
    shutil.rmtree(root, ignore_errors=True)

print(f"{passes} passed, {len(failures)} failed")
sys.exit(1 if failures else 0)
