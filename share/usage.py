#!/usr/bin/env -S python3 -I
"""What each Claude account has left, the account the machine should be on, and whether a session is open.

A claude.ai account is read from the endpoint Claude Code's /usage reads, with the account's own access token.
Claude Code keeps its last reading of the account it is on in ~/.claude.json, which goes first while it is the
newer one. A gateway key is read from the /key/info of its gateway, LiteLLM's, with the key itself. A long-lived
token, from claude setup-token, can't read that endpoint: it's read from the anthropic-ratelimit-unified-* headers
the Anthropic API answers the smallest request with, one that asks for no output, made with the token itself. An
Anthropic API key has nothing to read: Anthropic gives out no remaining credit, so left says it's not readable, and
it counts as available until a request says otherwise. Nothing here sends a login anywhere but to the one that
issued it.

The readings are kept in ~/.claude-accounts/.usage, one file per account, and a refusal a session met beside it.
Only you can read them.

The week counts, and with --five-hour the 5-hour window of a plan too. The best account with room is the first one
with room in an order of your own, the file --saved names, one account file name a line: the accounts it names
come first, in its order, the others after them. Without one, or for the accounts it doesn't name, the order is by
kind, by default: ultra, a subscription with no 5-hour window, then key, an API or gateway key, then max, a
subscription with a 5-hour window (Max, Pro, Team). An account another program added last, as a fallback, comes after
all of those, until an order of your own names it. A long-lived token is the subscription it was made on, ultra or
max as its reading shows. Within a kind, the account the machine is on stays while it has room, so one runs out
before the next one starts. Among the others, what expires first goes first: the week that resets soonest, a gateway
budget that resets before one that doesn't, credit nobody can read last.

    usage.py sessions                     exit 0 when Claude Code has a session open here, 1 when not: one with its
                                          record in ~/.claude/sessions, or one whose waiter waits
    usage.py read [--max-age S] [--timeout S] FILE...
                                          read again the accounts whose reading is older than S seconds (300), a
                                          full one too: a limit reset can give it room before its reset time
    usage.py left [--five-hour] FILE...   FILE, a tab and what it has left, one line each
    usage.py order [--active FILE] [--order KIND,...] [--saved PATH] FILE...
                                          the accounts in the order the best one is taken from, one a line
    usage.py best [--hold FILE] [--active FILE] [--order KIND,...] [--saved PATH] [--five-hour] [--models] FILE...
                                          the account the machine should be on, exit 1 when none has room. With
                                          --models, among the accounts that serve the model of the list alone
    usage.py models [--active FILE] [--order KIND,...] [--saved PATH] FILE...
                                          the model of the list FILE... make, as JSON: the default model of its
                                          first account, a gateway key's, else the person's own, else opus; what it
                                          is exactly there; the accounts that serve it at that same version, each
                                          with the name it takes for it, "" where it writes none: the person's own
                                          model, or Claude Code's own default where no account gives one
    usage.py learn [--since MS]           keep what each tier of Claude Code resolves to on Anthropic's own
                                          accounts: the newest model of each tier the main thread of a running
                                          session asked for since MS, a time in milliseconds, under Anthropic's
                                          own name
    usage.py refuse FILE REASON [MESSAGE] FILE refused a session for REASON: rate_limit, billing_error, budget or
                                          authentication_failed. Prints why, as a phrase
    usage.py why [--five-hour] FILE       why FILE can't be used now, as a phrase, exit 1 when it can
    usage.py first [--five-hour] FILE...  the account that has room again first, and when
    usage.py accounts [--five-hour] FILE...
                                          what list --json says of each account, from the readings kept, as a JSON
                                          array: its kind, what a person reads of it, whether it has room and why
                                          not, its limits or its budget, when it was read, never a secret
    usage.py remote save [--model BEFORE] remember the running sessions before a switch to another claude.ai
                                          account, and which have Remote Control on, which the switch takes from
                                          them, and those Claude Code keeps no record of whose waiter waits. Bind
                                          Ctrl+X Ctrl+Q to /remote-control and Ctrl+X Ctrl+R to /after-switch in
                                          ~/.claude/keybindings.json, and write /after-switch, a skill of Claude
                                          Code, when it isn't there or is an earlier version's.
                                          With --model, once the machine left a gateway for a claude.ai login or a
                                          long-lived token, remember every running session for restore to move off
                                          the gateway's model, with BEFORE, the model of settings.json before the
                                          switch, and the one settings.json has now
    usage.py remote restore               run /remote-control in each session that had it once Claude Code dropped
                                          Remote Control there and turned it off, and the session takes keys: at its
                                          prompt, idle or with a command of its own running in the background, or
                                          busy with a turn, which goes on. Press Ctrl+X Ctrl+Q at its prompt in its
                                          tmux pane, or have the claude-switch-remote service press it outside tmux.
                                          In tmux, type /remote-control and its name instead at the empty prompt of
                                          a session at its prompt that was given one, so Remote Control keeps it, and
                                          close with Escape the dialog of Remote Control the key opened anyway.
                                          Elsewhere rename a session that was given a name on claude.ai once Remote
                                          Control is back, with the login of the account the machine is on.
                                          After a switch that left a gateway, move each session on a model only the
                                          gateway serves to the alias of its family a login serves, opus, fable,
                                          sonnet or haiku, or default: type /model and the alias at its empty prompt
                                          in its tmux pane, Yes in the dialog Claude Code opens first while the
                                          conversation is cached, or have the service do it outside tmux, then put
                                          back the model of settings.json, which /model changes too.
                                          Then hand /after-switch to the waiter of every session at its prompt, or
                                          press Ctrl+X Ctrl+R the same way where no waiter waits, so it shows its last
                                          reply again, or carries on with the work a usage limit stopped, and after a
                                          switch that only left a gateway in a session an error stopped since. A
                                          session known by its waiter alone gets it once an error stopped its turn.
                                          Answer Claude Code's question about the account, when it names two
                                          accounts kept here, as the user would: Continue, and don't ask again, then
                                          Continue, in tmux on what the pane shows, outside tmux through the
                                          service, which reads what the session draws. Prints back, lost or told, a
                                          tab and the name of each session, and stuck where the gateway's model
                                          stays, exit 1 when another restore runs
    usage.py remote held [--all]          the sessions with Remote Control on that restore can't reach, outside tmux
                                          without the service, or with --all every one: Remote Control can't run on
                                          a long-lived token. One name a line, exit 1 when there are none
"""
import argparse
import concurrent.futures
import datetime
import errno
import fcntl
import hashlib
import json
import math
import os
import pathlib
import re
import socket
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HOME = pathlib.Path.home()
STORE = HOME / ".claude-accounts"
USAGE = STORE / ".usage"
CLAUDE_JSON = HOME / ".claude.json"
CREDENTIALS = HOME / ".claude" / ".credentials.json"
SESSIONS = HOME / ".claude" / "sessions"
# Where the usage of a claude.ai account is read, and a session of Remote Control renamed. Never ANTHROPIC_BASE_URL: a
# gateway must not get a login.
ANTHROPIC = (os.environ.get("CLAUDE_SWITCH_ANTHROPIC_URL") or "https://api.anthropic.com").rstrip("/")
AGENT = "claude-switch"
# The entries of a gateway key, as claude-switch keeps them: the credential, the URL, the headers, and every model name
# Claude Code reads.
MODEL_ENV = ("ANTHROPIC_MODEL", "ANTHROPIC_SMALL_FAST_MODEL", "ANTHROPIC_DEFAULT_MODEL") + tuple(
    f"{name}{part}" for name in ("ANTHROPIC_DEFAULT_HAIKU_MODEL", "ANTHROPIC_DEFAULT_SONNET_MODEL",
                                 "ANTHROPIC_DEFAULT_OPUS_MODEL", "ANTHROPIC_DEFAULT_FABLE_MODEL",
                                 "ANTHROPIC_CUSTOM_MODEL_OPTION")
    for part in ("", "_NAME", "_DESCRIPTION", "_SUPPORTED_CAPABILITIES")) + ("CLAUDE_CODE_AUTO_MODE_MODEL",)
KEY_ENV = ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "ANTHROPIC_CUSTOM_HEADERS",
           "CLAUDE_CODE_OAUTH_TOKEN") + MODEL_ENV
# What a long-lived token is read with: the headers of a request to the Anthropic API that asks for no output, which the
# API takes from a token of Claude Code only with Claude Code's system prompt. The model is the smallest, the next one
# when the API retired it.
PROBE_MODELS = tuple(dict.fromkeys(filter(None, (os.environ.get("CLAUDE_SWITCH_PROBE_MODEL"), "claude-haiku-5-5",
                                                 "claude-haiku-4-5"))))
CLAUDE_CODE = "You are Claude Code, Anthropic's official CLI for Claude."
UNIFIED = "anthropic-ratelimit-unified-"
ULTRA_TIER = "default_claude_max_20x"
# The kinds of account, in the order they rank by default.
KINDS = ("ultra", "key", "max")
# How long a refusal holds when nothing says when it ends.
MINUTE = 60 * 1000
HOLDS = {"limit": 15 * MINUTE, "rate": 5 * MINUTE, "credit": 24 * 60 * MINUTE, "budget": 60 * MINUTE,
         "sign-in": 60 * MINUTE}
# The sessions a switch took Remote Control from, and how far bringing it back went.
REMOTE = STORE / ".remote.json"
# In seconds: how long a session has to drop Remote Control after the switch, which Claude Code does within seconds,
# how long it has to be back once /remote-control was run, and how long a session is waited for to take the key, the
# time it waits on you aside. It's run 3 times at most: a dialog can be open when the key is pressed outside tmux,
# where nothing shows it.
REMOTE_DROP = float(os.environ.get("CLAUDE_SWITCH_REMOTE_DROP") or 60)
REMOTE_BACK = float(os.environ.get("CLAUDE_SWITCH_REMOTE_BACK") or 30)
REMOTE_WAIT = float(os.environ.get("CLAUDE_SWITCH_REMOTE_WAIT") or 900)
REMOTE_TRIES = 3
# Where the waiter of each Claude Code process, share/wake.sh, which Claude Code runs at the start of each session and
# at the end of each turn, keeps its record and the FIFO it waits on for /after-switch: PID-START.json, PID-START.fifo.
WAKE = STORE / ".wake"
# The words of /after-switch a waiter gets, at most, in bytes: below PIPE_BUF, they go in one write.
WORDS_MAX = 3800
# How long Remote Control is back before /after-switch goes: the new connection uploads the conversation first.
REMOTE_SETTLE = float(os.environ.get("CLAUDE_SWITCH_REMOTE_SETTLE") or 5)
# How long after the drop the key goes: Claude Code keeps Remote Control on for 10 seconds after it dropped it, and
# until then /remote-control opens a dialog that says it isn't connected, with this line, which the session waits on.
REMOTE_OFF = float(os.environ.get("CLAUDE_SWITCH_REMOTE_OFF") or 15)
DIALOG = "Remote Control isn't connected."
# Claude Code's question when a session goes on with another account than the one it started on, 2.1.337 and later:
# its title, the lines that name both accounts, its rows, among them the one that goes on and keeps the answer, and
# the title and rows of the confirmation that row opens. It turns Remote Control off, opens on Exit Claude Code, and
# Esc exits.
QUESTION = "This session belongs to another "
STARTED, LOGGED = "Started as ", "Logged in as "
QUESTION_ROWS = ("Exit Claude Code", "Change login")
KEEP_ANSWER = "Continue, and don't ask again for "
CONFIRMATION = "Continue this session as "
GO_ON, GO_BACK = "Continue", "Go Back"
EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\w")
# What a session that waits records in waitingFor while a dialog of its own is open, the one the key of Remote Control
# opens too early for one. Anything else, a permission prompt or a question, waits on you.
OPEN_DIALOG = "dialog open"
# The statuses of a session that waits at its prompt: idle, or shell, which Claude Code records instead while a command
# it started in the background runs, a Monitor or a background Bash.
AT_PROMPT = ("idle", "shell")
# A name typed after /remote-control: letters, digits, spaces and - _ . alone. Another character could open a
# completion at the prompt, which Enter would take, or end the command of tmux that types it, as a ; at its end does.
TYPABLE_NAME = re.compile(r"[\w .-]{1,100}")
# The id Claude Code records for the session of Remote Control, which goes in the path of a rename.
BRIDGE_ID = re.compile(r"session_[A-Za-z0-9]{1,100}")
# The statuses of a session that takes the key of /remote-control: at its prompt, or busy with a turn, where Claude
# Code runs /remote-control at once and the turn goes on. A session that waits on a dialog, a permission prompt for
# one, has its keys there.
TAKES_KEY = AT_PROMPT + ("busy",)
# The prompt of Claude Code, where the cursor waits when nothing is typed.
PROMPTS = (chr(0x276F), ">")
# The keys that run /remote-control and /after-switch in the Chat context of Claude Code, whatever is typed at the
# prompt, and do nothing elsewhere. Claude Code reads its keybindings again when the file changes.
KEYBINDINGS = HOME / ".claude" / "keybindings.json"
CHORD = "ctrl+x ctrl+q"
COMMAND = "command:remote-control"
TELL = "ctrl+x ctrl+r"
BINDINGS = {CHORD: COMMAND, TELL: "command:after-switch"}
# What every running session gets once a switch to another claude.ai account is done, a few seconds after Remote
# Control is back where it was on: a skill of Claude Code, which runs it as a prompt typed by the user. Claude Code
# reads a new skill in the sessions already open too. A session a usage limit stopped, cut off or wrapped up early
# with work left, carries on with that work: Claude Code continues such a task on its own only once that limit resets,
# and its wrap-up ends with a reply, which the earlier text had the session send again instead (08/12/2026).
MESSAGE = HOME / ".claude" / "skills" / "after-switch" / "SKILL.md"
MESSAGE_TEXT = """---
description: What claude-switch sends to each running session once it moved this machine to another Claude account
disable-model-invocation: true
---

claude-switch moved this machine to another Claude account, so a usage limit of the account it left doesn't stop
you anymore. If Remote Control was on here, it reconnected under that account, so the Claude app may be missing your
last reply.

If a usage limit stopped your last turn with work still to do, whether it cut you off or you wrapped up early with a
summary of what's left, carry on with that work now, from where it stopped, as if the limit had reset. Do the same
if an error stopped it. If it ended with a reply and nothing was left to do, send that reply again in full, as it
was, without running anything. If I interrupted you, don't carry on: just say where you stopped. If there is nothing
to repeat yet, say so in one line.
"""
# The texts earlier versions wrote, by their SHA-256, which a switch replaces with this one. One the user changed stays
# as it is.
EARLIER_MESSAGES = {"25d2d7ee3973259294e9cbaa9d8698e1f42c55cc5c0e9edad87374dcadea8ec6"}
# The claude-switch-remote service, which runs as root: only root can press a key in a session outside tmux.
REMOTE_SOCKET = os.environ.get("CLAUDE_SWITCH_REMOTE_SOCKET") or "/run/claude-switch-remote.sock"
# Once the machine left a gateway for a claude.ai login or a long-lived token, a running session on a model only the
# gateway serves moves to the model of its family the login serves, as the model of settings.json does: /model and its
# alias, typed at the session's prompt. Claude Code keeps a session's model whatever settings.json says (2.1.345). The
# aliases it resolves itself stay, and so do Anthropic's claude- models. The alias goes without [1m]: Opus 5.5 and
# Sonnet 5.5 have the longer context of their own, and what is typed stays letters, which no dialog takes for an answer.
FAMILIES = ("opus", "fable", "sonnet", "haiku")
ALIASES = ("default", "best", "opusplan") + FAMILIES
SETTINGS = HOME / ".claude" / "settings.json"
PROJECTS = HOME / ".claude" / "projects"
SESSION_ID = re.compile(r"[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}")
COMMAND_ARGS = re.compile(r"<command-args>(.*?)</command-args>", re.S)
# How much of the end of a transcript is read for the last request of its conversation.
TRANSCRIPT_TAIL = 4 * 1024 * 1024
# What Claude Code 2.1.337 and later say once /model switched, in the session and its transcript, and the dialog it opens
# first while the conversation is cached for the model it leaves: its title, and its first row, chosen, which goes on.
MODEL_SET = "Set model to"
MODEL_QUESTION = "Switch model?"
MODEL_YES = re.compile(r"(?:\d+\. )?Yes, switch to \S")


def now_ms():
    return int(time.time() * 1000)


def load(path):
    try:
        data = json.loads(pathlib.Path(path).read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def write_private(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as handle:
        handle.write(json.dumps(data))
    os.replace(temporary, path)


def reading_path(file):
    return USAGE / f"{pathlib.Path(file).stem}.json"


def refusal_path(file):
    return USAGE / f"{pathlib.Path(file).stem}.refused.json"


def number(value):
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def epoch_ms(value):
    """The time an ISO 8601 date names, in milliseconds, None when it names none."""
    if not isinstance(value, str) or not value:
        return None
    text = value.strip().replace("Z", "+00:00").replace("z", "+00:00")
    # Python before 3.11 takes 3 or 6 digits of a second only.
    if "." in text:
        head, _, rest = text.partition(".")
        digits = len(rest) - len(rest.lstrip("0123456789"))
        text = f"{head}.{(rest[:digits] + '000000')[:6]}{rest[digits:]}"
    try:
        moment = datetime.datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.timezone.utc)
    return int(moment.timestamp() * 1000)


def is_key(account):
    return account.get("kind") == "key"


def is_token(account):
    """True for a long-lived token, from claude setup-token, which a key account keeps in CLAUDE_CODE_OAUTH_TOKEN: the
    login of a claude.ai subscription, which Claude Code takes after a gateway token or an API key."""
    env = key_env(account) if is_key(account) else {}
    return "CLAUDE_CODE_OAUTH_TOKEN" in env and not (env.get("ANTHROPIC_AUTH_TOKEN") or env.get("ANTHROPIC_API_KEY"))


def key_env(account):
    env = account.get("env") if isinstance(account.get("env"), dict) else {}
    return {name: value for name, value in env.items() if name in KEY_ENV and isinstance(value, str) and value}


def gateway_of(account):
    """The URL of the gateway a key goes to, None for an Anthropic API key or a key in headers only."""
    env = key_env(account)
    base = env.get("ANTHROPIC_BASE_URL")
    if not base or not (env.get("ANTHROPIC_AUTH_TOKEN") or env.get("ANTHROPIC_API_KEY")) or anthropic_url(base):
        return None
    return base.rstrip("/")


def anthropic_url(base):
    host = urllib.parse.urlsplit(base).hostname or ""
    return host == "api.anthropic.com" or host.endswith(".anthropic.com")


def anthropic_api_key(account):
    """True for a key that goes to the Anthropic API itself, whose credit no API gives out."""
    base = key_env(account).get("ANTHROPIC_BASE_URL")
    return is_key(account) and (not base or anthropic_url(base))


def label(account):
    if is_key(account):
        return account.get("name") or "a gateway key"
    return account.get("name") or (account.get("oauthAccount") or {}).get("emailAddress") or "an account"


def when(moment):
    """A time to come, as a person reads it: 17:20 today, Fri 22:00 this week, 01/12 later."""
    local = datetime.datetime.fromtimestamp(moment / 1000)
    days = (local.date() - datetime.date.today()).days
    if days <= 0:
        return local.strftime("%H:%M")
    if days < 7:
        return local.strftime("%a %H:%M")
    return local.strftime("%d/%m")


def get_json(url, headers, timeout):
    request = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "application/json", **headers})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read(1_000_000))


def failure(error):
    if isinstance(error, urllib.error.HTTPError):
        return f"HTTP {error.code}"
    if isinstance(error, (urllib.error.URLError, OSError)):
        return "no answer"
    return "an answer it can't read"


def parse_usage(data):
    """The week, the 5-hour window and the scoped weekly limits, from what the usage endpoint answers. A limit
    is {used: percent, resets: ms}. The window is None when the account has none: a verified Ultra account."""
    if not isinstance(data, dict):
        raise ValueError("not an object")
    weekly = window = None
    scoped = []
    limits = data.get("limits")
    if isinstance(limits, list):
        for limit in limits:
            if not isinstance(limit, dict):
                continue
            entry = {"used": number(limit.get("percent")), "resets": epoch_ms(limit.get("resets_at"))}
            kind = limit.get("kind")
            if kind == "weekly_all":
                weekly = entry
            elif kind == "session":
                window = entry
            elif kind == "weekly_scoped":
                model = ((limit.get("scope") or {}).get("model") or {}) if isinstance(limit.get("scope"), dict) else {}
                entry["name"] = model.get("display_name") or model.get("id") or "a model"
                scoped.append(entry)
    if weekly is None and isinstance(data.get("seven_day"), dict):
        weekly = {"used": number(data["seven_day"].get("utilization")),
                  "resets": epoch_ms(data["seven_day"].get("resets_at"))}
    if not isinstance(limits, list) and isinstance(data.get("five_hour"), dict):
        window = {"used": number(data["five_hour"].get("utilization")),
                  "resets": epoch_ms(data["five_hour"].get("resets_at"))}
    if weekly is None or weekly["used"] is None:
        raise ValueError("no week in it")
    return {"weekly": weekly, "window": window, "scoped": scoped}


def claude_cache(account):
    """Claude Code's own last reading of ACCOUNT, with the time it was taken, or None."""
    config = load(CLAUDE_JSON) or {}
    cached = config.get("cachedUsageUtilization")
    uuid = (account.get("oauthAccount") or {}).get("accountUuid")
    if not isinstance(cached, dict) or not uuid or cached.get("accountUuid") != uuid:
        return None
    try:
        reading = parse_usage(cached.get("utilization"))
    except ValueError:
        return None
    at = cached.get("fetchedAtMs")
    return (int(at), reading) if isinstance(at, (int, float)) else None


def read_claude(account, timeout):
    login = (account.get("login") or {}).get("claudeAiOauth") or {}
    token = login.get("accessToken")
    if not token or (login.get("expiresAt") or 0) <= now_ms() + MINUTE:
        raise LookupError("its access token ran out, the refresh renews it")
    data = get_json(f"{ANTHROPIC}/api/oauth/usage", {"Authorization": f"Bearer {token}",
                                                      "anthropic-beta": "oauth-2025-04-20"}, timeout)
    return parse_usage(data)


def custom_headers(env):
    headers = {}
    for line in env.get("ANTHROPIC_CUSTOM_HEADERS", "").splitlines():
        name, _, value = line.partition(":")
        if name.strip() and value.strip():
            headers[name.strip()] = value.strip()
    return headers


def temporary_increase(info):
    """The temporary increase of a key's budget, as (USD, the moment it ends in ms), (0.0, None) when there's none.
    LiteLLM keeps it in the key's metadata, temp_budget_increase until temp_budget_expiry, a time in UTC when it names
    no zone, and adds it to max_budget until then, while /key/info goes on giving max_budget without it."""
    metadata = info.get("metadata") if isinstance(info.get("metadata"), dict) else {}
    increase = number(metadata.get("temp_budget_increase"))
    ends = epoch_ms(metadata.get("temp_budget_expiry"))
    return (increase, ends) if increase and ends else (0.0, None)


def read_gateway(account, timeout):
    env = key_env(account)
    base = gateway_of(account)
    token = env.get("ANTHROPIC_AUTH_TOKEN") or env.get("ANTHROPIC_API_KEY")
    headers = {**custom_headers(env), "Authorization": f"Bearer {token}"}
    if "ANTHROPIC_AUTH_TOKEN" not in env:
        headers["x-api-key"] = token
    parts = urllib.parse.urlsplit(base)
    urls = [f"{base}/key/info"]
    origin = f"{parts.scheme}://{parts.netloc}/key/info"
    if origin not in urls:
        urls.append(origin)
    for url in urls:
        try:
            data = get_json(url, headers, timeout)
        except urllib.error.HTTPError as error:
            if error.code == 404 and url != urls[-1]:
                continue
            raise
        info = data.get("info") if isinstance(data, dict) else None
        if not isinstance(info, dict):
            raise ValueError("no key info in it")
        increase, ends = temporary_increase(info)
        return {"budget": {"spend": number(info.get("spend")) or 0.0, "max": number(info.get("max_budget")),
                           "resets": epoch_ms(info.get("budget_reset_at")), "blocked": bool(info.get("blocked")),
                           "increase": increase, "increaseEnds": ends}}
    raise ValueError("no key info")


def parse_unified(headers):
    """The week, the 5-hour window and the weekly limits of models, shaped as parse_usage shapes them, from the
    anthropic-ratelimit-unified-* headers the Anthropic API answers a subscription with: for each window, 7d, 5h or
    7d_MODEL, its utilization, a fraction, its reset, in seconds, and its status, rejected once it's used up."""
    windows = {}
    for name, value in headers.items():
        name = name.lower()
        if name.startswith(UNIFIED):
            window, _, field = name[len(UNIFIED):].rpartition("-")
            windows.setdefault(window, {})[field] = str(value).strip()

    def limit(fields):
        used = number(fields.get("utilization"))
        used = None if used is None else used * 100
        if fields.get("status") == "rejected":
            used = max(used or 0.0, 100.0)
        resets = number(fields.get("reset"))
        return {"used": used, "resets": int(resets * 1000) if resets else None}

    weekly = limit(windows["7d"]) if "7d" in windows else None
    if weekly is None or weekly["used"] is None:
        raise ValueError("no week in it")
    scoped = [{**limit(fields), "name": window[3:].replace("_", " ").capitalize()}
              for window, fields in sorted(windows.items()) if window.startswith("7d_") and len(window) > 3]
    return {"weekly": weekly, "window": limit(windows["5h"]) if "5h" in windows else None, "scoped": scoped}


def post_headers(url, body, headers, timeout):
    """The headers of the answer to a POST of BODY, as JSON."""
    request = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                     headers={"User-Agent": AGENT, "Accept": "application/json",
                                              "Content-Type": "application/json", **headers})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        response.read(1_000_000)
        return response.headers


def with_organization(headers):
    """parse_unified's reading of HEADERS, with the organization the token belongs to, which every answer of the
    Anthropic API names in anthropic-organization-id: the one of the claude.ai account claude setup-token signed in."""
    return {**parse_unified(headers), "organization": headers.get("anthropic-organization-id") or None}


def read_token(account, timeout):
    """What the subscription of a long-lived token has left. Its token may not read the usage endpoint, so it asks the
    Anthropic API for no output, which costs a few tokens of input, and reads the headers of the answer. A limit used
    up answers 429, with the same headers. The request goes to the Anthropic API alone, the one that issued the
    token, never to a gateway. A model the API retired gives way to the next one."""
    headers = {"Authorization": f"Bearer {key_env(account)['CLAUDE_CODE_OAUTH_TOKEN']}",
               "anthropic-version": "2023-06-01", "anthropic-beta": "oauth-2025-04-20"}
    for model in PROBE_MODELS:
        body = {"model": model, "max_tokens": 0, "system": [{"type": "text", "text": CLAUDE_CODE}],
                "messages": [{"role": "user", "content": "hi"}]}
        try:
            return with_organization(post_headers(f"{ANTHROPIC}/v1/messages", body, headers, timeout))
        except urllib.error.HTTPError as error:
            if error.code == 429:
                try:
                    return with_organization(error.headers)
                except ValueError:
                    raise error from None
            if error.code != 404 or model == PROBE_MODELS[-1]:
                raise
    raise ValueError("no model to ask")


def spent(limit, now):
    """When LIMIT, a week or a 5-hour window, has room again once it's used up, None while it has room or after its
    reset. One used up that says no reset waits a quarter of an hour."""
    if limit and limit.get("used") is not None and limit["used"] >= 100:
        if limit.get("resets") is None or limit["resets"] > now:
            return limit.get("resets") or now + HOLDS["limit"]
    return None


def budget_cap(budget, now):
    """What a gateway key may spend in its period now, None when it has no budget: its budget, with the temporary
    increase its gateway adds until the increase ends."""
    if not budget or budget.get("max") is None:
        return None
    ends = budget.get("increaseEnds")
    if budget.get("increase") and ends and ends > now:
        return budget["max"] + budget["increase"]
    return budget["max"]


def full_until(reading, now, window=False):
    """When a reading says the account has room again, None when it has room now. With WINDOW, a 5-hour window used
    up counts as the week does, and the later of the two says when."""
    if not reading:
        return None
    untils = [spent(reading.get("weekly"), now), spent(reading.get("window"), now) if window else None]
    budget = reading.get("budget")
    cap = budget_cap(budget, now)
    if budget and (budget.get("blocked") or (cap is not None and budget["spend"] >= cap)):
        if budget.get("resets") is None or budget["resets"] > now:
            untils.append(budget.get("resets") or now + HOLDS["budget"])
    return max((until for until in untils if until), default=None)


def reset_since(reading, now):
    """True when a limit the reading knows has reset since it was taken: what it says is over."""
    at = reading.get("at") or 0
    for entry in (reading.get("weekly"), reading.get("window"), reading.get("budget")):
        if entry and entry.get("resets") and at < entry["resets"] <= now:
            return True
    return False


def read_one(file, account, previous, timeout):
    """Reads FILE from its endpoint, its gateway or the headers of the API. A reading that fails keeps what was known,
    and says why."""
    now = now_ms()
    reading = dict(previous)
    try:
        if is_token(account):
            reading.update(read_token(account, timeout), at=now, source="headers", error=None, rejected=None)
        elif is_key(account):
            reading.update(read_gateway(account, timeout), at=now, source="gateway", error=None)
        else:
            reading.update(read_claude(account, timeout), at=now, source="endpoint", error=None)
    except LookupError as error:
        reading.update(error=str(error), errorAt=now)
    except Exception as error:
        reading.update(error=failure(error), errorAt=now)
        if is_token(account) and isinstance(error, urllib.error.HTTPError) and error.code in (401, 403):
            # The API refused the token itself: revoked, past its year, or its plan ended. key renew gives a new one.
            reading["rejected"] = now
    write_private(reading_path(file), reading)


def latest(file, account):
    """The reading of FILE, with Claude Code's own when that one is newer, which costs nothing."""
    reading = load(reading_path(file)) or {}
    cached = None if is_key(account) else claude_cache(account)
    if cached and cached[0] > (reading.get("at") or 0):
        reading = {**reading, **cached[1], "at": cached[0], "source": "claude", "error": None}
        write_private(reading_path(file), reading)
    return reading


def command_read(arguments):
    now = now_ms()
    jobs = []
    for file in arguments.files:
        account = load(file)
        if account is None or (is_key(account) and not is_token(account) and gateway_of(account) is None):
            continue
        previous = latest(file, account)
        newest = max(previous.get("at") or 0, previous.get("errorAt") or 0)
        if now - newest < arguments.max_age * 1000 and not reset_since(previous, now):
            continue
        jobs.append((file, account, previous))
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda job: read_one(*job, arguments.timeout), jobs))
    return 0


def limit_of(reading, name):
    """The limit of READING that NAME names: weekly, window, or model:NAME for the weekly limit of a model."""
    if name in ("weekly", "window"):
        return reading.get(name)
    if isinstance(name, str) and name.startswith("model:"):
        return next((entry for entry in reading.get("scoped") or [] if entry.get("name") == name[6:]), None)
    return None


def room_again(refusal, reading, now):
    """True when every limit that stopped the account, as REFUSAL names them, has room in READING, taken after the
    refusal: a limit reset gave them back before their reset time, or the gateway gave a key's budget room again, a
    temporary increase or a higher budget."""
    names = refusal.get("limits")
    if names is None and refusal.get("reason") == "budget":
        # A refusal for a budget an earlier claude-switch wrote, which named nothing: the key's own budget, most likely.
        names = ["budget"]
    if not isinstance(names, list) or not names or not reading:
        return False
    if (reading.get("at") or 0) <= (refusal.get("at") or 0):
        return False
    for name in names:
        if name == "budget":
            if not reading.get("budget") or full_until({"budget": reading["budget"]}, now) is not None:
                return False
            continue
        entry = limit_of(reading, name)
        if not entry or entry.get("used") is None or entry["used"] >= 100:
            return False
    return True


def refused_until(file, now):
    """The refusal a session met on FILE while it holds: until the time it names, or until a reading shows the limits
    that stopped the account with room again."""
    refusal = load(refusal_path(file))
    if refusal and isinstance(refusal.get("until"), (int, float)) and refusal["until"] > now:
        return None if room_again(refusal, load(reading_path(file)), now) else refusal
    return None


def signed_out(account, now, reading=None):
    """True for an account whose login is no more: a claude.ai account signed out or past the end of its sign-in, a
    long-lived token the API refused at its last READING."""
    if is_key(account):
        return is_token(account) and bool((reading or {}).get("rejected"))
    login = (account.get("login") or {}).get("claudeAiOauth") or {}
    ends = login.get("refreshTokenExpiresAt") or 0
    return bool(account.get("dead")) or not login.get("refreshToken") or (0 < ends < now)


def no_window(account, reading):
    """True for a subscription without a 5-hour window: an Ultra plan, or one whose reading shows none. An Ultra
    account that isn't verified yet keeps a window, which a refusal then says."""
    tier = ((account.get("oauthAccount") or {}).get("organizationRateLimitTier")
            or ((account.get("login") or {}).get("claudeAiOauth") or {}).get("rateLimitTier"))
    if tier == ULTRA_TIER:
        return True
    return bool(reading and reading.get("weekly") is not None and reading.get("window") is None)


def kind_of(account, reading):
    if is_key(account) and not is_token(account):
        return "key"
    return "ultra" if no_window(account, reading) else "max"


def parse_order(text):
    """The kinds in the order TEXT gives them, the ones it leaves out after, in their own order."""
    order = []
    for kind in (part.strip().lower() for part in (text or "").split(",")):
        if kind in KINDS and kind not in order:
            order.append(kind)
    return order + [kind for kind in KINDS if kind not in order]


def rank(file, account, reading, now, order=KINDS, active=None):
    """(the place of its kind in the order, then whether the machine is on it, then what expires first) for an
    account with room, smaller first."""
    place = (order.index(kind_of(account, reading)), 0 if active is not None and file == active else 1)
    if is_key(account) and not is_token(account):
        budget = (reading or {}).get("budget")
        if budget and budget.get("max") is not None:
            expires = (0, budget["resets"]) if budget.get("resets") else (1, 0)
        elif budget:
            expires = (2, 0)
        else:
            # A gateway that gave no budget yet, before credit nobody can read.
            expires = (3, 0) if gateway_of(account) else (4, 0)
        return place + expires + (pathlib.Path(file).name,)
    weekly = (reading or {}).get("weekly") or {}
    resets = weekly.get("resets")
    expires = (0, resets, weekly.get("used") or 0) if resets and resets > now else (1, 0, 0)
    return place + expires + (pathlib.Path(file).name,)


def stopped_until(file, now, window=False):
    """When the subscription FILE is a login of has room again by what FILE met or read, None while it has room: a
    limit a session met there, or a reading that shows it used up. A sign-in refused there stops that login alone."""
    untils = [full_until(load(reading_path(file)), now, window)]
    refusal = refused_until(file, now)
    if refusal and refusal.get("reason") != "authentication_failed":
        untils.append(refusal["until"])
    return max((until for until in untils if until), default=None)


def usable(file, account, now, window=False, shared=()):
    """True when FILE can take requests now. SHARED are the other logins of its subscription: what stops the
    subscription there stops FILE too, a sign-in that ended there doesn't."""
    reading = load(reading_path(file))
    if signed_out(account, now, reading) or refused_until(file, now):
        return False
    if full_until(reading, now, window) is not None:
        return False
    return not any(stopped_until(other, now, window) for other in shared)


def backups_of(files, accounts):
    """The long-lived tokens among FILES kept as the backup of a claude.ai account among them, each with the file of
    that account: the same subscription, as backup_of says, the account's id."""
    by_id = {}
    for file in files:
        account = accounts.get(file) or {}
        if account and not is_key(account) and isinstance(account.get("id"), str) and account["id"]:
            by_id[account["id"]] = file
    return {file: by_id[(accounts.get(file) or {}).get("backup_of")] for file in files
            if is_token(accounts.get(file) or {}) and (accounts.get(file) or {}).get("backup_of") in by_id}


def sharers(files, accounts):
    """For each of FILES, the other logins of its subscription among them: a backup and the account it backs up."""
    found = {}
    for token, account in backups_of(files, accounts).items():
        found.setdefault(token, []).append(account)
        found.setdefault(account, []).append(token)
    return found


def saved_order(path):
    """The account file names an order of your own lists, in its order: none without the file or with nothing in
    it."""
    try:
        text = pathlib.Path(path).read_text() if path else ""
    except OSError:
        return []
    return [name.strip() for name in text.splitlines() if name.strip()]


def prioritized(files, accounts, now, order, active, saved):
    """FILES in the order the best account is taken from: the ones SAVED names first, in its order, whatever their
    kind and whichever the machine is on, then the others as rank puts them, those added last after them all."""
    place = {}
    for index, name in enumerate(saved):
        place.setdefault(name, index)

    def key(file):
        name = pathlib.Path(file).name
        if name in place:
            return (0, place[name])
        account = accounts.get(file) or {}
        return (2 if account.get("last") is True else 1,) + rank(file, account, load(reading_path(file)), now, order,
                                                                  active)

    # A backup comes right after the account it backs up, wherever it would rank itself: the same subscription.
    ranked = sorted(files, key=key)
    backed = backups_of(files, accounts)
    after = {}
    for file in ranked:
        if file in backed:
            after.setdefault(backed[file], []).append(file)
    return [each for file in ranked if file not in backed for each in [file] + after.get(file, [])]


# Model names, by the rule dev-ai's catalog of models keeps too, so both tell two names apart alike. A model's own name is
# its name without the [1m] that asks for the longer context, the route of a gateway before its last /, and an @... or a
# :... after it, in lower case. Its stem is its words but its version numbers, a date, 20261101 or 2026-11-01, and a
# revision, v1. Two names of one stem at one version are one model: vertex_ai/claude-opus-5-5 is claude-opus-5-5, which
# is no claude-opus-5-6, and claude-opus-5-5-fast is another model.
NAME_NUMBER = re.compile(r"\d+(?:\.\d+)*")
NAME_DAY = re.compile(r"(?:19|20)\d{6}")
NAME_YEAR = re.compile(r"(?:19|20)\d{2}")
NAME_TWO = re.compile(r"\d{2}")
NAME_REVISION = re.compile(r"v\d+")
LONGER = "[1m]"
# The model names of a gateway key that say what Claude Code's tiers resolve to there.
TIER_ENV = {family: f"ANTHROPIC_DEFAULT_{family.upper()}_MODEL" for family in FAMILIES}
# The person's own model and modelPicker of settings.json, which claude-switch keeps aside while it has others there, and
# what each tier resolved to on Anthropic's own accounts, as learn last saw Claude Code ask for it.
MODEL_ASIDE = STORE / ".own-model"
# The person's own model and modelPicker a program gave (own) while none is kept aside: each the value and what
# settings.json held then, which counts until settings.json holds another value than then.
OWN_VALUES = STORE / ".own-values"
LEARNED = STORE / ".anthropic.json"


def without_longer(name):
    """NAME without the [1m] that asks for the longer context."""
    text = name.strip()
    return text[:-len(LONGER)] if text.endswith(LONGER) else text


def bare_name(name):
    """The model's own name: without [1m], the route of a gateway, an @... and a :... after it, in lower case."""
    return without_longer(name).rsplit("/", 1)[-1].split("@", 1)[0].split(":", 1)[0].strip().lower()


def name_parts(name):
    """(the stem, the version) of the model NAME."""
    tokens = [token for token in bare_name(name).split("-") if token]
    stem, version, index = [], [], 0
    while index < len(tokens):
        token = tokens[index]
        if NAME_DAY.fullmatch(token):
            pass
        elif NAME_YEAR.fullmatch(token) and index + 1 < len(tokens) and NAME_TWO.fullmatch(tokens[index + 1]):
            # 2026-11-01: the year and the two-digit parts after it.
            parts = 1
            while index + 1 < len(tokens) and NAME_TWO.fullmatch(tokens[index + 1]) and parts < 3:
                index += 1
                parts += 1
        elif NAME_NUMBER.fullmatch(token):
            version.extend(int(part) for part in token.split("."))
        elif not NAME_REVISION.fullmatch(token):
            stem.append(token)
        index += 1
    return "-".join(stem), tuple(version)


def same_model(first, second):
    """True when the names FIRST and SECOND are one model at one version."""
    if not isinstance(first, str) or not isinstance(second, str):
        return False
    parts = name_parts(first)
    return bool(parts[0]) and parts == name_parts(second)


def is_alias(name):
    """True for an alias Claude Code resolves itself, opus, sonnet, default..., with [1m] too."""
    return isinstance(name, str) and without_longer(name) in ALIASES


def tier_of(name):
    """The tier of Claude Code the model NAME is: opus, fable, sonnet or haiku for an alias of one, best, default and
    opusplan being opus, or for a model whose stem is claude-TIER. None for any other model."""
    if not isinstance(name, str) or not name.strip():
        return None
    text = without_longer(name)
    if text in ("best", "default", "opusplan"):
        return "opus"
    words = name_parts(text)[0].split("-")
    if words and words[0].endswith("claude"):
        words = words[1:]
    return words[0] if len(words) == 1 and words[0] in FAMILIES else None


def first_party(account):
    """True for an account of Anthropic's own, a claude.ai account, a long-lived token or an Anthropic API key, which
    serves Anthropic's models under their own names."""
    return protocol_kind(account) != "gateway-key"


def picker_rows(account):
    """The rows of the /model picker the gateway key ACCOUNT holds, its model_picker's options."""
    picker = account.get("model_picker")
    options = picker.get("options") if isinstance(picker, dict) else None
    if not isinstance(options, list):
        return []
    return [row for row in options if isinstance(row, dict) and isinstance(row.get("model"), str) and row["model"]]


def gateway_names(account):
    """The names of the models the gateway key ACCOUNT serves: its models, when add or set gave them, else the model
    names it has, of its tiers, its default, its custom row of /model, auto mode's and its rows of the picker. None for
    a gateway that names none, which takes Claude Code's own names."""
    if isinstance(account.get("models"), list):
        return [name.strip() for name in account["models"] if isinstance(name, str) and name.strip()]
    env = key_env(account)
    names = [env.get(name) for name in ("ANTHROPIC_MODEL", "ANTHROPIC_DEFAULT_MODEL", "ANTHROPIC_SMALL_FAST_MODEL",
                                        "ANTHROPIC_CUSTOM_MODEL_OPTION", "CLAUDE_CODE_AUTO_MODE_MODEL")]
    names += [env.get(variable) for variable in TIER_ENV.values()]
    names += [row["model"] for row in picker_rows(account)]
    found = [name.strip() for name in dict.fromkeys(names) if isinstance(name, str) and name.strip()]
    return found or None


def models_of(account):
    """What list --json says ACCOUNT serves: ["anthropic"] for Anthropic's own accounts and for a gateway key that names
    no model, else the names of the gateway key."""
    names = None if first_party(account) else gateway_names(account)
    return ["anthropic"] if names is None else names


def default_model_of(account):
    """The default model of the gateway key ACCOUNT, the one a switch to it by hand starts on, None without one."""
    return None if first_party(account) else key_env(account).get("ANTHROPIC_DEFAULT_MODEL") or None


def learned_models():
    """What each tier resolved to on Anthropic's own accounts, as learn last saw it: {tier: model}."""
    data = load(LEARNED)
    data = data if isinstance(data, dict) else {}
    return {tier: data[tier] for tier in FAMILIES if isinstance(data.get(tier), str) and data[tier]}


def own_model():
    """The person's own model: the one claude-switch keeps aside while it has another in settings.json, else the one
    there, or the one a program gave while settings.json still holds what it did then. None for none."""
    aside = load(MODEL_ASIDE)
    data = aside if isinstance(aside, dict) else load(os.path.realpath(SETTINGS))
    model = data.get("model") if isinstance(data, dict) else None
    given = load(OWN_VALUES) if not isinstance(aside, dict) else None
    entry = given.get("model") if isinstance(given, dict) else None
    if isinstance(entry, dict) and entry.get("seen") == model:
        model = entry.get("value")
    return model.strip() if isinstance(model, str) and model.strip() else None


def list_model(account):
    """The model of a list whose first account is ACCOUNT, and where it comes from: default, the default model of a
    gateway key; own, the person's own model; none, Claude Code's default on every plan and on the Anthropic API, opus
    (code.claude.com/docs/en/model-config, 2026-12-16). A model of default is that default too."""
    default = default_model_of(account)
    if default:
        return default, "default"
    own = own_model()
    if own and without_longer(own) != "default":
        return own, "own"
    return "opus", "none"


def resolved_on(account, model, learned):
    """What MODEL is exactly on ACCOUNT: an alias through the gateway key's own name for its tier, else what Claude Code
    asked Anthropic for, LEARNED, None while that isn't known. Any other name is itself."""
    if not is_alias(model):
        return model
    tier = tier_of(model)
    if not first_party(account) and key_env(account).get(TIER_ENV[tier]):
        return key_env(account)[TIER_ENV[tier]]
    return learned.get(tier)


def names_haiku(account):
    """True when the gateway key ACCOUNT says where Claude Code's background work goes, its Haiku."""
    env = key_env(account)
    if env.get(TIER_ENV["haiku"]) or env.get("ANTHROPIC_SMALL_FAST_MODEL"):
        return True
    return any(tier_of(name) == "haiku" for name in gateway_names(account) or ())


def served_name(account, model, source, resolved, learned):
    """The name ACCOUNT, not the first of its list, takes for MODEL, the model of the list, from SOURCE, which RESOLVED
    is exactly, None while that isn't known: "" where the person's own model is it already, or where MODEL is Claude
    Code's own default, SOURCE none, on an account of Anthropic's or on a key that resolves it alike and has no default
    model, else the name to write in settings.json, an alias where ACCOUNT resolves it to that same model, which running
    sessions follow by themselves. None when ACCOUNT doesn't serve MODEL at that version, and when MODEL is Claude Code's
    own default and ACCOUNT one of Anthropic's that resolves it to another version."""
    tier = tier_of(model)
    longer = LONGER if model.strip().endswith(LONGER) and tier in ("opus", "sonnet") else ""
    alias = (model if is_alias(model) and without_longer(model) != "default" else tier + longer) if tier else None
    env = {} if first_party(account) else key_env(account)
    names = None if first_party(account) else gateway_names(account)
    name = None
    if env.get("ANTHROPIC_MODEL"):
        # ANTHROPIC_MODEL goes before the model of settings.json: the key runs that model alone.
        pinned = env["ANTHROPIC_MODEL"]
        if same_model(pinned, resolved) or resolved is None and tier is not None and tier_of(pinned) == tier:
            name = model
    elif names is None:
        # Anthropic's own names, on its own accounts or through a gateway that takes Claude Code's names as they are.
        if tier is not None:
            here = learned.get(tier)
            if not is_alias(model) and bare_name(model) == without_longer(model).lower():
                # Anthropic's own name for that model already.
                name = model
            elif resolved is None or here is None and is_alias(model) or same_model(here, resolved):
                name = alias
            elif name_parts(resolved)[1]:
                name = "claude-%s-%s%s" % (tier, "-".join(str(number) for number in name_parts(resolved)[1]), longer)
    elif tier is not None:
        # Claude Code's background work goes to the key's Haiku, which it must name.
        if names_haiku(account):
            own = env.get(TIER_ENV[tier])
            if model in names:
                # The same name there: running sessions keep it.
                name = model
            elif own and (resolved is None or same_model(own, resolved)):
                name = alias
            else:
                name = next((each for each in names if (same_model(each, resolved) if resolved is not None
                                                        else tier_of(each) == tier)), None)
    else:
        name = model if model in names else next((each for each in names if same_model(each, model)), None)
    if name is None:
        return None
    if source == "none" and first_party(account):
        # Claude Code's own default runs there, on an Enterprise plan the organization's default model, which a model
        # in settings.json would go before (code.claude.com/docs/en/model-config, 2026-12-16): nothing is written. So
        # an account whose Opus is another version than the first account's doesn't serve the list, as rotation there
        # would change the version (dev-ai, 2026-12-16).
        return "" if name == alias else None
    if name == model and (source == "own" or source == "none" and not default_model_of(account)):
        return ""
    return name


def models_of_list(files, accounts, now, order, active, saved):
    """The model of the list FILES make in their order, the first account's, and the accounts that serve it."""
    ranked = [file for file in prioritized(files, accounts, now, order, active, saved) if accounts.get(file)]
    if not ranked:
        return {"first": None, "model": None, "source": None, "resolved": None, "serving": [], "names": {}}
    first = ranked[0]
    model, source = list_model(accounts[first])
    learned = learned_models()
    resolved = resolved_on(accounts[first], model, learned)
    names = {first: "" if source in ("own", "none") else model}
    for file in ranked[1:]:
        name = served_name(accounts[file], model, source, resolved, learned)
        if name is not None:
            names[file] = name
    return {"first": first, "model": model, "source": source, "resolved": resolved,
            "serving": [file for file in ranked if file in names], "names": names}


def command_models(arguments):
    accounts = {file: load(file) for file in arguments.files}
    print(json.dumps(models_of_list(arguments.files, accounts, now_ms(), parse_order(arguments.order), arguments.active,
                                    saved_order(arguments.saved))))
    return 0


def command_learn(arguments):
    """Keeps what each tier of Claude Code resolves to on Anthropic's own accounts: the newest model of each tier that
    the main thread of a running session asked for since --since, under Anthropic's own name, as its transcript has
    it. A name with a gateway's route in it never counts, nor an alias, which the request names resolved."""
    newest = {}
    paths = []
    for session in list(running_sessions()) + waiters():
        path = transcript_of(session)
        if path is not None and path not in paths:
            paths.append(path)
    for path in paths:
        for entry in last_entries(path):
            when = epoch_ms(entry.get("timestamp"))
            if when is not None and when < arguments.since:
                break
            if entry.get("type") != "api-request" or entry.get("querySource") != "repl_main_thread":
                continue
            model = (entry.get("params") or {}).get("model")
            if not isinstance(model, str) or "/" in model or is_alias(model) or tier_of(model) is None:
                continue
            tier, version = tier_of(model), name_parts(model)[1]
            if tier not in newest or version > newest[tier][0]:
                newest[tier] = (version, without_longer(model))
    if newest:
        data = load(LEARNED)
        data = data if isinstance(data, dict) else {}
        data.update({tier: name for tier, (_, name) in newest.items()}, at=now_ms())
        write_private(LEARNED, data)
    return 0


def command_order(arguments):
    now = now_ms()
    accounts = {file: load(file) for file in arguments.files}
    for file in prioritized(arguments.files, accounts, now, parse_order(arguments.order), arguments.active,
                            saved_order(arguments.saved)):
        print(file)
    return 0


def command_best(arguments):
    now = now_ms()
    window = arguments.five_hour
    accounts = {file: load(file) for file in arguments.files}
    shared = sharers(list(accounts), accounts)
    hold = arguments.hold
    backed = backups_of(list(accounts), accounts)
    # A backup held by hand in place of its account gives way to the account once that one can take requests: the hold
    # goes to it, the login of claude.ai, which Remote Control and the connectors of claude.ai take.
    if hold in backed and usable(backed[hold], accounts[backed[hold]], now, window, shared.get(backed[hold], ())):
        hold = backed[hold]
    if hold and accounts.get(hold) and usable(hold, accounts[hold], now, window, shared.get(hold, ())):
        print(hold)
        return 0
    order = parse_order(arguments.order)
    ranked = [file for file in prioritized(list(accounts), accounts, now, order, arguments.active,
                                           saved_order(arguments.saved))
              if accounts[file] and usable(file, accounts[file], now, window, shared.get(file, ()))]
    if arguments.models:
        # Only an account that serves the model of the list, the one its first account gives, at that same version.
        serving = models_of_list(list(accounts), accounts, now, order, arguments.active,
                                 saved_order(arguments.saved))["serving"]
        ranked = [file for file in ranked if file in serving]
    if not ranked:
        return 1
    print(ranked[0])
    return 0


def left_text(file, account, now, window=False):
    refusal = refused_until(file, now)
    if refusal:
        return f"refused until {when(refusal['until'])}"
    reading = load(reading_path(file)) or {}
    if signed_out(account, now, reading):
        return "token refused" if is_token(account) else "signed out"
    if is_key(account) and not is_token(account):
        budget = reading.get("budget")
        if not budget:
            return "not readable" if anthropic_api_key(account) else "-"
        cap = budget_cap(budget, now)
        if cap is None:
            return "no limit"
        remaining = cap - budget["spend"]
        text = f"${remaining:.2f}" if remaining > 0 and not budget.get("blocked") else "none"
        return f"{text} until {when(budget['resets'])}" if budget.get("resets") and budget["resets"] > now else text
    weekly = reading.get("weekly")
    if not weekly or weekly.get("used") is None:
        return "-"
    if weekly.get("resets") and weekly["resets"] <= now:
        return "-"
    remaining = max(0.0, 100 - weekly["used"])
    # The 5 hours, when they count and the week still has room, say when the account can work again.
    until = spent(reading.get("window"), now) if window and remaining >= 1 else None
    if until:
        return f"5-hour limit until {when(until)}"
    text = f"{math.floor(remaining)}%" if remaining >= 1 else "none"
    return f"{text} until {when(weekly['resets'])}" if weekly.get("resets") else text


def command_left(arguments):
    now = now_ms()
    for file in arguments.files:
        account = load(file)
        print(f"{file}\t{left_text(file, account, now, arguments.five_hour) if account else '-'}")
    return 0


def phrase(text, until):
    return f"{text}, until {when(until)}" if until else text


def why_text(file, account, now, window=False):
    refusal = refused_until(file, now)
    if refusal:
        return phrase(refusal.get("phrase") or "refused a session", refusal["until"])
    reading = load(reading_path(file))
    if signed_out(account, now, reading):
        return "had its token refused" if is_token(account) else "is signed out"
    until = full_until(reading, now, window)
    if until is None:
        return None
    if reading.get("budget"):
        return phrase("spent its budget", until)
    limit = "weekly" if spent(reading.get("weekly"), now) else "5-hour"
    return phrase(f"reached its {limit} limit", until)


def command_why(arguments):
    account = load(arguments.file)
    text = why_text(arguments.file, account, now_ms(), arguments.five_hour) if account else None
    if text is None:
        return 1
    print(text)
    return 0


def used_up(reading, now):
    """The limits READING shows used up now, as (until, phrase, name), name as limit_of takes it."""
    found = []
    for key, name in (("weekly", "weekly"), ("window", "5-hour")):
        entry = reading.get(key)
        if entry and entry.get("used") is not None and entry["used"] >= 100 and (entry.get("resets") or 0) > now:
            found.append((entry["resets"], f"reached its {name} limit", key))
    for entry in reading.get("scoped") or []:
        if entry.get("used") is not None and entry["used"] >= 100 and (entry.get("resets") or 0) > now:
            found.append((entry["resets"], f"reached its {entry.get('name') or 'model'} limit",
                          f"model:{entry.get('name')}"))
    return found


def binding_limit(reading, now):
    """The limit that stops the account now, as (phrase, until), the one that ends last when several do."""
    found = used_up(reading, now)
    if not found:
        return None
    until, text, _ = max(found)
    return text, until


def command_refuse(arguments):
    file, reason = arguments.file, arguments.reason
    account = load(file)
    if account is None:
        print(f"{file} is not an account.", file=sys.stderr)
        return 2
    now = now_ms()
    text, until = "hit a usage limit", now + HOLDS["limit"]
    # The limits that stopped the account, which a limit reset can give back before they reset.
    limits = []
    if reason == "rate_limit" and is_key(account) and not is_token(account):
        text, until = "hit a rate limit", now + HOLDS["rate"]
    elif reason == "rate_limit":
        read_one(file, account, latest(file, account), arguments.timeout)
        reading = load(reading_path(file)) or {}
        binding = binding_limit(reading, now)
        if binding:
            text, until = binding
            limits = [name for _, _, name in used_up(reading, now)]
    elif reason == "billing_error":
        text, until = "ran out of credit", now + HOLDS["credit"]
    elif reason == "budget":
        text, until = "spent its budget", now + HOLDS["budget"]
        if gateway_of(account):
            read_one(file, account, latest(file, account), arguments.timeout)
            budget = (load(reading_path(file)) or {}).get("budget") or {}
            if budget.get("resets") and budget["resets"] > now:
                until = budget["resets"]
            # The key's own budget is spent: a reading that shows it under its budget again, a temporary increase or a
            # higher budget, ends the wait. Another budget, its team's, holds until then.
            if full_until({"budget": budget}, now) is not None:
                limits = ["budget"]
    elif reason == "authentication_failed":
        text, until = "had its sign-in refused", now + HOLDS["sign-in"]
    else:
        print(f"{reason} is not a reason this knows.", file=sys.stderr)
        return 2
    refusal = {"until": until, "reason": reason, "phrase": text, "at": now}
    # A budget's refusal names the key's own budget, or nothing for another budget, its team's.
    if limits or reason == "budget":
        refusal["limits"] = limits
    write_private(refusal_path(file), refusal)
    print(phrase(text, until))
    return 0


def command_first(arguments):
    now = now_ms()
    soonest = None
    for file in arguments.files:
        account = load(file)
        reading = load(reading_path(file))
        if not account or signed_out(account, now, reading):
            continue
        refusal = refused_until(file, now)
        full = full_until(reading, now, arguments.five_hour)
        until = max(refusal["until"] if refusal else 0, full or 0)
        if until and (soonest is None or until < soonest[0]):
            soonest = (until, label(account))
    if soonest is None:
        return 1
    print(f"{soonest[1]}, {when(soonest[0])}")
    return 0


def seconds(moment):
    """A moment in milliseconds as protocol answers give it: seconds since the epoch, None when there's none."""
    return int(moment // 1000) if isinstance(moment, (int, float)) and moment > 0 else None


def masked(secret):
    """A secret as a person may see it: the prefix of its kind, ... and its last 4 characters, which tell two keys
    apart. Its start and its end only when there's enough in between to hide."""
    match = re.match(r"sk-(?:ant-[a-z]+[0-9]*-)?", secret)
    start = match.group(0) if match else ""
    return f"{start}…{secret[-4:]}" if len(secret) >= len(start) + 12 else f"{start}…"


def plan_of(account):
    """The plan of a claude.ai account as claude.ai names it, as claude-switch list shows it: Max 20x is Ultra."""
    profile = account.get("oauthAccount") or {}
    login = (account.get("login") or {}).get("claudeAiOauth") or {}
    kind = profile.get("organizationType")
    plan = kind[len("claude_"):] if isinstance(kind, str) and kind.startswith("claude_") else ""
    plan = plan or login.get("subscriptionType") or ""
    tier = profile.get("organizationRateLimitTier") or login.get("rateLimitTier")
    return "ultra" if plan == "max" and tier == ULTRA_TIER else plan


def protocol_kind(account):
    """The kind of ACCOUNT in the answers of claude-switch's protocol."""
    if not is_key(account):
        return "claude-ai"
    if is_token(account):
        return "long-lived-token"
    return "api-key" if anthropic_api_key(account) else "gateway-key"


def limits_of(reading, now):
    """The limits of a reading in the order to show them: the 5 hours, the week, the week of each model. One whose
    reset passed since the reading is known no more."""
    found = []
    named = [("five_hour", "5-hour limit", reading.get("window")), ("weekly", "Weekly limit", reading.get("weekly"))]
    named += [(f"weekly:{entry.get('name')}", f"Weekly limit, {entry.get('name')}", entry)
              for entry in reading.get("scoped") or []]
    for ident, text, entry in named:
        if not entry or entry.get("used") is None:
            continue
        over = entry.get("resets") is not None and entry["resets"] <= now
        found.append({"id": ident, "label": text, "used": None if over else float(entry["used"]),
                      "resets_at": None if over else seconds(entry.get("resets"))})
    return found


def dropped_backup(file, account):
    """The link to a claude.ai account the switch took from the long-lived token ACCOUNT, kept in FILE, made by another
    account, as list --json says it until the token backs up an account again, or none: that account's id, the name it
    has now, else the one it had then, and since when. None for any other account."""
    dropped = account.get("backup_dropped")
    if not is_token(account) or not isinstance(dropped, dict) or not isinstance(dropped.get("of"), str):
        return None
    name = dropped.get("name") if isinstance(dropped.get("name"), str) else ""
    for path in sorted(pathlib.Path(file).parent.glob("*.json")):
        other = load(path)
        if other is not None and not is_key(other) and other.get("id") == dropped["of"]:
            name = label(other)
            break
    return {"of": dropped["of"], "name": name, "at": seconds(dropped.get("at"))}


def budget_answer(budget, now):
    """The budget of a gateway key as protocol answers give it: max is what it may spend in its period now, with the
    temporary increase it holds until increase_ends_at."""
    cap = budget_cap(budget, now)
    increase = cap - budget["max"] if cap is not None else 0.0
    return {"spent": float(budget.get("spend") or 0.0), "max": None if cap is None else float(cap), "currency": "USD",
            "resets_at": seconds(budget.get("resets")), "increase": float(increase),
            "increase_ends_at": seconds(budget.get("increaseEnds")) if increase else None}


def account_answer(file, account, now, window=False, shared=()):
    """What list --json says of the account FILE, from the readings kept here and Claude Code's own when it's newer,
    which costs nothing. No secret goes in it. SHARED are the other logins of its subscription, see usable."""
    reading = latest(file, account)
    kind = protocol_kind(account)
    env = key_env(account)
    secret = env.get("ANTHROPIC_AUTH_TOKEN") or env.get("ANTHROPIC_API_KEY") or env.get("CLAUDE_CODE_OAUTH_TOKEN") or ""
    facts = []
    if kind == "claude-ai":
        login = (account.get("login") or {}).get("claudeAiOauth") or {}
        title = plan_of(account).capitalize() or "claude.ai account"
        detail = (account.get("oauthAccount") or {}).get("emailAddress") or ""
        logo = "claude"
        if seconds(login.get("refreshTokenExpiresAt")):
            facts.append({"label": "Sign-in ends", "at": seconds(login["refreshTokenExpiresAt"])})
    elif kind == "long-lived-token":
        title, detail, logo = "Long-lived token", masked(secret), "claude"
        if seconds(account.get("valid_until")):
            facts.append({"label": "Valid until", "at": seconds(account["valid_until"])})
    elif kind == "api-key":
        title, detail, logo = "Anthropic API key", masked(secret), "anthropic"
    else:
        host = urllib.parse.urlsplit(env.get("ANTHROPIC_BASE_URL") or "").hostname or ""
        title, logo = "Gateway key", "gateway"
        detail = " · ".join(part for part in (masked(secret) if secret else "headers", host) if part)
        if host:
            facts.append({"label": "Gateway", "value": host})
    refusal = refused_until(file, now)
    until = None
    if signed_out(account, now, reading):
        state, words = ("token-refused", "Token refused") if is_token(account) else ("signed-out", "Signed out")
    elif refusal:
        state, until = "refused", refusal["until"]
        words = f"Refused until {when(until)}"
    elif full_until(reading, now, window):
        state, until = "no-room", full_until(reading, now, window)
        words = why_text(file, account, now, window) or "No room"
        words = words[0].upper() + words[1:]
    elif kind == "api-key":
        state, words = "unreadable", "Credit not readable"
    elif not reading.get("at"):
        state, words = "unknown", "Not read yet"
    else:
        state, text = "ok", left_text(file, account, now, window)
        head, between, tail = text.partition(" until ")
        words = None if text == "-" else "No limit" if text == "no limit" else f"{head} left{between}{tail}"
    stopped = [until for until in (stopped_until(other, now, window) for other in shared) if until]
    if state in ("ok", "unknown") and stopped:
        state, until, words = "no-room", max(stopped), "No room on its subscription"
    budget = reading.get("budget") if kind == "gateway-key" else None
    return {
        "file": file, "id": account.get("id") or "", "name": label(account), "group": account.get("group") or "own",
        "kind": kind, "title": title, "detail": detail, "logo": logo,
        "room": state in ("ok", "unreadable", "unknown"), "state": state, "until": seconds(until), "words": words,
        "last": account.get("last") is True,
        "backup_of": account["backup_of"] if is_token(account) and isinstance(account.get("backup_of"), str) else None,
        "backup_dropped": dropped_backup(file, account),
        "limits": [] if kind in ("api-key", "gateway-key") else limits_of(reading, now),
        "budget": None if not budget else budget_answer(budget, now),
        "models": models_of(account), "default_model": default_model_of(account),
        "reading": {"at": seconds(reading.get("at")), "source": reading.get("source"),
                    "error": reading.get("error")},
        "facts": facts,
    }


def command_accounts(arguments):
    now = now_ms()
    answers = []
    accounts = {file: load(file) for file in arguments.files}
    shared = sharers(arguments.files, accounts)
    for file in arguments.files:
        if accounts[file] is not None:
            answers.append(account_answer(file, accounts[file], now, arguments.five_hour, shared.get(file, ())))
    print(json.dumps(answers))
    return 0


def live_session(path):
    """The record of a session at PATH while its process runs: the pid it was started with, started at the same
    moment. None for any other."""
    session = load(path)
    if session is None:
        return None
    try:
        stat = pathlib.Path(f"/proc/{int(session.get('pid'))}/stat").read_text()
    except (OSError, TypeError, ValueError):
        return None
    fields = stat.rpartition(")")[2].split()
    started = session.get("procStart")
    if started is None or (len(fields) > 19 and fields[19] == str(started)):
        return session
    return None


def command_sessions(arguments):
    return 0 if any(live_session(path) for path in SESSIONS.glob("*.json")) or waiters() else 1


def parent_of(pid):
    try:
        return int(pathlib.Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[1])
    except (OSError, ValueError, IndexError):
        return None


def descends(pid, ancestor):
    """True when the process PID is ANCESTOR or runs under it."""
    for _ in range(64):
        if pid == ancestor:
            return True
        if pid is None or pid <= 1:
            return False
        pid = parent_of(pid)
    return False


def tmux(*arguments):
    try:
        result = subprocess.run(["tmux", *arguments], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout if result.returncode == 0 else None


def cursor_of(pane, pid):
    """Where the cursor of PANE is, x and y, while it runs the Claude Code of PID, out of copy mode. None otherwise."""
    info = tmux("display-message", "-p", "-t", pane, "#{pane_pid}\t#{cursor_x}\t#{cursor_y}\t#{pane_in_mode}")
    try:
        pane_pid, x, y, mode = info.rstrip("\n").split("\t")
        pane_pid, x, y = int(pane_pid), int(x), int(y)
    except (AttributeError, ValueError):
        return None
    if mode != "0" or not descends(pid, pane_pid):
        return None
    return x, y


def prompt_of(pane, pid):
    """What PANE shows at its cursor while it runs the Claude Code of PID, out of copy mode: empty for the prompt with
    nothing typed, draft for the prompt with text, None for anything else."""
    cursor = cursor_of(pane, pid)
    if cursor is None:
        return None
    x, y = cursor
    line = tmux("capture-pane", "-p", "-t", pane, "-S", str(y), "-E", str(y))
    if line is None:
        return None
    text = line.rstrip("\n").replace(chr(0xA0), " ").rstrip()
    if text in PROMPTS and x == len(text) + 1:
        return "empty"
    return "draft" if any(text.startswith(f"{prompt} ") for prompt in PROMPTS) else None


def remote_dialog(pane, pid):
    """True when PANE shows the dialog of Remote Control that says it isn't connected while it runs the Claude Code of
    PID, out of copy mode."""
    screen = tmux("capture-pane", "-p", "-t", pane) if cursor_of(pane, pid) else None
    return screen is not None and any(line.strip().endswith(DIALOG) for line in screen.splitlines())


def question_of(pane, pid):
    """Claude Code's question about the account as PANE shows it while it runs the Claude Code of PID, out of copy mode,
    read below its title alone: whether it's the confirmation, its rows, the one chosen, None when none is, and the
    texts that name its accounts. None when neither the question nor its confirmation shows."""
    screen = tmux("capture-pane", "-p", "-t", pane) if cursor_of(pane, pid) else None
    if screen is None:
        return None
    lines = [line.replace(chr(0xA0), " ").strip() for line in screen.splitlines()]
    titles = [index for index, line in enumerate(lines) if line.startswith((QUESTION, CONFIRMATION))]
    if not titles:
        return None
    title = lines[titles[-1]]
    confirming = title.startswith(CONFIRMATION)
    rows, chosen, accounts = [], None, [title[len(CONFIRMATION):]] if confirming else []
    for line in lines[titles[-1] + 1:]:
        marked = line.startswith(f"{PROMPTS[0]} ")
        text = line[2:] if marked else line
        if not confirming and text.startswith((STARTED, LOGGED)):
            accounts.append(text.partition(" as ")[2].strip())
            continue
        if confirming:
            row = text in (GO_ON, GO_BACK)
        else:
            row = text in QUESTION_ROWS or text.startswith(KEEP_ANSWER) \
                or (text.startswith("Copy to ") and text.endswith(" and continue"))
        if row:
            rows.append(text)
            chosen = text if marked else chosen
    return {"confirming": confirming, "rows": rows, "chosen": chosen, "accounts": accounts}


def kept_emails():
    """The emails of the claude.ai accounts kept here."""
    emails = set()
    for path in STORE.glob("*.json"):
        email = ((load(path) or {}).get("oauthAccount") or {}).get("emailAddress")
        if isinstance(email, str) and EMAIL.fullmatch(email):
            emails.add(email)
    return emails


def answer_from_root(entry, session):
    """Has the claude-switch-remote service answer Claude Code's question about the account in the session of ENTRY,
    outside tmux, once each time the session starts waiting on a dialog of its own, as it does on the question. The
    service reads what the session draws, and answers as answer_question does in a pane, for a move between two of the
    accounts kept here. In another dialog it takes back the one key it pressed. Returns its answer: answered, refused
    accounts for a question about another move, which waits on you, None when it wasn't asked or didn't answer."""
    since = session.get("statusUpdatedAt")
    if "looked" in entry and entry["looked"] == since:
        return None
    entry["looked"] = since
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            # It waits for what the session draws after each key.
            connection.settimeout(60)
            connection.connect(REMOTE_SOCKET)
            connection.sendall(f"{int(entry.get('pid'))} {int(entry.get('start'))} a "
                               f"{','.join(sorted(kept_emails()))}\n".encode())
            answer = connection.makefile("rb").readline()
    except (OSError, TypeError, ValueError):
        return None
    return answer.decode("ascii", "replace").strip() or None


def answer_question(entry, session, now):
    """Answers Claude Code's question about the account in the tmux pane of ENTRY as the user would, when it names only
    accounts kept here: Continue, and don't ask again, then Continue. One key a step, chosen on what the pane shows:
    Ctrl+N towards that row, as its list wraps around, Enter on it, Ctrl+P from Go Back to Continue, Enter on that.
    Never Escape, which exits Claude Code. Outside tmux the root service answers it the same way. The question took
    Remote Control from a session that had it, which comes back once it's answered, and a question it doesn't answer
    waits on you. Returns True while the question shows in the pane, or once the service found it."""
    pane = entry.get("pane")
    if session.get("status") != "waiting" or session.get("waitingFor") != OPEN_DIALOG:
        return False
    if pane:
        shown = question_of(pane, entry.get("pid"))
        if shown is None:
            return False
    elif answer_from_root(entry, session) not in ("answered", "refused accounts"):
        return False
    if not entry.get("question"):
        entry["question"] = now
        if entry.get("remote", True):
            entry.update(back=None, off=True, dropped=now, typed=None, tries=0)
    entry["asked"] = now
    if not pane:
        return True
    kept = kept_emails()
    named = [set(EMAIL.findall(text)) for text in shown["accounts"]]
    if len(named) != (1 if shown["confirming"] else 2) or not all(emails and emails <= kept for emails in named):
        return True
    if shown["confirming"]:
        key = {GO_ON: "Enter", GO_BACK: "C-p"}.get(shown["chosen"])
    else:
        keep = next((row for row in shown["rows"] if row.startswith(KEEP_ANSWER)), None)
        key = None if keep is None or shown["chosen"] is None else "Enter" if shown["chosen"] == keep else "C-n"
    if key:
        tmux("send-keys", "-t", pane, key)
    return True


def pane_of(session):
    """The tmux pane a session runs in, %N, from the session:@window.%pane Claude Code records, None outside tmux."""
    return str(session.get("tmux") or "").rpartition(".")[2] or None


def name_of(session):
    return str(session.get("name") or session.get("cwd") or session.get("pid"))


def given_name(session):
    """The name SESSION was given, with --name or /rename, None for one Claude Code made."""
    name = str(session.get("name") or "").strip()
    return name if session.get("nameSource") == "user" and name.isprintable() else None


def title_of(session):
    """The name SESSION was given, for /remote-control to start Remote Control under: after a switch to another
    account Claude Code takes the conversation for one of another sign-in, and gives Remote Control a name of its own
    otherwise. None for a name Claude Code made, or one that can't be typed."""
    name = given_name(session)
    return name if name and TYPABLE_NAME.fullmatch(name) else None


def in_its_pane(session):
    """True when the tmux pane of SESSION is there and runs its Claude Code."""
    pane = pane_of(session)
    info = tmux("display-message", "-p", "-t", pane, "#{pane_pid}") if pane else None
    try:
        return descends(session.get("pid"), int(info.strip()))
    except (AttributeError, ValueError):
        return False


def running_sessions():
    """The records of the running interactive sessions."""
    for path in SESSIONS.glob("*.json"):
        session = live_session(path)
        if session is not None and session.get("kind") == "interactive":
            yield session


def with_remote_control():
    """The records of the running interactive sessions with Remote Control on."""
    return [session for session in running_sessions() if isinstance(session.get("bridgeSessionId"), str)]


def type_remote_control(pane, title=None):
    if tmux("send-keys", "-t", pane, "-l", f"/remote-control {title}" if title else "/remote-control") is None:
        return False
    # Text and Enter that arrive together read as a paste, which Claude Code doesn't send.
    time.sleep(0.5)
    return tmux("send-keys", "-t", pane, "Enter") is not None


def press_chord(pane, key="C-q"):
    """Presses Ctrl+X, then KEY, in PANE."""
    if tmux("send-keys", "-t", pane, "C-x") is None:
        return False
    # Two keys that arrive together read as a paste. Claude Code waits 3 seconds for the second key of a chord.
    time.sleep(0.3)
    return tmux("send-keys", "-t", pane, key) is not None


def spelled(key):
    return " ".join(str(key).lower().replace("control+", "ctrl+").split())


def key_bindings(write=False):
    """How ~/.claude/keybindings.json stands with each key of BINDINGS: bound when it runs its command, free when it
    doesn't yet and can, None when it can't, as a binding of the user's takes the key, a longer one that starts with
    it, Ctrl+X or its second key. None for both when the file isn't one Claude Code reads. With WRITE the free ones
    are written, and then bound."""
    try:
        data = json.loads(KEYBINDINGS.read_text())
    except FileNotFoundError:
        data = {"$schema": "https://www.schemastore.org/claude-code-keybindings.json",
                "$docs": "https://code.claude.com/docs/en/keybindings", "bindings": []}
    except (OSError, ValueError):
        return dict.fromkeys(BINDINGS)
    blocks = data.get("bindings") if isinstance(data, dict) else None
    if not isinstance(blocks, list) or not all(isinstance(block, dict) and isinstance(block.get("bindings"), dict)
                                               for block in blocks):
        return dict.fromkeys(BINDINGS)
    states = dict.fromkeys(BINDINGS, "free")
    taken = set()
    for block in blocks:
        for key, action in block["bindings"].items():
            key = spelled(key)
            for chord, command in BINDINGS.items():
                if key == chord and action == command:
                    states[chord] = "bound"
                elif key == chord or key.startswith(f"{chord} ") \
                        or (key in ("ctrl+x", chord.split()[1]) and action is not None):
                    taken.add(chord)
    for chord in taken:
        states[chord] = None
    free = [chord for chord, state in states.items() if state == "free"]
    if not write or not free:
        return states
    chat = next((block for block in blocks if block.get("context") == "Chat"), None)
    if chat is None:
        chat = {"context": "Chat", "bindings": {}}
        blocks.append(chat)
    for chord in free:
        chat["bindings"][chord] = BINDINGS[chord]
    temporary = KEYBINDINGS.with_name(f"{KEYBINDINGS.name}.{os.getpid()}.tmp")
    try:
        mode = stat.S_IMODE(KEYBINDINGS.stat().st_mode) if KEYBINDINGS.exists() else 0o644
        with open(os.open(temporary, os.O_WRONLY | os.O_TRUNC | os.O_CREAT, 0o600), "w") as handle:
            handle.write(json.dumps(data, indent=2) + "\n")
        os.chmod(temporary, mode)
        os.replace(temporary, KEYBINDINGS)
    except OSError:
        temporary.unlink(missing_ok=True)
        return {chord: None if chord in free else state for chord, state in states.items()}
    return {chord: "bound" if chord in free else state for chord, state in states.items()}


def write_message():
    """Writes /after-switch when it isn't there, or holds the text of an earlier version, readable as Claude Code writes
    its files. One the user changed stays as it is."""
    temporary = MESSAGE.with_name(f"{MESSAGE.name}.{os.getpid()}.tmp")
    try:
        if MESSAGE.exists() and hashlib.sha256(MESSAGE.read_bytes()).hexdigest() not in EARLIER_MESSAGES:
            return
        MESSAGE.parent.mkdir(parents=True, exist_ok=True)
        with open(os.open(temporary, os.O_WRONLY | os.O_TRUNC | os.O_CREAT, 0o600), "w") as handle:
            handle.write(MESSAGE_TEXT)
        os.chmod(temporary, 0o644)
        os.replace(temporary, MESSAGE)
    except OSError:
        temporary.unlink(missing_ok=True)


def own_terminal(pid):
    """True when the process PID has a pseudo-terminal for its controlling terminal."""
    try:
        fields = pathlib.Path(f"/proc/{int(pid)}/stat").read_text().rpartition(")")[2].split()
        return 136 <= os.major(int(fields[4])) <= 143
    except (OSError, TypeError, ValueError, IndexError):
        return False


def root_service():
    try:
        return stat.S_ISSOCK(os.stat(REMOTE_SOCKET).st_mode)
    except OSError:
        return False


def through_root(session, ready=("bound",), chord=CHORD):
    """True when the claude-switch-remote service can press CHORD in SESSION, outside tmux: the key is bound, or READY
    says free will do, and the session has a terminal of its own."""
    return key_bindings()[chord] in ready and root_service() and own_terminal(session.get("pid"))


def press_from_root(pid, start, chord=CHORD):
    """Has the claude-switch-remote service press CHORD in the session PID that started at START. True once it
    answered, pressed or refused, which counts as a try: what it refuses now, it refuses a second later."""
    # Ctrl+Q goes without its letter, the one request a service installed before Ctrl+R reads.
    second = "" if chord == CHORD else f" {chord[-1]}"
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(10)
            connection.connect(REMOTE_SOCKET)
            connection.sendall(f"{int(pid)} {int(start)}{second}\n".encode())
            answer = connection.makefile("rb").readline()
    except (OSError, TypeError, ValueError):
        return False
    return answer.strip() != b""


def press(entry, tries, typing, title=None):
    """Runs /remote-control in the session of ENTRY: presses the key in its tmux pane at the prompt, or has the root
    service press it outside tmux. With TYPING, /remote-control is typed at an empty prompt instead, followed by TITLE,
    the name the session was given, when there's one to keep, when the key isn't bound, or when it didn't take.
    Returns what it did: named when it typed TITLE, typed or pressed, None when nothing."""
    pane = entry.get("pane")
    if not pane:
        return "pressed" if press_from_root(entry.get("pid"), entry.get("start")) else None
    bound = key_bindings()[CHORD] == "bound"
    where = prompt_of(pane, entry.get("pid"))
    if typing and where == "empty" and (tries or not bound or title):
        return ("named" if title else "typed") if type_remote_control(pane, title) else None
    return "pressed" if bound and where is not None and press_chord(pane) else None


def send_json(url, method, body, headers, timeout=10):
    request = urllib.request.Request(url, data=json.dumps(body).encode(), method=method,
                                     headers={"User-Agent": AGENT, "Accept": "application/json",
                                              "Content-Type": "application/json", **headers})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        response.read(1_000_000)


def retired(error):
    """True when ERROR is the answer of the Anthropic API where /v1/sessions is retired."""
    try:
        data = json.loads(error.read(100_000))
    except Exception:
        return False
    problem = data.get("error") if isinstance(data, dict) else None
    return 400 <= error.code < 500 and isinstance(problem, dict) and problem.get("reason") == "sessions_v1_retired"


def rename(entry, session):
    """Gives the session of Remote Control the name SESSION was given, once Remote Control is back there, when
    /remote-control didn't carry it: outside tmux, in a busy session, with text at the prompt. It goes through the
    endpoint Claude Code renames a session with, with the login of the account the machine is on, which only goes to
    the Anthropic API. Nothing changes when it can't: Remote Control keeps the name Claude Code gave it."""
    name = given_name(session)
    bridge = session.get("bridgeSessionId")
    if entry.get("named") or not name or not isinstance(bridge, str) or not BRIDGE_ID.fullmatch(bridge):
        return
    login = (load(CREDENTIALS) or {}).get("claudeAiOauth") or {}
    token, organization = login.get("accessToken"), login.get("organizationUuid")
    if not isinstance(token, str) or not token or not isinstance(organization, str) or not organization:
        return
    headers = {"Authorization": f"Bearer {token}", "anthropic-version": "2023-06-01"}
    try:
        send_json(f"{ANTHROPIC}/v1/sessions/{bridge}", "PATCH", {"title": name},
                  {**headers, "anthropic-beta": "ccr-byoc-2025-07-29", "x-organization-uuid": organization})
        return
    except urllib.error.HTTPError as error:
        if not retired(error):
            return
    except Exception:
        return
    # Where /v1/sessions is retired, Claude Code renames on /v1/code/sessions, where the session is cse_.
    try:
        send_json(f"{ANTHROPIC}/v1/code/sessions/cse_{bridge[len('session_'):]}", "PUT", {"title": name}, headers)
    except Exception:
        pass


def process_start(pid):
    """When the process PID started, as /proc has it and Claude Code's records keep it in procStart. None once it's
    gone."""
    try:
        fields = pathlib.Path(f"/proc/{int(pid)}/stat").read_text().rpartition(")")[2].split()
    except (OSError, TypeError, ValueError):
        return None
    return fields[19] if len(fields) > 19 else None


def waiter_of(pid, start):
    """The FIFO the waiter of the Claude Code process PID, started at START, waits on for /after-switch, None without
    one. The waiter is share/wake.sh, which Claude Code runs at the start of each session and the end of each turn."""
    if not isinstance(pid, int) or not isinstance(start, str) or not start.isdigit():
        return None
    path = WAKE / f"{pid}-{start}.fifo"
    try:
        return path if stat.S_ISFIFO(path.lstat().st_mode) else None
    except OSError:
        return None


def waiter_session(pid, start):
    """What the waiter of the Claude Code process PID, started at START, knows of its session while that process runs:
    the session id it's on and its folder, with procStart as a record of Claude Code has it. None without a waiter."""
    record = load(WAKE / f"{pid}-{start}.json") if waiter_of(pid, start) else None
    if not isinstance(record, dict) or process_start(pid) != start:
        return None
    return {**record, "pid": pid, "procStart": start}


def waiters():
    """The sessions whose waiter waits, as waiter_session gives them: those of Yep Anywhere too, which Claude Code keeps
    no record of in ~/.claude/sessions."""
    found = []
    for path in sorted(WAKE.glob("*.fifo")):
        pid, _, start = path.stem.partition("-")
        session = waiter_session(int(pid), start) if pid.isdigit() else None
        if session is not None:
            found.append(session)
    return found


def after_switch_words():
    """What /after-switch says, its skill without the frontmatter, as a waiter hands it to Claude: at most WORDS_MAX
    bytes, so it goes in one write. None without words."""
    try:
        text = MESSAGE.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    if text.startswith("---\n"):
        end = text.find("\n---\n", 3)
        text = text[end + len("\n---\n"):] if end >= 0 else ""
    words = text.strip().encode()[:WORDS_MAX].decode(errors="ignore").strip()
    return words or None


def hand_over(entry):
    """Hands /after-switch to the waiter of the session of ENTRY: its words on the FIFO the waiter waits on, in one
    write, which wakes the session at once, at its prompt or after its turn. True once they're written. A FIFO nobody
    waits on any more goes, with its record."""
    path = waiter_of(entry.get("pid"), entry.get("start"))
    words = after_switch_words() if path else None
    if words is None:
        return False
    data = b"tell\n" + words.encode() + b"\0"
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except OSError as error:
        if error.errno == errno.ENXIO:
            path.unlink(missing_ok=True)
            path.with_suffix(".json").unlink(missing_ok=True)
        return False
    try:
        return os.write(descriptor, data) == len(data)
    except OSError:
        return False
    finally:
        os.close(descriptor)


def tell(entry):
    """Runs /after-switch in the session of ENTRY: presses its key at the prompt of its tmux pane, text typed or not,
    or has the root service press it outside tmux. True when it pressed."""
    pane = entry.get("pane")
    if not pane:
        return press_from_root(entry.get("pid"), entry.get("start"), TELL)
    return prompt_of(pane, entry.get("pid")) is not None and press_chord(pane, "C-r")


def login_alias(model):
    """The alias of /model that takes the place of MODEL, a model only a gateway serves, on a claude.ai login: the first
    family of opus, fable, sonnet and haiku its name holds, or default for a name that holds none. None for an alias
    Claude Code resolves itself and for a claude- model of Anthropic's, which stay, and for no model."""
    if not isinstance(model, str) or not model.strip():
        return None
    name = model.strip()
    if name.endswith("[1m]"):
        name = name[:-len("[1m]")]
    if name in ALIASES or name.startswith("claude-"):
        return None
    return next((family for family in FAMILIES if family in name.lower()), "default")


def serves_name(account, name):
    """True when ACCOUNT takes the model NAME as it is: an alias of Claude Code anywhere, which resolves there; a model of
    Anthropic's, claude-..., on an account of Anthropic's, None, and on a gateway key that names no model; on any other
    gateway key one of its names, or that same model at that version for a name without a gateway's route, which is
    what a session's alias was asked as on Anthropic's accounts. A gateway's route is its own."""
    if not isinstance(name, str) or not name.strip():
        return False
    if is_alias(name):
        return True
    names = None if account is None or first_party(account) else gateway_names(account)
    text = without_longer(name).lower()
    if names is None:
        return text.startswith("claude-")
    if "/" not in text and any(same_model(text, known) for known in names):
        return True
    return text in (without_longer(known).lower() for known in names)


def same_target(first, second):
    """True when FIRST and SECOND, models of settings.json, None for none, Claude Code's default, are one model: an
    alias and any name of its tier alike, other names at one version."""
    first = first if isinstance(first, str) and first.strip() else "default"
    second = second if isinstance(second, str) and second.strip() else "default"
    if is_alias(first) or is_alias(second):
        return tier_of(first) is not None and tier_of(first) == tier_of(second)
    return same_model(first, second)


def model_target(running, target, account=None, move=False):
    """The model a running session that runs RUNNING moves to by /model once a switch left the machine on ACCOUNT, None
    for one of Anthropic's, with TARGET the model of settings.json, the one new sessions start on, None for none. None
    where the session stays. A switch by hand that changed that model, MOVE, moves each session to it, but one that runs
    it already under a name ACCOUNT takes, an alias of its tier too (dev-ai's model sets, R10, and Lucas's Q6).
    Otherwise a session keeps its model where ACCOUNT takes it as it is, and moves to the alias of its family where
    ACCOUNT doesn't, Claude Code's default for a model that is no Claude. A session that sent nothing runs on Claude
    Code's default, RUNNING None."""
    target = target.strip() if isinstance(target, str) and target.strip() else None
    running = running.strip() if isinstance(running, str) and running.strip() else None
    if move and target is not None:
        current = running or "default"
        return None if same_target(current, target) and serves_name(account, current) else target
    if running is None or serves_name(account, running):
        return None
    return login_alias(running) or tier_of(running) or "default"


def transcript_of(session):
    """The transcript of the conversation SESSION is on, None while it has none."""
    identifier = session.get("sessionId")
    if not isinstance(identifier, str) or not SESSION_ID.fullmatch(identifier):
        return None
    return next(iter(sorted(PROJECTS.glob(f"*/{identifier}.jsonl"))), None)


def last_entries(path):
    """The entries at the end of the transcript PATH, the last first."""
    try:
        with open(path, "rb") as handle:
            size = handle.seek(0, os.SEEK_END)
            handle.seek(max(size - TRANSCRIPT_TAIL, 0))
            lines = handle.read().split(b"\n")
    except (OSError, TypeError):
        return
    # The first line read can be cut.
    for line in reversed(lines[1:] if size > TRANSCRIPT_TAIL else lines):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            yield entry


def local_command(entry):
    """The text of ENTRY when it is a command run in the session, as /model, or what such a command said."""
    content = (entry.get("message") or {}).get("content") if entry.get("type") == "user" else None
    if not isinstance(content, str) or entry.get("isSidechain"):
        return None
    return content if content.startswith(("<command-name>", "<local-command-")) else None


def started_with(pid):
    """The model the process PID was started with, by --model, None without one."""
    try:
        arguments = pathlib.Path(f"/proc/{int(pid)}/cmdline").read_bytes().decode(errors="replace").split("\0")
    except (OSError, TypeError, ValueError):
        return None
    for index, argument in enumerate(arguments):
        if argument == "--model" and index + 1 < len(arguments):
            return arguments[index + 1] or None
        if argument.startswith("--model="):
            return argument.partition("=")[2] or None
    return None


def running_model(session, before=None):
    """The model SESSION runs on: the model of the last request of its conversation, or the one a /model run since set,
    as its transcript has them. A session that sent none yet runs on the model it was started with, else BEFORE, the
    model of settings.json before the switch. None when nothing tells, as after a row picked in the list of /model,
    which the transcript names as a person reads it."""
    path = transcript_of(session)
    taken = False
    for entry in last_entries(path) if path else ():
        kind = entry.get("type")
        if kind == "api-request" and entry.get("querySource") == "repl_main_thread":
            model = (entry.get("params") or {}).get("model")
            return model if isinstance(model, str) and model else None
        # A transcript of before the requests were written: the model the reply was asked of.
        if kind == "assistant" and not entry.get("isSidechain") and isinstance(entry.get("requestedModel"), str):
            return entry["requestedModel"] or None
        command = local_command(entry)
        if command is None:
            continue
        if command.startswith("<local-command-stdout>") and MODEL_SET in command:
            taken = True
        elif "<command-name>/model</command-name>" in command and taken:
            found = COMMAND_ARGS.search(command)
            return (found.group(1).strip() or None) if found else None
    return started_with(session.get("pid")) or before


def model_set(session, alias, since):
    """True once the transcript of SESSION says /model ALIAS set its model, run at the time SINCE, in milliseconds, or
    later."""
    path = transcript_of(session)
    taken = False
    for entry in last_entries(path) if path else ():
        when = epoch_ms(entry.get("timestamp"))
        if when is not None and when < since - 2000:
            return False
        command = local_command(entry)
        if command is None:
            continue
        if command.startswith("<local-command-stdout>") and MODEL_SET in command:
            taken = True
        elif "<command-name>/model</command-name>" in command:
            found = COMMAND_ARGS.search(command)
            return taken and found is not None and found.group(1).strip() == alias
    return False


def stopped_since(session, since):
    """True when the last turn of SESSION ended on an error of the API at the time SINCE, in milliseconds, or later: the
    model of the gateway it went on asking for, refused by the login, or a limit."""
    path = transcript_of(session)
    for entry in last_entries(path) if path else ():
        if entry.get("type") not in ("user", "assistant") or entry.get("isSidechain") or local_command(entry):
            continue
        when = epoch_ms(entry.get("timestamp"))
        return entry.get("type") == "assistant" and entry.get("isApiErrorMessage") is True \
            and when is not None and when >= since - 2000
    return False


def settings_model():
    """The model of settings.json, the one new sessions start on: None without one, False when it can't be read."""
    data = load(os.path.realpath(SETTINGS))
    if data is None:
        return False
    model = data.get("model")
    return model if isinstance(model, str) and model else None


def put_back_model(typed, target):
    """/model TYPED also saved TYPED as the model new sessions start on: settings.json gets back TARGET, the model the
    switch gave it, None for none, unless another program or the user changed it since. It's written behind its link,
    with its mode, owner and group, under the lock of the accounts, as claude-switch writes it. False while a switch
    holds the accounts, for a try later."""
    if target is False or (target is not None and not isinstance(target, str)):
        return True
    path = pathlib.Path(os.path.realpath(SETTINGS))
    with remote_lock(".lock") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        data = load(path)
        current = data.get("model") if data is not None else False
        if current != (None if typed == "default" else typed) or current == target:
            return True
        if target is None:
            data.pop("model", None)
        else:
            data["model"] = target
        temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        try:
            info = os.stat(path)
            with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as handle:
                handle.write(json.dumps(data, indent=2) + "\n")
            os.chmod(temporary, stat.S_IMODE(info.st_mode))
            try:
                os.chown(temporary, info.st_uid, info.st_gid)
            except OSError:
                pass
            os.replace(temporary, path)
        except OSError:
            temporary.unlink(missing_ok=True)
    return True


def pane_line(pane, row):
    """The text of the row ROW of PANE, None when tmux can't say."""
    line = tmux("capture-pane", "-p", "-t", pane, "-S", str(row), "-E", str(row))
    return None if line is None else line.rstrip("\n").replace(chr(0xA0), " ").rstrip()


def type_model(pane, pid, alias):
    """Types /model ALIAS in PANE, which runs the Claude Code of PID, where its cursor waits at the start of the prompt,
    nothing typed there, a hint of Claude Code's aside, then Enter: True once sent. Where it finds the prompt was not
    empty, it takes back what it typed and sends nothing."""
    cursor = cursor_of(pane, pid)
    line = pane_line(pane, cursor[1]) if cursor else None
    prompt = next((mark for mark in PROMPTS if line is not None and (line == mark or line.startswith(f"{mark} "))),
                  None)
    if prompt is None or cursor[0] != len(prompt) + 1:
        return False
    text = f"/model {alias}"
    if tmux("send-keys", "-t", pane, "-l", text) is None:
        return False
    # Text and Enter that arrive together read as a paste, which Claude Code doesn't send.
    time.sleep(0.5)
    cursor = cursor_of(pane, pid)
    if cursor is None or pane_line(pane, cursor[1]) != f"{prompt} {text}" or cursor[0] != len(prompt) + 1 + len(text):
        tmux("send-keys", "-t", pane, *["BSpace"] * len(text))
        return False
    return tmux("send-keys", "-t", pane, "Enter") is not None


def model_question(pane, pid):
    """True when PANE shows the dialog /model opens while the conversation is cached for the model it leaves, its Yes
    chosen, while it runs the Claude Code of PID, out of copy mode."""
    screen = tmux("capture-pane", "-p", "-t", pane) if cursor_of(pane, pid) else None
    lines = [line.replace(chr(0xA0), " ").strip() for line in (screen or "").splitlines()]
    if MODEL_QUESTION not in lines:
        return False
    below = lines[len(lines) - 1 - lines[::-1].index(MODEL_QUESTION):]
    chosen = next((line[2:] for line in below if line.startswith(f"{PROMPTS[0]} ")), "")
    return MODEL_YES.match(chosen) is not None


def model_from_root(pid, start, alias):
    """Has the claude-switch-remote service run /model ALIAS in the session PID that started at START, outside tmux:
    True once it says the model is set. It types at the prompt only where nothing was typed, and says Yes in the dialog
    of /model, on what the session draws."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            # It waits for what the session draws after each key.
            connection.settimeout(60)
            connection.connect(REMOTE_SOCKET)
            connection.sendall(f"{int(pid)} {int(start)} m {alias}\n".encode())
            answer = connection.makefile("rb").readline()
    except (OSError, TypeError, ValueError):
        return False
    return answer.strip() == b"switched"


def remote_lock(name):
    STORE.mkdir(mode=0o700, parents=True, exist_ok=True)
    return open(os.open(STORE / name, os.O_WRONLY | os.O_CREAT, 0o600), "w")


def command_remote_save(arguments):
    """Remembers the running sessions before a switch: each with its tmux pane, or none when it runs elsewhere, and
    whether it has Remote Control on, which the switch takes from it. A session still waiting from a switch before
    stays as it was, unless it has Remote Control on again. Binds the keys that bring Remote Control back and run
    /after-switch, and writes /after-switch when it isn't there: Claude Code reads both before the sessions are idle
    again. With --model, once a switch changed the account or the model, each running session is remembered to follow,
    with the model settings.json had before, BEFORE, the one the switch gave it, and the account it went to, --account,
    a file of the store, none for one of Anthropic's: to the new model where --by-hand changed it, else off a model the
    account doesn't take, see model_target. A session the switch didn't otherwise remember gets /after-switch only once
    an error stopped its turn since."""
    now = now_ms()
    following = arguments.model is not None
    target = settings_model() if following else False
    move = bool(arguments.by_hand) and isinstance(target, (str, type(None))) \
        and not same_target(arguments.model or None, target)
    with remote_lock(".remote.lock") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        kept = {entry.get("pid"): entry for entry in (load(REMOTE) or {}).get("sessions", []) if isinstance(entry, dict)}
        recorded = set()
        for session in running_sessions():
            recorded.add(session.get("pid"))
            remote = isinstance(session.get("bridgeSessionId"), str)
            waiting = kept.get(session.get("pid"))
            fresh = waiting is None or waiting.get("start") != session.get("procStart")
            if fresh or (remote and not following):
                kept[session.get("pid")] = {"pid": session.get("pid"), "start": session.get("procStart"),
                                            "pane": pane_of(session), "name": name_of(session), "since": now,
                                            "remote": remote and not following, "off": False, "typed": None,
                                            "tries": 0, "tell": not following}
            if following:
                kept[session.get("pid")].update(model="due", before=arguments.model or None, target=target,
                                                model_since=now, alias=None, model_typed=None, model_tries=0,
                                                move=move, account=arguments.account or None)
        # The sessions Claude Code keeps no record of, those of Yep Anywhere for instance, known by their waiter alone:
        # no Remote Control or model of theirs to bring back.
        for session in waiters():
            pid, waiting = session.get("pid"), kept.get(session.get("pid"))
            if pid in recorded or (waiting is not None and waiting.get("start") == session.get("procStart")):
                continue
            kept[pid] = {"pid": pid, "start": session.get("procStart"), "pane": None, "name": name_of(session),
                         "since": now, "remote": False, "off": False, "typed": None, "tries": 0, "tell": not following,
                         "waiter": True}
        write_private(REMOTE, {"sessions": list(kept.values())})
    if kept and key_bindings(write=True)[TELL] == "bound":
        write_message()
    return 0


def command_remote_held(arguments):
    """The sessions a switch would take Remote Control from for good: outside tmux, unless the root service can press
    the key there, or with --all every one, as a switch to a long-lived token does, where Remote Control can't run."""
    held = [name_of(session) for session in with_remote_control()
            if arguments.all or (not in_its_pane(session) and not through_root(session, ("bound", "free")))]
    for name in held:
        print(name)
    return 0 if held else 1


def reached(session):
    """True when claude-switch can type in SESSION: in its tmux pane, or through the root service outside tmux, where
    the session has a terminal of its own."""
    return in_its_pane(session) or (root_service() and own_terminal(session.get("pid")))


def command_remote_would(arguments):
    """What a switch that leaves the machine on --account, a file of the store, none for an account of Anthropic's,
    with --target the model of settings.json, would do to the running sessions, as a JSON array: each one's name,
    where it runs, terminal, or yep-anywhere for a session Claude Code keeps no record of, known by its waiter alone,
    whether claude-switch reaches it to type /model there, the model it runs and the one it would move to, null where it
    stays, as model_target has them after a switch by hand, --by-hand, or by rotation. settings.json holds the model
    before the switch. Nothing changes."""
    account = load(arguments.account) if arguments.account else None
    account = account if isinstance(account, dict) else None
    before = settings_model()
    before = before if isinstance(before, str) else None
    move = bool(arguments.by_hand) and not same_target(before, arguments.target)
    sessions, recorded = [], set()
    for session in running_sessions():
        recorded.add(session.get("pid"))
        running = running_model(session, before)
        sessions.append({"name": name_of(session), "where": "terminal", "reached": bool(reached(session)),
                         "from": running, "to": model_target(running, arguments.target, account, move)})
    for session in waiters():
        if session.get("pid") in recorded:
            continue
        running = running_model(session, before)
        sessions.append({"name": name_of(session), "where": "yep-anywhere", "reached": False, "from": running,
                         "to": model_target(running, arguments.target, account, move)})
    print(json.dumps(sessions))
    return 0


def remote_step(entry, now):
    """Moves one remembered session on: Remote Control first where the switch took it, then to the model the switch
    gave it, see model_step, then /after-switch. Returns back, lost, told or gone once it's done with, None while it
    waits."""
    if entry.get("waiter"):
        session = waiter_session(entry.get("pid"), entry.get("start"))
    else:
        session = live_session(SESSIONS / f"{entry.get('pid')}.json")
    if session is None or session.get("procStart") != entry.get("start"):
        return "gone"
    if answer_question(entry, session, now):
        return None
    if entry.get("remote", True) and entry.get("back") is None and entry.get("ended") is None:
        outcome = remote_control_step(entry, session, now)
        if outcome == "back":
            entry["back"] = now
            rename(entry, session)
            return None
        if outcome is None or entry.get("model") != "due":
            return outcome
        # Said once the model followed too.
        entry["ended"] = outcome
    if entry.get("model") == "due":
        outcome = model_step(entry, session, now)
        if outcome is None:
            return None
        entry["model"] = outcome
        if outcome == "moved":
            entry["model_moved"] = now
    if entry.get("ended") is not None:
        return entry["ended"]
    return tell_step(entry, session, now)


def model_step(entry, session, now):
    """Moves the session of ENTRY to the model a switch gave it, model_target's, once it waits at its prompt: off the
    model of a gateway the machine left, the alias of its family the login serves, or to the new model of a switch by
    hand. /model and that model, typed in its tmux pane where nothing is typed at its prompt, or by the
    claude-switch-remote service outside tmux, and Yes in the dialog Claude Code opens first while the conversation is
    cached for the model it leaves. Then settings.json gets back the model the switch gave it, which /model changes
    too. Returns moved, kept or lost once done with, None while it waits."""
    pane, alias, typed = entry.get("pane"), entry.get("alias"), entry.get("model_typed")
    if typed is not None:
        if model_set(session, alias, typed):
            return "moved" if put_back_model(alias, entry.get("target", False)) else None
        if pane and session.get("status") == "waiting" and session.get("waitingFor") == OPEN_DIALOG \
                and (entry.get("model_yes") or 0) < REMOTE_TRIES and model_question(pane, entry.get("pid")):
            # The dialog of /model opens on Yes.
            tmux("send-keys", "-t", pane, "Enter")
            entry["model_yes"] = (entry.get("model_yes") or 0) + 1
            return None
        if now - typed <= REMOTE_BACK * 1000:
            return None
    elif alias is None or entry.get("model_seen") != session.get("statusUpdatedAt"):
        # What the session runs on, read again whenever its status changed: a turn may have moved it meanwhile.
        account = load(entry["account"]) if isinstance(entry.get("account"), str) else None
        alias = model_target(running_model(session, entry.get("before")), entry.get("target"),
                             account if isinstance(account, dict) else None, entry.get("move") is True)
        entry.update(alias=alias, model_seen=session.get("statusUpdatedAt"))
    if alias is None:
        return "kept"
    if session.get("status") == "waiting" and session.get("waitingFor") != OPEN_DIALOG:
        # It waits on you, for as long as you're away maybe: the wait starts again once you answered.
        entry["model_asked"] = now
    if now - max(entry.get("model_since") or now, entry.get("model_asked") or 0) > REMOTE_WAIT * 1000 \
            or (entry.get("model_tries") or 0) >= REMOTE_TRIES:
        return "lost"
    if session.get("status") not in AT_PROMPT or now - (entry.get("model_tried") or 0) < REMOTE_BACK * 1000:
        return None
    if pane:
        sent = type_model(pane, entry.get("pid"), alias)
    elif root_service() and own_terminal(session.get("pid")):
        sent = model_from_root(entry.get("pid"), entry.get("start"), alias)
    else:
        return "lost"
    # Text typed at the prompt is waited out, a command that didn't take counts.
    entry["model_tried"] = now_ms()
    if sent:
        entry["model_typed"] = entry["model_tried"]
        entry["model_tries"] = (entry.get("model_tries") or 0) + 1
    return None


def remote_control_step(entry, session, now):
    """Brings Remote Control back in the session of ENTRY. Returns back, lost or gone once it's done with, None while
    it waits."""
    connected = isinstance(session.get("bridgeSessionId"), str)
    if not entry.get("off"):
        # Until it dropped Remote Control it's on the account it had: a session that keeps it needs nothing.
        if not connected:
            entry["off"] = True
            entry["dropped"] = now
            # Outside tmux only the root service can press the key, in a session on a terminal of its own.
            return None if entry.get("pane") or through_root(session) else "lost"
        return "gone" if now - entry.get("since", now) > REMOTE_DROP * 1000 else None
    if connected:
        return "back"
    tries = entry.get("tries") or 0
    pane = entry.get("pane")
    if entry.get("typed") and now - entry["typed"] <= REMOTE_BACK * 1000:
        if pane and session.get("status") == "waiting" and remote_dialog(pane, entry.get("pid")):
            # The key came while Remote Control was still on, and opened its dialog. Escape closes it, as its Continue
            # does, once a try, and the next try waits as long again.
            tmux("send-keys", "-t", pane, "Escape")
            entry["typed"] = None
            entry["dropped"] = now_ms()
        return None
    if session.get("status") == "waiting" and session.get("waitingFor") != OPEN_DIALOG:
        # It waits on you, for as long as you're away maybe: the wait starts again once you answered.
        entry["asked"] = now
    if tries >= REMOTE_TRIES or now - max(entry.get("since", now), entry.get("asked") or 0) > REMOTE_WAIT * 1000:
        return "lost"
    if now - (entry.get("dropped") or entry.get("since", now)) < REMOTE_OFF * 1000:
        return None
    status = session.get("status")
    # Text and Enter only at the prompt: a busy session can open a permission prompt meanwhile, which an Enter would
    # answer. The key does nothing there.
    done = status in TAKES_KEY and press(entry, tries, status in AT_PROMPT, title_of(session))
    if done:
        entry["typed"] = now_ms()
        entry["tries"] = tries + 1
        entry["named"] = done == "named"
    return None


def tell_step(entry, session, now):
    """Runs /after-switch in the session of ENTRY once it waits at its prompt, a few seconds after Remote Control came
    back and its model moved, or after the switch where neither was due: handed to its waiter where one waits, else by
    its key. Nothing goes to a session used meanwhile: what it does shows as it happens. Returns back for a session
    that had Remote Control, told or gone for another, once it's done with, None while it waits."""
    if entry.get("waiter"):
        return waiter_tell_step(entry, session, now)
    done = "back" if entry.get("back") is not None else "gone"
    told = entry.get("told")
    # After a switch that left the account as it was, only a session that an error stopped since the switch goes on.
    if told is None and not entry.get("tell", True) \
            and not stopped_since(session, entry.get("model_since") or entry.get("since", now)):
        return done
    if told is not None and ((session.get("statusUpdatedAt") or 0) >= told
                             or session.get("status") not in AT_PROMPT):
        # It took: the session started a turn since.
        return "back" if done == "back" else "told"
    if told is None and session.get("status") not in AT_PROMPT:
        return done
    if key_bindings()[TELL] != "bound" or not MESSAGE.exists():
        return done
    waiting = waiter_of(entry.get("pid"), entry.get("start")) is not None
    # Outside tmux, with no waiter, only the root service can press the key, in a session on a terminal of its own.
    if not waiting and not entry.get("pane") and not (root_service() and own_terminal(session.get("pid"))):
        return done
    moments = [moment for moment in (entry.get("back"), entry.get("model_moved")) if moment is not None]
    ready = max(moments) if moments else entry.get("since", now)
    tells = entry.get("tells") or 0
    if told is not None and now - told <= REMOTE_BACK * 1000:
        return None
    if tells >= REMOTE_TRIES or now - ready > REMOTE_WAIT * 1000:
        return done
    if now - ready < REMOTE_SETTLE * 1000:
        return None
    # From before the key: the turn it starts can begin before the press is over.
    pressed = now_ms()
    if (waiting and hand_over(entry)) or tell(entry):
        entry["told"] = pressed
        entry["tells"] = tells + 1
    return None


def waiter_tell_step(entry, session, now):
    """Hands /after-switch to the waiter of a session Claude Code keeps no record of, one of Yep Anywhere for instance,
    which nothing tells waiting at its prompt: only once an error of the API stopped its last turn, since the switch
    where the switch didn't otherwise remember the sessions, as tell_step has it. Returns told or gone once it's done
    with, None while it waits."""
    since = 0 if entry.get("tell", True) else entry.get("since", now)
    if key_bindings()[TELL] != "bound" or not stopped_since(session, since):
        return "gone"
    if now - entry.get("since", now) < REMOTE_SETTLE * 1000:
        return None
    return "told" if hand_over(entry) else "gone"


def command_remote_restore(arguments):
    """Brings Remote Control back in the remembered sessions and runs /after-switch there, one step each second until
    none waits."""
    with remote_lock(".remote.restore.lock") as running:
        try:
            fcntl.flock(running, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return 1
        while True:
            with remote_lock(".remote.lock") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                waiting = []
                for entry in (load(REMOTE) or {}).get("sessions", []):
                    if not isinstance(entry, dict):
                        continue
                    outcome = remote_step(entry, now_ms())
                    if outcome is None:
                        waiting.append(entry)
                        continue
                    if entry.get("model") == "lost":
                        print(f"stuck\t{entry.get('name')}", flush=True)
                    if outcome != "gone":
                        print(f"{outcome}\t{entry.get('name')}", flush=True)
                if waiting:
                    write_private(REMOTE, {"sessions": waiting})
                else:
                    REMOTE.unlink(missing_ok=True)
            if not waiting:
                return 0
            time.sleep(1)


def main(argv):
    parser = argparse.ArgumentParser(prog="usage.py", description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("sessions")
    read = commands.add_parser("read")
    read.add_argument("--max-age", type=float, default=300)
    read.add_argument("--timeout", type=float, default=10)
    read.add_argument("files", nargs="*")
    for name in ("left", "first", "accounts"):
        command = commands.add_parser(name)
        command.add_argument("--five-hour", action="store_true")
        command.add_argument("files", nargs="*")
    for name in ("best", "order", "models"):
        command = commands.add_parser(name)
        if name == "best":
            command.add_argument("--hold")
            command.add_argument("--five-hour", action="store_true")
            command.add_argument("--models", action="store_true")
        command.add_argument("--active")
        command.add_argument("--order", default=",".join(KINDS))
        command.add_argument("--saved")
        command.add_argument("files", nargs="*")
    refuse = commands.add_parser("refuse")
    refuse.add_argument("--timeout", type=float, default=10)
    refuse.add_argument("file")
    refuse.add_argument("reason")
    refuse.add_argument("message", nargs="?", default="")
    why = commands.add_parser("why")
    why.add_argument("--five-hour", action="store_true")
    why.add_argument("file")
    learn = commands.add_parser("learn")
    learn.add_argument("--since", type=float, default=0)
    remote = commands.add_parser("remote")
    remote.add_argument("step", choices=("save", "restore", "held", "would"))
    remote.add_argument("--all", action="store_true")
    remote.add_argument("--model")
    remote.add_argument("--target")
    remote.add_argument("--account")
    remote.add_argument("--by-hand", action="store_true")
    arguments = parser.parse_args(argv)
    if arguments.command == "remote":
        return {"save": command_remote_save, "restore": command_remote_restore, "held": command_remote_held,
                "would": command_remote_would}[arguments.step](arguments)
    return {"sessions": command_sessions, "read": command_read, "left": command_left, "best": command_best,
            "order": command_order, "refuse": command_refuse, "why": command_why, "first": command_first,
            "accounts": command_accounts, "models": command_models, "learn": command_learn}[arguments.command](arguments)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
