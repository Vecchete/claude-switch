#!/usr/bin/env -S python3 -I
"""What each Claude account has left, the account the machine should be on, and whether a session is open. The
Windows port of share/usage.py, which it follows function by function: a session is told by the creation time of its
process, JSON is read as UTF-8, a reading another run has open is replaced once it lets go, claude-switch gets UTF-8,
and the keys that bring Remote Control back go to the console of a session, where Linux has its tmux pane.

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
all of those, until an order names it. A long-lived token is the subscription it was made on, ultra or
max as its reading shows. Within a kind, the account the machine is on stays while it has room, so one runs out
before the next one starts. Among the others, what expires first goes first: the week that resets soonest, a gateway
budget that resets before one that doesn't, credit nobody can read last.

    usage.py sessions                     exit 0 when Claude Code has a session open here, 1 when not: one with its
                                          record in ~/.claude/sessions, or one whose waiter waits
    usage.py read [--max-age S] [--timeout S] FILE...
                                          read again the accounts whose reading is older than S seconds (300), a
                                          full one too: a limit reset can give it room before its reset time
    usage.py left [--five-hour] FILE...   FILE, a tab and what it has left, one line each, with the time of a reading
                                          more than an hour old where the account can't be read now
    usage.py order [--active FILE] [--order KIND,...] [--saved PATH] FILE...
                                          the accounts in the order the best one is taken from, one a line
    usage.py best [--hold FILE] [--active FILE] [--order KIND,...] [--saved PATH] [--five-hour] FILE...
                                          the account the machine should be on, the first with room in that order,
                                          whatever models it serves; exit 1 when none has room
    usage.py learn [--since MS]           keep what each tier of Claude Code resolves to on Anthropic's own
                                          accounts: the newest model of each tier the main thread of a running
                                          session asked for since MS, a time in milliseconds, under Anthropic's
                                          own name
    usage.py refuse [--transcript PATH] FILE REASON [MESSAGE]
                                          FILE refused a session for REASON: rate_limit, billing_error, budget,
                                          authentication_failed, oauth_org_not_allowed or account_on_hold. Prints
                                          why, as a phrase. PATH is the transcript of the session, whose error says
                                          when its limit resets where FILE can't be read
    usage.py why [--five-hour] FILE       why FILE can't be used now, as a phrase, exit 1 when it can
    usage.py first [--five-hour] FILE...  the account that has room again first, and when
    usage.py accounts [--five-hour] [--own MODEL] FILE...
                                          what list --json says of each account, from the readings kept, as a JSON
                                          array: its kind, what a person reads of it, whether it has room and why
                                          not, its limits or its budget, when it was read, its models and default
                                          model, and the model a session opened there starts with, from MODEL, the
                                          person's own, never a secret
    usage.py remote save [--model BEFORE] [--account FILE] [--moved] [--left FILE]
                                          remember the running sessions before a switch to another claude.ai
                                          account, and which have Remote Control on, which the switch takes from
                                          them, and those Claude Code keeps no record of whose waiter waits. Bind
                                          Ctrl+X Ctrl+Q to /remote-control and Ctrl+X Ctrl+R to /after-switch in
                                          ~/.claude/keybindings.json, and write /after-switch, a skill of Claude
                                          Code, when it isn't there or is an earlier version's.
                                          With --model, once a switch left the machine on another account, FILE
                                          for a gateway key, remember every running session for restore to keep its
                                          model under that account's name for it, with BEFORE, the model of
                                          settings.json before the switch, and the one settings.json has now. With
                                          --moved, once the account changed, those a limit or another error of the
                                          account left stopped get /after-switch too, however long ago, and those
                                          that may have wrapped up at its 5-hour limit when FILE of --left, the
                                          account left, is at it
    usage.py remote again --account FILE  remember the sessions an error of their account stopped, once FILE, the
                                          account the machine is on, has room again without a switch, for restore to
                                          hand them /after-switch: exit 1 when there are none
    usage.py remote woken --session ID    remember the session ID, which the hook of claude-switch wakes, for restore
                                          to leave the menu of the limit that stopped it, where the wake waits: exit 1
                                          when it shows none
    usage.py remote restore               run /remote-control in each session that had it once Claude Code dropped
                                          Remote Control there and turned it off, and the session takes keys: at its
                                          prompt, idle or with a command of its own running in the background, or
                                          busy with a turn, which goes on. Press Ctrl+X Ctrl+Q at its prompt, in its
                                          console on Windows and its tmux pane elsewhere, or have the
                                          claude-switch-remote service press it outside tmux. In a console or in
                                          tmux, type /remote-control and its name instead at the empty prompt of a
                                          session at its prompt that was given one, so Remote Control keeps it, and
                                          close with Escape the dialog of Remote Control the key opened anyway.
                                          Elsewhere rename a session that was given a name on claude.ai once Remote
                                          Control is back, with the login of the account the machine is on.
                                          After a switch, move each session whose model the account takes under
                                          another name to that name, at the same version, an alias where the account
                                          resolves it so: type /model and the name at its empty prompt, in its console
                                          or its tmux pane, Yes in the dialog Claude Code opens first while the
                                          conversation is cached, or have the service do it outside tmux, then put
                                          back the model of settings.json, which /model changes too. A session on a
                                          model the account doesn't serve is left as it is: it stops at its next
                                          request.
                                          Then hand /after-switch to the waiter of every session at its prompt, or
                                          press Ctrl+X Ctrl+R the same way where no waiter waits, so it shows its last
                                          reply again, or carries on with the work a usage limit stopped, and after a
                                          switch to a long-lived token or a key, or off a gateway, in a session with
                                          work to carry on alone. A session known by its waiter alone gets it once an
                                          error stopped its turn.
                                          Leave the menu Claude Code opens at a limit that resets more than 24 hours
                                          later, by its own Stop and wait, in a session that goes on, before anything
                                          else: nothing reaches the session until then.
                                          Answer Claude Code's question about the account, when it names two
                                          accounts kept here, as the user would: Continue, and don't ask again, then
                                          Continue, on what the console or the pane shows, outside tmux through the
                                          service, which reads what the session draws. Prints back, lost or told, a
                                          tab and the name of each session, stuck where the gateway's model stays,
                                          menu where a session waits at the menu of a limit that nothing here can
                                          leave, and held where Claude Code holds the words of a hook, see
                                          unanswered, and no key reaches it, exit 1 when another restore runs
    usage.py remote held [--all]          the sessions with Remote Control on that restore can't reach, outside tmux
                                          without the service, or on Windows outside a terminal whose console it can
                                          read, or with --all every one: Remote Control can't run on a long-lived
                                          token. One name a line, exit 1 when there are none
    usage.py remote bind                  bind the two keys of save in ~/.claude/keybindings.json, and write
                                          /after-switch, before a session needs them
    usage.py remote unbind                take out of ~/.claude/keybindings.json the two keys save bound, and
                                          /after-switch, unless the user changed it, once claude-switch is removed.
                                          Print the files it changed, one a line
    usage.py remote console PID line|screen|text TEXT|enter|escape|ctrl LETTER
                                          Windows, for restore: where the cursor of the console of the process PID is
                                          on its line, a tab and the text of that line, or the lines the console
                                          shows, or TEXT, Enter, Escape or Ctrl and LETTER pressed there
"""
import argparse
import concurrent.futures
import contextlib
import datetime
import errno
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

WINDOWS = os.name == "nt"
if WINDOWS:
    import msvcrt
else:
    import fcntl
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
         "sign-in": 60 * MINUTE, "closed": 24 * 60 * MINUTE}
# LEFT shows when a reading older than this was taken, once the account can't be read.
OLD_READING = 60 * MINUTE
# How Claude Code names an error its account caused, as its StopFailure hook does, and how a gateway or the API says
# that a budget is spent, which comes under another name. budget_tokens are those of the thinking.
ACCOUNT_ERRORS = ("rate_limit", "billing_error", "authentication_failed", "oauth_org_not_allowed", "account_on_hold")
SPENT = re.compile(r"budget(?!_tokens)|credit balance|insufficient_quota|spend limit", re.IGNORECASE)
# How long before a switch a turn may have wrapped up at the 5-hour limit of the account left: the watch, which
# switches then, looks every 5 minutes.
WRAPPED_UP = 10 * MINUTE
# How long after a limit's reset a session it stopped is woken at the earliest, and one where Claude Code waits for the
# reset itself: it goes on there a while later, 76 seconds in 2.1.357. How often claude-switch wakes one session within
# 6 hours once an account has room again.
RESET_MARGIN, OWN_WAIT = MINUTE, 10 * MINUTE
AGAIN_MAX, AGAIN_WINDOW = 3, 6 * 60 * MINUTE
# The sessions a switch took Remote Control from, and how far bringing it back went.
REMOTE = STORE / ".remote.json"
# The sessions that had Remote Control when the machine went to a long-lived token, until the next switch to a claude.ai
# account: it can't run on a token, and Claude Code drops it there some hours after the switch.
REMOTE_ASIDE = STORE / ".remote-aside.json"
# In seconds: how long a session has to drop Remote Control after the switch, which Claude Code does within seconds,
# how long it has to be back once /remote-control was run, and how long a session is waited for to take the key, the
# time it waits on you aside. It's run 3 times at most: a dialog can be open when the key is pressed outside tmux,
# where nothing shows it.
REMOTE_DROP = float(os.environ.get("CLAUDE_SWITCH_REMOTE_DROP") or 60)
REMOTE_BACK = float(os.environ.get("CLAUDE_SWITCH_REMOTE_BACK") or 30)
REMOTE_WAIT = float(os.environ.get("CLAUDE_SWITCH_REMOTE_WAIT") or 900)
REMOTE_TRIES = 3
# Where the waiter of each Claude Code process, wake.py, which Claude Code runs at the start of each session and at the
# end of each turn, keeps its record, PID-START.json. It waits for /after-switch on a named pipe on Windows, see
# wake_pipe, and elsewhere on the FIFO beside its record, PID-START.fifo.
WAKE = STORE / ".wake"
# When each session was woken, one file a session, a time in milliseconds a line: the hook keeps it too.
WOKEN = STORE / ".woken"
# The words of /after-switch a waiter gets, at most, in bytes: below PIPE_BUF, they go in one write.
WORDS_MAX = 3800
# How long Remote Control is back before /after-switch goes: the new connection uploads the conversation first.
REMOTE_SETTLE = float(os.environ.get("CLAUDE_SWITCH_REMOTE_SETTLE") or 5)
# How long the words of a hook wait in a conversation before a request goes out with them: Claude Code writes them down
# and asks what the account has left, then starts the turn, or holds it.
REMOTE_HOLD = float(os.environ.get("CLAUDE_SWITCH_REMOTE_HOLD") or 8)
# How long before the claude-switch-remote service is asked again, where it did the same for the session a moment ago.
REMOTE_AGAIN = float(os.environ.get("CLAUDE_SWITCH_REMOTE_AGAIN") or 3)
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
# The menu Claude Code opens in a terminal, once for each reset, when a turn met a limit that resets more than 24 hours
# later, or any limit where the user turned going on at a reset off, 2.1.234 and later: its title and the row it opens
# on, which only closes it. Another one signs in again, for a higher plan. What wakes the session waits behind it.
MENU = "What do you want to do?"
MENU_STOP = "Stop and wait for limit to reset"
# What Claude Code writes in the conversation as it starts to wait for a reset itself, and once the user cancelled that
# wait, or turned it off in that menu. It says the latter with other words behind it where a restart or a move of the
# session ended the wait.
WAITING = re.compile(r".*\bset to continue automatically\b", re.DOTALL)
CANCELLED = re.compile(r"Automatic continue cancelled\b.*/rate-limit-options", re.DOTALL)
# What a session that waits records in waitingFor while a dialog of its own is open, the one the key of Remote Control
# opens too early for one. Anything else, a permission prompt or a question, waits on you.
OPEN_DIALOG = "dialog open"
# The statuses of a session that waits at its prompt: idle, or shell, which Claude Code records instead while a command
# it started in the background runs, a Monitor or a background Bash.
AT_PROMPT = ("idle", "shell")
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

claude-switch moved this machine to another Claude account, or its account takes requests again, so a usage limit you
met doesn't stop you anymore. If Remote Control was on here, it may have reconnected under another account, so the
Claude app may be missing your last reply.

If a usage limit stopped your last turn with work still to do, whether it cut you off or you wrapped up early with a
summary of what's left, carry on with that work now, from where it stopped, as if the limit had reset. Do the same
if an error stopped it. If it ended with a reply and nothing was left to do, send that reply again in full, as it
was, without running anything. If I interrupted you, don't carry on: just say where you stopped. If there is nothing
to repeat yet, say so in one line.
"""
# The texts earlier versions wrote, by their SHA-256, which a switch replaces with this one. One the user changed stays
# as it is.
EARLIER_MESSAGES = {"25d2d7ee3973259294e9cbaa9d8698e1f42c55cc5c0e9edad87374dcadea8ec6",
                    "6901eb1b7511cd7f9aa08ed8a911de47e9f3ac8f48c0afac4c9f1affcecb7df0"}
# The claude-switch-remote service, which runs as root: only root can press a key in a session outside tmux. Windows
# needs none, since a console takes key presses from any process of the same user.
REMOTE_SOCKET = os.environ.get("CLAUDE_SWITCH_REMOTE_SOCKET") or "/run/claude-switch-remote.sock"
# Once the machine left a gateway for a claude.ai login or a long-lived token, a running session on a model only the
# gateway serves moves to the login's name for that model at its version: /model and that name, typed at the session's
# prompt. Claude Code keeps a session's model whatever settings.json says (2.1.345). The aliases it resolves itself
# stay, and so do Anthropic's claude- models. The name goes without [1m]: Opus 5.5 and Sonnet 5.5 have the longer
# context of their own.
FAMILIES = ("opus", "fable", "sonnet", "haiku")
# The models an account of Anthropic's offers for its default: the aliases of /model, which track Anthropic's newest.
OFFERED = ("opus", "sonnet", "haiku", "fable")
ALIASES = ("default", "best", "opusplan") + FAMILIES
SETTINGS = HOME / ".claude" / "settings.json"
PROJECTS = HOME / ".claude" / "projects"
SESSION_ID = re.compile(r"[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}")
COMMAND_ARGS = re.compile(r"<command-args>(.*?)</command-args>", re.S)
# How much of the end of a transcript is read for the last request of its conversation.
TRANSCRIPT_TAIL = 4 * 1024 * 1024
# What Claude Code 2.1.337 and later say once /model switched, in the session and its transcript, and the dialog it
# opens first while the conversation is cached for the model it leaves: its title, and its first row, chosen, which goes
# on.
MODEL_SET = "Set model to"
MODEL_QUESTION = "Switch model?"
MODEL_YES = re.compile(r"(?:\d+\. )?Yes, switch to \S")


def now_ms():
    return int(time.time() * 1000)


def load(path):
    """The JSON object in PATH, None when there is none. UTF-8, whatever the code page of Windows, and a BOM a Windows
    editor may have added is skipped."""
    try:
        data = json.loads(pathlib.Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def replace(source, target):
    """os.replace. On Windows a file another run reads can't be replaced for a moment, so it tries again."""
    for _ in range(49 if WINDOWS else 0):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            time.sleep(0.1)
    os.replace(source, target)


def write_private(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as handle:
        handle.write(json.dumps(data))
    replace(temporary, path)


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
    it. UTF-8, whatever the code page of Windows."""
    try:
        text = pathlib.Path(path).read_text(encoding="utf-8-sig") if path else ""
    except (OSError, ValueError):
        return []
    return [name.strip() for name in text.splitlines() if name.strip()]


def prioritized(files, accounts, now, order, active, saved):
    """FILES in the order the best account is taken from: the ones SAVED names first, in its order, whatever their
    kind and whichever the machine is on, then the others as rank puts them, those added last after them all, in
    the order they were added, the ones kept before that was written down first."""
    place = {}
    for index, name in enumerate(saved):
        place.setdefault(name, index)

    def key(file):
        name = pathlib.Path(file).name
        if name in place:
            return (0, place[name])
        account = accounts.get(file) or {}
        ranked = rank(file, account, load(reading_path(file)), now, order, active)
        if account.get("last") is not True:
            return (1,) + ranked
        added = account.get("added_at")
        return (2, added if isinstance(added, int) else 0) + ranked

    # A backup comes right after the account it backs up, wherever it would rank itself: the same subscription.
    ranked = sorted(files, key=key)
    backed = backups_of(files, accounts)
    after = {}
    for file in ranked:
        if file in backed:
            after.setdefault(backed[file], []).append(file)
    return [each for file in ranked if file not in backed for each in [file] + after.get(file, [])]


# Model names, by the rule dev-ai's catalog of models keeps too, so both tell two names apart alike. A model's own name
# is its name without the [1m] that asks for the longer context, the route of a gateway before its last /, and an @...
# or a :... after it, in lower case. Its stem is its words but its version numbers, a date, 20261101 or 2026-11-01, and
# a revision, v1. Two names of one stem at one version are one model: vertex_ai/claude-opus-5-5 is claude-opus-5-5,
# which is no claude-opus-5-6, and claude-opus-5-5-fast is another model.
NAME_NUMBER = re.compile(r"\d+(?:\.\d+)*")
NAME_DAY = re.compile(r"(?:19|20)\d{6}")
NAME_YEAR = re.compile(r"(?:19|20)\d{2}")
NAME_TWO = re.compile(r"\d{2}")
NAME_REVISION = re.compile(r"v\d+")
LONGER = "[1m]"
# The model names of a gateway key that say what Claude Code's tiers resolve to there.
TIER_ENV = {family: f"ANTHROPIC_DEFAULT_{family.upper()}_MODEL" for family in FAMILIES}
# What each tier resolved to on Anthropic's own accounts, as learn last saw Claude Code ask for it.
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
    """What list --json says ACCOUNT offers, the models its default can be: the names of a gateway key; on Anthropic's
    own accounts and through a gateway key that names no model, the aliases of Claude Code's /model and the versions
    Claude Code was seen asking Anthropic for."""
    names = None if first_party(account) else gateway_names(account)
    if names is not None:
        return names
    return list(OFFERED) + sorted(set(learned_models().values()) - set(OFFERED))


def default_model_of(account):
    """The default model of ACCOUNT, the one a session opened while it is in use starts with: a gateway key's
    ANTHROPIC_DEFAULT_MODEL, else the default_model set on it. None without one."""
    if first_party(account):
        model = account.get("default_model")
        return model.strip() if isinstance(model, str) and model.strip() else None
    return key_env(account).get("ANTHROPIC_DEFAULT_MODEL") or None


def starts_on(account, own):
    """The model a session opened on ACCOUNT starts with: its default, else OWN, the person's own model, else Claude
    Code's own default, opus; an alias under the model it resolves to there: a gateway key's name for its tier, on
    Anthropic's accounts what Claude Code was seen asking for. None where that isn't known, so nothing is guessed."""
    model = default_model_of(account) or own or "opus"
    if not is_alias(model):
        return model
    tier = tier_of(model)
    names = None if first_party(account) else gateway_names(account)
    if names is None:
        return learned_models().get(tier)
    return key_env(account).get(TIER_ENV[tier]) or None


def learned_models():
    """What each tier resolved to on Anthropic's own accounts, as learn last saw it: {tier: model}."""
    data = load(LEARNED)
    data = data if isinstance(data, dict) else {}
    return {tier: data[tier] for tier in FAMILIES if isinstance(data.get(tier), str) and data[tier]}


def names_haiku(account):
    """True when the gateway key ACCOUNT says where Claude Code's background work goes, its Haiku."""
    env = key_env(account)
    if env.get(TIER_ENV["haiku"]) or env.get("ANTHROPIC_SMALL_FAST_MODEL"):
        return True
    return any(tier_of(name) == "haiku" for name in gateway_names(account) or ())


def served_name(account, model, learned):
    """The name ACCOUNT gives MODEL, the model a running session runs, at its version, with LEARNED what Claude Code
    asked Anthropic for: MODEL itself where ACCOUNT takes that name, an alias where ACCOUNT resolves it to that same
    model, else ACCOUNT's own name for that version. None where ACCOUNT doesn't serve it at that version."""
    tier = tier_of(model)
    longer = LONGER if model.strip().endswith(LONGER) and tier in ("opus", "sonnet") else ""
    alias = (model if is_alias(model) and without_longer(model) != "default" else tier + longer) if tier else None
    env = {} if first_party(account) else key_env(account)
    names = None if first_party(account) else gateway_names(account)
    if env.get("ANTHROPIC_MODEL"):
        # ANTHROPIC_MODEL goes before the model of settings.json: the key runs that model alone.
        return model if same_model(env["ANTHROPIC_MODEL"], model) else None
    if names is None:
        # Anthropic's own names, on its own accounts or through a gateway that takes Claude Code's names as they are.
        if tier is None:
            return None
        here = learned.get(tier)
        if not is_alias(model) and bare_name(model) == without_longer(model).lower():
            # Anthropic's own name for that model already.
            return model
        if here is None and is_alias(model) or same_model(here, model):
            return alias
        if name_parts(model)[1]:
            return "claude-%s-%s%s" % (tier, "-".join(str(number) for number in name_parts(model)[1]), longer)
        return None
    if tier is not None:
        # Claude Code's background work goes to the key's Haiku, which it must name.
        if not names_haiku(account):
            return None
        if model in names:
            # The same name there: running sessions keep it.
            return model
        own = env.get(TIER_ENV[tier])
        if own and same_model(own, model):
            return alias
        return next((each for each in names if same_model(each, model)), None)
    return model if model in names else next((each for each in names if same_model(each, model)), None)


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


def old_reading(file, account, now):
    """", read 30/12 00:25" for what LEFT shows from a reading more than an hour old, where the last try failed: what
    the account has left can't be read now, and what it had then must not pass for it. "" for any other."""
    reading = load(reading_path(file)) or {}
    at = reading.get("at")
    if not reading.get("error") or not at or now - at <= OLD_READING \
            or signed_out(account, now, reading) or refused_until(file, now):
        return ""
    taken = datetime.datetime.fromtimestamp(at / 1000)
    return taken.strftime(", read %H:%M" if taken.date() == datetime.date.today() else ", read %d/%m %H:%M")


def command_left(arguments):
    now = now_ms()
    for file in arguments.files:
        account = load(file)
        text = left_text(file, account, now, arguments.five_hour) if account else "-"
        print(f"{file}\t{text}{old_reading(file, account, now) if text != '-' else ''}")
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


def limit_met(path, now):
    """The limit a session met, as (phrase, until, names), from what Claude Code notes beside the error its transcript
    at PATH ends on. None without one of the last minute, or where it names no reset to come."""
    failed = next((entry for entry in last_entries(path) if api_error(entry)), None) if path else None
    if failed is None or (epoch_ms(failed.get("timestamp")) or 0) <= now - MINUTE:
        return None
    resets, kind = reset_of(failed)
    if resets is None or resets <= now:
        return None
    name = {"seven_day": "weekly", "five_hour": "window"}.get(kind)
    phrases = {"weekly": "reached its weekly limit", "window": "reached its 5-hour limit"}
    return phrases.get(name, "hit a usage limit"), resets, [name] if name else []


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
        # Where the account can't be read, its access token ran out say, the error itself says when the limit resets. A
        # quarter of an hour alone would send the machine back to an account at its limit, by its last reading (seen on
        # the PC on 2026-12-31).
        met = limit_met(arguments.transcript, now) if not binding and reading.get("error") else None
        if binding:
            text, until = binding
            limits = [name for _, _, name in used_up(reading, now)]
        elif met:
            text, until, limits = met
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
    elif reason == "oauth_org_not_allowed":
        text, until = "may not run Claude Code, by its organization", now + HOLDS["closed"]
    elif reason == "account_on_hold":
        text, until = "is on hold at Anthropic", now + HOLDS["closed"]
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


def started_at(pid):
    """When the process PID started, as Claude Code writes it in procStart, None when no process runs with that pid: the
    start time /proc gives it on Linux, the creation time of the process on Windows, in 100 ns since 1601 (on the PC on
    20/11/2026, the procStart of a running claude.exe was its creation time to the digit)."""
    if not WINDOWS:
        try:
            stat = pathlib.Path(f"/proc/{pid}/stat").read_text()
        except OSError:
            return None
        fields = stat.rpartition(")")[2].split()
        return fields[19] if len(fields) > 19 else ""
    import ctypes
    from ctypes import wintypes
    try:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        kernel.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        # PROCESS_QUERY_LIMITED_INFORMATION, which the processes of this user give without more rights.
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return None
        try:
            code = wintypes.DWORD()
            times = [wintypes.FILETIME() for _ in range(4)]
            # A process that ended can still be opened while something holds it: STILL_ACTIVE says it runs.
            if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value != 259:
                return None
            if not kernel.GetProcessTimes(handle, *(ctypes.byref(entry) for entry in times)):
                return None
            return str(times[0].dwHighDateTime << 32 | times[0].dwLowDateTime)
        finally:
            kernel.CloseHandle(handle)
    except Exception:
        return None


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


def account_answer(file, account, now, window=False, shared=(), own=None):
    """What list --json says of the account FILE, from the readings kept here and Claude Code's own when it's newer,
    which costs nothing. No secret goes in it. SHARED are the other logins of its subscription, see usable. OWN is the
    person's own model, for the model a session opened there starts with."""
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
    starts = starts_on(account, own)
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
        **({"starts": starts} if starts else {}),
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
            answers.append(account_answer(file, accounts[file], now, arguments.five_hour, shared.get(file, ()),
                                          getattr(arguments, "own", None) or None))
    print(json.dumps(answers))
    return 0


def live_session(path):
    """The record of a session at PATH while its process runs: the pid it was started with, started at the same
    moment. None for any other."""
    session = load(path)
    if session is None:
        return None
    try:
        running = started_at(int(session.get("pid")))
    except (TypeError, ValueError, OverflowError):
        return None
    started = session.get("procStart")
    if running is not None and (started is None or running == str(started)):
        return session
    return None


def command_sessions(arguments):
    return 0 if any(live_session(path) for path in SESSIONS.glob("*.json")) or waiters() else 1


def command_busy(arguments):
    """The Code sessions of Claude Desktop in the middle of a turn, which a restart of Desktop would cut: Claude Code
    marks one busy in its record (seen on the PC with 2.1.337, entrypoint claude-desktop)."""
    busy = []
    for path in sorted(SESSIONS.glob("*.json")):
        session = live_session(path)
        if session and session.get("entrypoint") == "claude-desktop" and session.get("status") == "busy":
            busy.append(name_of(session))
    for name in busy:
        print(name)
    return 0 if busy else 1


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


def console(pid, *request):
    """Windows: what usage.py remote console says of the console of the process PID, None when it can't. It runs apart,
    with no console of its own: a process is attached to one console at most, and this one keeps its own."""
    try:
        result = subprocess.run([sys.executable, "-I", str(pathlib.Path(__file__).resolve()), "remote", "console",
                                 str(pid), *request], stdin=subprocess.DEVNULL, capture_output=True, timeout=30,
                                creationflags=subprocess.DETACHED_PROCESS)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.decode("utf-8", "replace") if result.returncode == 0 else None


def cursor_of(pane, pid):
    """Where the cursor of PANE is, x and y, while it runs the Claude Code of PID, out of copy mode. None otherwise.
    tmux only: on Windows the console of PID is read instead, see prompt_of."""
    info = tmux("display-message", "-p", "-t", pane, "#{pane_pid}\t#{cursor_x}\t#{cursor_y}\t#{pane_in_mode}")
    try:
        pane_pid, x, y, mode = info.rstrip("\n").split("\t")
        pane_pid, x, y = int(pane_pid), int(x), int(y)
    except (AttributeError, ValueError):
        return None
    if mode != "0" or not descends(pid, pane_pid):
        return None
    return x, y


def cursor_line(pane, pid):
    """Where the cursor of PANE is on its line, and the text of that line, while it runs the Claude Code of PID, out of
    copy mode. On Windows the pane is the console of PID itself, which shows that program alone and has no copy mode for
    keys to go to: the line its cursor is on is read there. None when it can't be read."""
    if WINDOWS:
        x, _, line = (console(pid, "line") or "").partition("\t")
        try:
            x = int(x)
        except ValueError:
            return None
    else:
        cursor = cursor_of(pane, pid)
        line = tmux("capture-pane", "-p", "-t", pane, "-S", str(cursor[1]), "-E", str(cursor[1])) if cursor else None
        if line is None:
            return None
        x = cursor[0]
    return x, line.rstrip("\n").replace(chr(0xA0), " ").rstrip()


def screen_of(pane, pid):
    """The lines PANE shows while it runs the Claude Code of PID, out of copy mode, without the blanks around each: on
    Windows those of the window of the console of PID, which shows that program alone. None when they can't be read."""
    if WINDOWS:
        screen = console(pid, "screen")
    else:
        screen = tmux("capture-pane", "-p", "-t", pane) if cursor_of(pane, pid) else None
    return None if screen is None else [line.replace(chr(0xA0), " ").strip() for line in screen.splitlines()]


def row_chosen(line):
    """The text of LINE when it's the row a dialog of Claude Code marks, None for any other. In a console of Windows
    that isn't Windows Terminal the mark is > (2.1.302)."""
    return next((line[len(mark) + 1:].strip() for mark in (PROMPTS if WINDOWS else PROMPTS[:1])
                 if line.startswith(f"{mark} ")), None)


def prompt_of(pane, pid):
    """What PANE shows at its cursor while it runs the Claude Code of PID, out of copy mode: empty for the prompt with
    nothing typed, draft for the prompt with text, None for anything else."""
    found = cursor_line(pane, pid)
    if found is None:
        return None
    x, text = found
    if text in PROMPTS and x == len(text) + 1:
        return "empty"
    return "draft" if any(text.startswith(f"{prompt} ") for prompt in PROMPTS) else None


def remote_dialog(pane, pid):
    """True when PANE shows the dialog of Remote Control that says it isn't connected while it runs the Claude Code of
    PID, out of copy mode."""
    return any(line.endswith(DIALOG) for line in screen_of(pane, pid) or ())


def question_of(pane, pid):
    """Claude Code's question about the account as PANE shows it while it runs the Claude Code of PID, out of copy mode,
    read below its title alone: whether it's the confirmation, its rows, the one chosen, None when none is, and the
    texts that name its accounts. None when neither the question nor its confirmation shows."""
    lines = screen_of(pane, pid) or []
    titles = [index for index, line in enumerate(lines) if line.startswith((QUESTION, CONFIRMATION))]
    if not titles:
        return None
    title = lines[titles[-1]]
    confirming = title.startswith(CONFIRMATION)
    rows, chosen, accounts = [], None, [title[len(CONFIRMATION):]] if confirming else []
    for line in lines[titles[-1] + 1:]:
        marked = row_chosen(line)
        text = line if marked is None else marked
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
            chosen = chosen if marked is None else text
    return {"confirming": confirming, "rows": rows, "chosen": chosen, "accounts": accounts}


def limit_menu(pane, pid):
    """True when PANE shows the menu Claude Code opens at a limit while it runs the Claude Code of PID, out of copy
    mode, and Stop and wait, the row it opens on, is the one chosen, read below its title alone."""
    lines = screen_of(pane, pid) or []
    if MENU not in lines:
        return False
    below = lines[len(lines) - lines[::-1].index(MENU):]
    chosen = [text for text in map(row_chosen, below) if text is not None]
    return len(chosen) == 1 and re.fullmatch(rf"(?:\d+\. )?{re.escape(MENU_STOP)}", chosen[0]) is not None


def kept_emails():
    """The emails of the claude.ai accounts kept here."""
    emails = set()
    for path in STORE.glob("*.json"):
        email = ((load(path) or {}).get("oauthAccount") or {}).get("emailAddress")
        if isinstance(email, str) and EMAIL.fullmatch(email):
            emails.add(email)
    return emails


def ask_root(entry, session, looked, words):
    """What the claude-switch-remote service answers to the request WORDS for the session of ENTRY, outside tmux, asked
    once each time the session starts waiting on a dialog of its own, LOOKED in ENTRY says for which it was. later where
    it has to be asked again: it does the same for a session every 20 seconds only, and the dialog of the next limit can
    come sooner, or strace, by which it reads the session, started too slowly on a busy computer, REMOTE_TRIES times in
    all. None when it wasn't asked again, and out of reach when it doesn't answer. Windows has no such service: a
    session with no console, one of Claude Desktop, is out of reach."""
    if WINDOWS:
        return "out of reach"
    since, again, slow = session.get("statusUpdatedAt"), f"{looked}_again", f"{looked}_slow"
    if looked in entry and entry[looked] == since:
        return None
    if now_ms() < (entry.get(again) or 0):
        return "later"
    entry[looked] = since
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            # It waits for what the session draws after each key.
            connection.settimeout(60)
            connection.connect(REMOTE_SOCKET)
            connection.sendall(f"{int(entry.get('pid'))} {int(entry.get('start'))} {words}\n".encode())
            answer = connection.makefile("rb").readline().decode("ascii", "replace").strip()
    except (OSError, TypeError, ValueError):
        return "out of reach"
    if answer == "refused trace":
        tries = 1 + (entry[slow][1] if (entry.get(slow) or [None])[0] == since else 0)
        entry[slow] = [since, tries]
        if tries < REMOTE_TRIES:
            answer = "refused again"
    if answer != "refused again":
        return answer
    del entry[looked]
    entry[again] = now_ms() + REMOTE_AGAIN * 1000
    return "later"


def menu_from_root(entry, session):
    """Has the claude-switch-remote service leave the menu of a limit in the session of ENTRY, outside tmux, see
    ask_root. Returns its answer: left once it did, refused dialog for another dialog, where it takes back the one key
    it pressed."""
    if not root_service() or not own_terminal(session.get("pid")):
        return "out of reach"
    return ask_root(entry, session, "menu_looked", "l")


def answer_from_root(entry, session):
    """Has the claude-switch-remote service answer Claude Code's question about the account in the session of ENTRY,
    outside tmux, see ask_root. The service reads what the session draws, and answers as answer_question does in a pane,
    for a move between two of the accounts kept here. In another dialog it takes back the one key it pressed. Returns
    its answer: answered, refused accounts for a question about another move, which waits on you."""
    return ask_root(entry, session, "looked", f"a {','.join(sorted(kept_emails()))}")


def at_dialog(session):
    """True while SESSION waits on a dialog of Claude Code's own."""
    return session.get("status") == "waiting" and session.get("waitingFor") == OPEN_DIALOG


def leave_menu(entry, session, now):
    """Leaves the menu Claude Code opened at the limit that stopped the session of ENTRY, once the session goes on:
    Enter on Stop and wait, the row it opens on, in its console or its tmux pane, or by the claude-switch-remote service
    outside tmux, which reads what the session draws. The words the hook woke it with wait behind the menu, and
    /after-switch would too. On another row the user is there, and the menu stays. Returns True while the session is
    still to leave it, False where it shows none, or none this may leave."""
    if entry.get("waiter") or not at_dialog(session):
        return False
    if entry.get("left") is not None and entry.get("left_of") == session.get("statusUpdatedAt"):
        # Its record follows a moment after the menu closed. One that opened since is another menu, of the next limit.
        return now - entry["left"] <= REMOTE_BACK * 1000
    last = last_turn(session)
    if not api_error(last) or not of_account(last) or not (entry.get("tell", True) or carries_on(entry, session)):
        return False
    pane = entry.get("pane")
    if pane:
        if not limit_menu(pane, entry.get("pid")):
            return False
        send_keys(pane, entry.get("pid"), "Enter")
    else:
        answer = menu_from_root(entry, session)
        if answer == "later":
            return True
        if answer != "left":
            if answer not in (None, "refused dialog"):
                entry["menu"] = answer
            return False
    entry["left"], entry["left_of"] = now_ms(), session.get("statusUpdatedAt")
    return True


def answer_question(entry, session, now):
    """Answers Claude Code's question about the account in the console or the tmux pane of ENTRY as the user would, when
    it names only accounts kept here: Continue, and don't ask again, then Continue. One key a step, chosen on what the
    pane shows: Ctrl+N towards that row, as its list wraps around, Enter on it, Ctrl+P from Go Back to Continue, Enter
    on that. Never Escape, which exits Claude Code. Outside tmux the root service answers it the same way. The question
    took Remote Control from a session that had it, which comes back once it's answered, and a question it doesn't
    answer waits on you. Returns True while the question shows in the pane, once the service found it, or while it's
    still to look."""
    pane = entry.get("pane")
    if not at_dialog(session):
        return False
    if pane:
        shown = question_of(pane, entry.get("pid"))
        if shown is None:
            return False
    else:
        answer = answer_from_root(entry, session)
        if answer == "later":
            return True
        if answer not in ("answered", "refused accounts"):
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
        send_keys(pane, entry.get("pid"), key)
    return True


def pane_of(session):
    """The tmux pane a session runs in, %N, from the session:@window.%pane Claude Code records, None outside tmux. On
    Windows a session of a terminal has its console for a pane, one of Claude Desktop or of a program none."""
    if WINDOWS:
        return "console" if session.get("entrypoint") == "cli" else None
    return str(session.get("tmux") or "").rpartition(".")[2] or None


def name_of(session):
    return str(session.get("name") or session.get("cwd") or session.get("pid"))


def given_name(session):
    """The name SESSION was given, with --name or /rename, None for one Claude Code made."""
    name = str(session.get("name") or "").strip()
    return name if session.get("nameSource") == "user" and name.isprintable() else None


def in_its_pane(session):
    """True when the tmux pane of SESSION is there and runs its Claude Code. On Windows when its console can be read
    from here, which an elevated terminal's can't."""
    pane = pane_of(session)
    if WINDOWS:
        return pane is not None and console(session.get("pid"), "line") is not None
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


def send_keys(pane, pid, text):
    """TEXT typed in PANE, Enter for "Enter", Esc for "Escape", or Ctrl and a letter for "C-x", "C-q", "C-r", "C-n" and
    "C-p": through tmux, as keys in the console of PID on Windows."""
    key = text in ("Enter", "Escape", "C-x", "C-q", "C-r", "C-n", "C-p")
    if WINDOWS:
        named = {"Enter": ["enter"], "Escape": ["escape"]}
        request = named.get(text) or (["ctrl", text[2]] if key else ["text", text])
        return console(pid, *request) is not None
    return tmux("send-keys", "-t", pane, *([text] if key else ["-l", text])) is not None


def take_back(pane, pid, count):
    """Backspace COUNT times in PANE, the console of PID on Windows: the letters typed before the cursor go."""
    if WINDOWS:
        return console(pid, "text", "\b" * count) is not None
    return tmux("send-keys", "-t", pane, *["BSpace"] * count) is not None


def type_remote_control(pane, pid):
    # Alone: Claude Code 2.1.347 and later send what follows it to Claude, as a message.
    if not send_keys(pane, pid, "/remote-control"):
        return False
    # Text and Enter that arrive together read as a paste, which Claude Code doesn't send.
    time.sleep(0.5)
    return send_keys(pane, pid, "Enter")


def press_chord(pane, pid, key="C-q"):
    """Presses Ctrl+X, then KEY, in PANE, the console of PID on Windows."""
    if not send_keys(pane, pid, "C-x"):
        return False
    # Two keys that arrive together read as a paste. Claude Code waits 3 seconds for the second key of a chord.
    time.sleep(0.3)
    return send_keys(pane, pid, key)


def spelled(key):
    return " ".join(str(key).lower().replace("control+", "ctrl+").split())


def key_bindings(write=False):
    """How ~/.claude/keybindings.json stands with each key of BINDINGS: bound when it runs its command, free when it
    doesn't yet and can, None when it can't, as a binding of the user's takes the key, a longer one that starts with
    it, Ctrl+X or its second key. None for both when the file isn't one Claude Code reads. With WRITE the free ones
    are written, and then bound. The file is read and written as UTF-8 with LF line ends on Windows too, and there one
    marked read-only can't be replaced, so it stays as it is."""
    try:
        data = json.loads(KEYBINDINGS.read_text(encoding="utf-8"))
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
    if not write_bindings(data):
        return {chord: None if chord in free else state for chord, state in states.items()}
    return {chord: "bound" if chord in free else state for chord, state in states.items()}


def write_bindings(data):
    """Writes ~/.claude/keybindings.json aside and renames it, with the mode it had. False when it can't."""
    temporary = KEYBINDINGS.with_name(f"{KEYBINDINGS.name}.{os.getpid()}.tmp")
    try:
        mode = stat.S_IMODE(KEYBINDINGS.stat().st_mode) if KEYBINDINGS.exists() else 0o644
        with open(os.open(temporary, os.O_WRONLY | os.O_TRUNC | os.O_CREAT, 0o600), "w", encoding="utf-8",
                  newline="\n") as handle:
            handle.write(json.dumps(data, indent=2) + "\n")
        # On Windows a mode is only the read-only flag, and the file gets the ACL of its folder instead.
        if not WINDOWS:
            os.chmod(temporary, mode)
        replace(temporary, KEYBINDINGS)
    except OSError:
        temporary.unlink(missing_ok=True)
        return False
    return True


def unbind():
    """Takes the keys of BINDINGS that run their command out of ~/.claude/keybindings.json, a block they leave empty
    with them, and the file once it holds no other binding. True when it changed. One Claude Code can't read stays."""
    try:
        data = json.loads(KEYBINDINGS.read_text(encoding="utf-8"))
        blocks = data["bindings"]
        ours = [(block["bindings"], key) for block in blocks for key, action in block["bindings"].items()
                if BINDINGS.get(spelled(key)) == action]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False
    if not ours:
        return False
    for bindings, key in ours:
        del bindings[key]
    data["bindings"] = [block for block in blocks if block["bindings"]]
    if data["bindings"] or set(data) - {"$schema", "$docs", "bindings"}:
        return write_bindings(data)
    KEYBINDINGS.unlink(missing_ok=True)
    return True


def write_message():
    """Writes /after-switch when it isn't there, or holds the text of an earlier version, readable as Claude Code writes
    its files. One the user changed stays as it is. On Windows it's written as UTF-8 with LF line ends, and it gets the
    ACL of its folder."""
    temporary = MESSAGE.with_name(f"{MESSAGE.name}.{os.getpid()}.tmp")
    try:
        if MESSAGE.exists() and hashlib.sha256(MESSAGE.read_bytes()).hexdigest() not in EARLIER_MESSAGES:
            return
        MESSAGE.parent.mkdir(parents=True, exist_ok=True)
        with open(os.open(temporary, os.O_WRONLY | os.O_TRUNC | os.O_CREAT, 0o600), "w", encoding="utf-8",
                  newline="\n") as handle:
            handle.write(MESSAGE_TEXT)
        if not WINDOWS:
            os.chmod(temporary, 0o644)
        replace(temporary, MESSAGE)
    except OSError:
        temporary.unlink(missing_ok=True)


def unwrite_message():
    """Takes /after-switch out, unless the user changed it. True when it did."""
    try:
        text = MESSAGE.read_bytes()
        if text != MESSAGE_TEXT.encode() and hashlib.sha256(text).hexdigest() not in EARLIER_MESSAGES:
            return False
        MESSAGE.unlink()
    except OSError:
        return False
    with contextlib.suppress(OSError):
        MESSAGE.parent.rmdir()
    return True


def own_terminal(pid):
    """True when the process PID has a pseudo-terminal for its controlling terminal."""
    try:
        fields = pathlib.Path(f"/proc/{int(pid)}/stat").read_text().rpartition(")")[2].split()
        return 136 <= os.major(int(fields[4])) <= 143
    except (OSError, TypeError, ValueError, IndexError):
        return False


def root_service():
    """True when the claude-switch-remote service listens. Never on Windows, which has no such service."""
    if WINDOWS:
        return False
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
    if WINDOWS:
        return False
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


def press(entry, tries, typing):
    """Runs /remote-control in the session of ENTRY: presses the key at its prompt, in its console on Windows and its
    tmux pane elsewhere, or has the root service press it outside tmux. With TYPING, /remote-control is typed at an
    empty prompt instead, when the key isn't bound or when it didn't take. True when it did."""
    pane, pid = entry.get("pane"), entry.get("pid")
    if not pane:
        return press_from_root(pid, entry.get("start"))
    bound = key_bindings()[CHORD] == "bound"
    where = prompt_of(pane, pid)
    if typing and where == "empty" and (tries or not bound):
        return type_remote_control(pane, pid)
    return bound and where is not None and press_chord(pane, pid)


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


def rename(session):
    """Gives the session of Remote Control the name SESSION was given, once Remote Control is back there: after a switch
    to another account Claude Code takes the conversation for one of another sign-in, and gives Remote Control a name
    of its own. It goes through the endpoint Claude Code renames a session with, with the login of the account the
    machine is on, which only goes to the Anthropic API. Nothing changes when it can't: Remote Control keeps the name
    Claude Code gave it."""
    name = given_name(session)
    bridge = session.get("bridgeSessionId")
    if not name or not isinstance(bridge, str) or not BRIDGE_ID.fullmatch(bridge):
        return
    login = (load(CREDENTIALS) or {}).get("claudeAiOauth") or {}
    token, organization = login.get("accessToken"), login.get("organizationUuid")
    # Claude Code keeps the organization with the account, in ~/.claude.json: no login of it holds one on Windows.
    organization = organization or ((load(CLAUDE_JSON) or {}).get("oauthAccount") or {}).get("organizationUuid")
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


def wake_pipe(pid, start):
    """Windows: the named pipe the waiter of the Claude Code process PID, started at START, makes and waits on. Windows
    lets this user, the administrators and the system alone write there."""
    return rf"\\.\pipe\claude-switch-wake-{pid}-{start}"


def pipe_waits(name):
    """Windows: True while a program waits on the named pipe NAME, which this asks without connecting to it."""
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32")
    kernel.WaitNamedPipeW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD)
    return bool(kernel.WaitNamedPipeW(name, 200))


def waiter_of(pid, start):
    """What the waiter of the Claude Code process PID, started at START, waits on for /after-switch, its named pipe on
    Windows and its FIFO elsewhere, None without one. The waiter is wake.py, which Claude Code runs at the start of each
    session and the end of each turn."""
    if not isinstance(pid, int) or not isinstance(start, str) or not start.isdigit():
        return None
    if WINDOWS:
        return wake_pipe(pid, start) if pipe_waits(wake_pipe(pid, start)) else None
    path = WAKE / f"{pid}-{start}.fifo"
    try:
        return path if stat.S_ISFIFO(path.lstat().st_mode) else None
    except OSError:
        return None


def waiter_session(pid, start):
    """What the waiter of the Claude Code process PID, started at START, knows of its session while that process runs:
    the session id it's on and its folder, with procStart as a record of Claude Code has it. None without a waiter."""
    record = load(WAKE / f"{pid}-{start}.json") if waiter_of(pid, start) else None
    if not isinstance(record, dict) or started_at(pid) != start:
        return None
    return {**record, "pid": pid, "procStart": start}


def waiters():
    """The sessions whose waiter waits, as waiter_session gives them: those of Yep Anywhere too, which Claude Code keeps
    no record of in ~/.claude/sessions."""
    found = []
    for path in sorted(WAKE.glob("*.json" if WINDOWS else "*.fifo")):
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
    """Hands /after-switch to the waiter of the session of ENTRY: its words on what the waiter waits on, in one write,
    which wakes the session at once, at its prompt or after its turn. True once they're written, on Windows once the
    waiter says it has them. A FIFO nobody waits on any more goes, with its record."""
    path = waiter_of(entry.get("pid"), entry.get("start"))
    words = after_switch_words() if path else None
    if words is None:
        return False
    data = b"tell\n" + words.encode() + b"\0"
    if WINDOWS:
        from multiprocessing import connection
        try:
            with connection.Client(path, family="AF_PIPE") as pipe:
                pipe.send_bytes(data)
                return pipe.poll(5) and pipe.recv_bytes(100) == b"taken"
        except (OSError, EOFError):
            return False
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
    """Runs /after-switch in the session of ENTRY: presses its key at the prompt, text typed or not, in its console on
    Windows and its tmux pane elsewhere, or has the root service press it outside tmux. True when it pressed."""
    pane, pid = entry.get("pane"), entry.get("pid")
    if not pane:
        return press_from_root(pid, entry.get("start"), TELL)
    return prompt_of(pane, pid) is not None and press_chord(pane, pid, "C-r")


def serves_name(account, name):
    """True when ACCOUNT takes the model NAME as it is: an alias of Claude Code anywhere, which resolves there; a model
    of Anthropic's, claude-..., on an account of Anthropic's, None, and on a gateway key that names no model; on any
    other gateway key one of its names. A key that serves a model of Anthropic's under a name of its own takes that name
    instead, see served_name (Lucas, 2026-12-17: "if with subscription is claude-sonnet-5.5 it will change to
    vertex.../claude-sonnet-5.5"), and a gateway's route is its own."""
    if not isinstance(name, str) or not name.strip():
        return False
    if is_alias(name):
        return True
    names = None if account is None or first_party(account) else gateway_names(account)
    text = without_longer(name).lower()
    if names is None:
        return text.startswith("claude-")
    return text in (without_longer(known).lower() for known in names)


def model_target(running, account=None):
    """The model a running session that runs RUNNING moves to by /model once a switch left the machine on ACCOUNT, None
    for one of Anthropic's, None where the session stays. The model new sessions start on is theirs alone: no switch,
    by hand or by rotation, moves a running session to it (Lucas, 2026-12-17). A session keeps its model at its
    version (dev-ai's model sets, R9', Q2): as it is where ACCOUNT takes it so, else under the name ACCOUNT gives it,
    see served_name, an alias where ACCOUNT resolves that one to it, and left as it is where ACCOUNT doesn't serve it,
    a model that is no Claude on a claude.ai account, or another version: it stops at its next request. The name goes
    without [1m]: Opus 5.5 and Sonnet 5.5 have the longer context of their own. A session that sent nothing runs on
    Claude Code's default, RUNNING None."""
    running = running.strip() if isinstance(running, str) and running.strip() else None
    if running is None or serves_name(account, running):
        return None
    name = served_name(account if isinstance(account, dict) else {}, running, learned_models())
    return without_longer(name) if name and without_longer(name) != without_longer(running) else None


def stops(running, account=None):
    """True when a running session that runs RUNNING stops at its next request once a switch left the machine on
    ACCOUNT, None for one of Anthropic's: ACCOUNT doesn't serve that model at that version, so nothing is typed there
    (Lucas, 2026-12-17: "simply pause the session and let it paused in breaking state"). False for a session that sent
    nothing, RUNNING None."""
    running = running.strip() if isinstance(running, str) and running.strip() else None
    return running is not None and not serves_name(account, running) \
        and served_name(account if isinstance(account, dict) else {}, running, learned_models()) is None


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


def arguments_of(pid):
    """The command line of the process PID, its program first, [] when it can't be read: /proc has it on Linux, and
    Windows gives it for the processes of this user."""
    try:
        if not WINDOWS:
            return pathlib.Path(f"/proc/{int(pid)}/cmdline").read_bytes().decode(errors="replace").split("\0")
        import ctypes
        from ctypes import wintypes
        kernel, shell = ctypes.WinDLL("kernel32"), ctypes.WinDLL("shell32")
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        kernel.LocalFree.argtypes = (wintypes.LPVOID,)
        shell.CommandLineToArgvW.restype = ctypes.POINTER(wintypes.LPWSTR)
        shell.CommandLineToArgvW.argtypes = (wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int))
        query = ctypes.WinDLL("ntdll").NtQueryInformationProcess
        query.argtypes = (wintypes.HANDLE, wintypes.ULONG, wintypes.LPVOID, wintypes.ULONG, wintypes.LPVOID)
        # PROCESS_QUERY_LIMITED_INFORMATION, and ProcessCommandLineInformation: a UNICODE_STRING, its text after it.
        handle = kernel.OpenProcess(0x1000, False, int(pid))
        if not handle:
            return []
        try:
            buffer = ctypes.create_string_buffer(70000)
            if query(handle, 60, buffer, len(buffer), None) != 0:
                return []
        finally:
            kernel.CloseHandle(handle)
        length = ctypes.cast(buffer, ctypes.POINTER(wintypes.USHORT))[0]
        start = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_void_p))[1]
        line = ctypes.wstring_at(start, length // 2) if start and length else ""
        count = ctypes.c_int()
        found = shell.CommandLineToArgvW(line, ctypes.byref(count)) if line else None
        if not found:
            return []
        arguments = [found[index] for index in range(count.value)]
        kernel.LocalFree(found)
        return arguments
    except (OSError, TypeError, ValueError, AttributeError):
        return []


def started_with(pid):
    """The model the process PID was started with, by --model, None without one."""
    arguments = arguments_of(pid)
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


def text_of(entry):
    """The text of ENTRY, a prompt, a reply or an error, its parts one after the other."""
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, str):
        return content
    return " ".join(part["text"] for part in content or ()
                    if isinstance(part, dict) and isinstance(part.get("text"), str))


def notice(entry, resting):
    """True for a prompt Claude Code wrote into the conversation itself and that waits there unanswered once an error
    stopped the turn before: a reminder, or the news of a task in the background, a subagent that stopped with the
    session for one. What a hook said starts a turn, so it is one only while the session is RESTING at its prompt: in a
    terminal Claude Code asks what the account has left first, and holds the turn where it's at its limit too."""
    origin = entry.get("origin")
    return entry.get("isMeta") is True or (isinstance(origin, dict) and origin.get("kind") == "task-notification"
                                           and (resting or "<task-id>" in text_of(entry)))


def turns_of(session):
    """The entries of the conversation of SESSION that tell how its last turn ended, the last first: what was asked and
    answered, and what Claude Code said beside it."""
    path = transcript_of(session)
    resting = session.get("status") in AT_PROMPT or at_dialog(session)
    for entry in last_entries(path) if path else ():
        if entry.get("type") in ("user", "assistant"):
            if not entry.get("isSidechain") and not local_command(entry) and not notice(entry, resting):
                yield entry
        elif entry.get("type") in ("system", "api-request"):
            yield entry


def unanswered(session):
    """When the words of a hook came into the conversation of SESSION, which rests at its prompt and sent no request
    since, in milliseconds. None where none wait there. At a usage limit Claude Code holds the turn a hook starts: it
    asks what the account has left first, and starts it where there is room. After the next limit of the session it
    doesn't ask again for some 10 minutes, and starts none, on whatever account the machine is by then (2.1.358)."""
    path = transcript_of(session) if session.get("status") in AT_PROMPT else None
    for entry in last_entries(path) if path else ():
        if entry.get("type") not in ("user", "assistant", "api-request") or entry.get("isSidechain") \
                or entry.get("isMeta") is True or local_command(entry):
            continue
        origin = entry.get("origin")
        if entry["type"] != "user" or not isinstance(origin, dict) or origin.get("kind") != "task-notification":
            return None
        # The news of a task in the background starts no turn at a limit either, and says nothing of a hook's.
        if "<task-id>" not in text_of(entry):
            return epoch_ms(entry.get("timestamp"))
    return None


def last_turn(session):
    """How the conversation of SESSION stands, by its last entry: a prompt not answered yet, a reply, or the error of
    the API its last turn ended on. None without one."""
    return next((entry for entry in turns_of(session) if entry["type"] in ("user", "assistant")), None)


def said_since(session, words):
    """True when Claude Code wrote WORDS, a pattern, in the conversation of SESSION since its last turn."""
    for entry in turns_of(session):
        if entry["type"] == "system" and words.match(str(entry.get("content") or "")):
            return True
        if entry["type"] in ("user", "assistant"):
            return False
    return False


def wait_cancelled(session):
    """True when the user cancelled the wait for a reset in SESSION since its last turn: nothing goes on there until
    they say so, as Claude Code has it."""
    return said_since(session, CANCELLED)


def asked_at(session):
    """When the request went out that ended the last turn of SESSION on an error, in milliseconds: the entry Claude Code
    writes as it asks, or, in an older one, the last thing said before. None where nothing tells."""
    failed = False
    for entry in turns_of(session):
        if failed and entry["type"] != "system":
            return epoch_ms(entry.get("timestamp"))
        failed = failed or api_error(entry)
    return None


def api_error(entry):
    """True when ENTRY is an error of the API, which ended a turn."""
    return entry is not None and entry.get("type") == "assistant" and entry.get("isApiErrorMessage") is True


def of_account(entry):
    """True when ENTRY, an error of the API, comes from the account the request went out on: a limit, a spent budget or
    a refused sign-in, which another account doesn't have, and this one no more after its reset."""
    return entry.get("error") in ACCOUNT_ERRORS or SPENT.search(text_of(entry)) is not None


def reset_of(entry):
    """When the limit behind ENTRY, an error of the API, resets, in milliseconds, and which limit it is, as Claude Code
    noted them: five_hour, seven_day, or another name for a limit of some models alone. None twice for one that names
    none."""
    limits = entry.get("quotaLimits") or (entry.get("apiErrorParams") or {}).get("rate_limit_info")
    limits = limits if isinstance(limits, dict) else {}
    resets = number(limits.get("resetsAt"))
    return None if resets is None else int(resets * 1000), limits.get("rateLimitType")


def stopped_since(session, since):
    """True when the last turn of SESSION ended on an error of the API at the time SINCE, in milliseconds, or later: the
    model of the gateway it went on asking for, refused by the login, or a limit."""
    last = last_turn(session)
    when = epoch_ms(last.get("timestamp")) if api_error(last) else None
    return when is not None and when >= since - 2000


def carries_on(entry, session):
    """True when the session of ENTRY, which isn't told whatever it did, has work to carry on: an error of the API
    stopped its last turn since the switch, or an error of the account it was on did, however long ago, now that it
    goes out on another one or that one has room again, unless the user cancelled its wait since. An error of the
    account the machine went to is for the hook, which moves on from that one. In a terminal also when its last turn
    may have wrapped up at the 5-hour limit of the account left, which ends it with a reply, see command_remote_save."""
    last = last_turn(session)
    when = epoch_ms(last.get("timestamp")) if last is not None else None
    if when is None:
        return False
    if api_error(last):
        changed = entry.get("model_since") or entry.get("since") or 0
        if entry.get("moved") is True and of_account(last):
            return (asked_at(session) or when) < (entry.get("asks_from") or changed) and not wait_cancelled(session)
        return when >= changed - 2000
    return last.get("type") == "assistant" and not entry.get("waiter") and when >= (entry.get("wrapped") or math.inf)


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
        if not take(lock, wait=False):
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
            with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8",
                      newline="\n") as handle:
                handle.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
            # Windows has no mode, owner and group to keep: the file takes the ACL of its folder.
            if not WINDOWS:
                os.chmod(temporary, stat.S_IMODE(info.st_mode))
                with contextlib.suppress(OSError):
                    os.chown(temporary, info.st_uid, info.st_gid)
            replace(temporary, path)
        except OSError:
            temporary.unlink(missing_ok=True)
    return True


def type_model(pane, pid, alias):
    """Types /model ALIAS in PANE, the console of PID on Windows, where its cursor waits at the start of the prompt,
    nothing typed there, a hint of Claude Code's aside, then Enter: True once sent. Where it finds the prompt was not
    empty, it takes back what it typed and sends nothing."""
    found = cursor_line(pane, pid)
    line = found[1] if found is not None else None
    prompt = next((mark for mark in PROMPTS if line is not None and (line == mark or line.startswith(f"{mark} "))),
                  None)
    if prompt is None or found[0] != len(prompt) + 1:
        return False
    text = f"/model {alias}"
    if not send_keys(pane, pid, text):
        return False
    # Text and Enter that arrive together read as a paste, which Claude Code doesn't send.
    time.sleep(0.5)
    found = cursor_line(pane, pid)
    if found is None or found[1] != f"{prompt} {text}" or found[0] != len(prompt) + 1 + len(text):
        take_back(pane, pid, len(text))
        return False
    return send_keys(pane, pid, "Enter")


def model_question(pane, pid):
    """True when PANE, the console of PID on Windows, shows the dialog /model opens while the conversation is cached for
    the model it leaves, its Yes chosen, while it runs the Claude Code of PID, out of copy mode."""
    lines = screen_of(pane, pid) or []
    if MODEL_QUESTION not in lines:
        return False
    below = lines[len(lines) - 1 - lines[::-1].index(MODEL_QUESTION):]
    chosen = next((text for text in map(row_chosen, below) if text is not None), "")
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
    except (OSError, TypeError, ValueError, AttributeError):
        return False
    return answer.strip() == b"switched"


def remote_lock(name):
    STORE.mkdir(mode=0o700, parents=True, exist_ok=True)
    return open(os.open(STORE / name, os.O_WRONLY | os.O_CREAT, 0o600), "w")


def take(lock, wait=True):
    """flock on LOCK, a byte range lock on Windows, as claude-switch takes the store's. False when another run holds it
    and WAIT is off."""
    while True:
        try:
            if WINDOWS:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(lock, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
            return True
        except OSError:
            if not wait:
                return False
            time.sleep(0.05)


def awaits_remote_control(entry):
    """True while Remote Control is still to come back in the session of ENTRY."""
    return entry.get("remote", True) and entry.get("back") is None and entry.get("ended") is None


def remembered(path):
    """The sessions remembered in the file at PATH, REMOTE or REMOTE_ASIDE."""
    return [entry for entry in (load(path) or {}).get("sessions", []) if isinstance(entry, dict)]


def had_remote_control(session, entries):
    """True when SESSION has Remote Control on, or is one of ENTRIES, remembered as having it."""
    return isinstance(session.get("bridgeSessionId"), str) or any(
        (entry.get("pid"), entry.get("start")) == (session.get("pid"), session.get("procStart")) for entry in entries)


def command_remote_aside(arguments):
    """Sets aside the sessions with Remote Control on before a switch to a long-lived token, for the next switch to a
    claude.ai account to bring it back in them, see command_remote_save: it can't run on a token, and Claude Code drops
    it there some hours later, so nothing tells by then that they had it. A session that still waits for it from a
    switch before counts too, and waits no more, as nothing brings it back on a token. Those set aside before stay,
    from one token to another, while they run."""
    with remote_lock(".remote.lock") as lock:
        take(lock)
        switched = remembered(REMOTE)
        waiting = [entry for entry in switched if awaits_remote_control(entry)]
        aside = remembered(REMOTE_ASIDE) + waiting
        write_private(REMOTE_ASIDE, {"sessions": [{"pid": session.get("pid"), "start": session.get("procStart")}
                                                  for session in running_sessions()
                                                  if had_remote_control(session, aside)]})
        for entry in waiting:
            entry["remote"] = False
        if waiting:
            write_private(REMOTE, {"sessions": switched})
    return 0


def command_remote_save(arguments):
    """Remembers the running sessions before a switch: each with its tmux pane, or none when it runs elsewhere, and
    whether it has Remote Control on, which the switch takes from it, or had it when the machine went to a long-lived
    token, see command_remote_aside. On Windows a session of a terminal has its console for a pane, and one of Claude
    Desktop or of a program none. A session still waiting from a switch before stays as it was, unless it has Remote
    Control on again. Binds the keys that bring Remote Control back and run /after-switch, and writes /after-switch
    when it isn't there: Claude Code reads both before the sessions are idle again. With --model, once a switch changed
    the account or the model, each running session is remembered to follow, with the model settings.json had before,
    BEFORE, the one the switch gave it, and the account it went to, --account, a file of the store, none for one of
    Anthropic's: to its own model under that account's name for it, see model_target. A session the switch didn't
    otherwise remember, as one to a long-lived token or a key doesn't, where no Remote Control comes back, gets
    /after-switch only with work to carry on, see carries_on: --moved says the account changed, --from from when on
    the sessions ask it, a while after the switch where a key came or went, and --left names the one left, whose
    5-hour limit, once reached, had a turn wrap up shortly before the switch."""
    now = now_ms()
    following = arguments.model is not None
    target = settings_model() if following else False
    left = load(arguments.left) if arguments.left else None
    wrapped = now - WRAPPED_UP if left is not None and spent(latest(arguments.left, left).get("window"), now) else None
    with remote_lock(".remote.lock") as lock:
        take(lock)
        kept = {entry.get("pid"): entry for entry in remembered(REMOTE)}
        recorded = set()
        aside = remembered(REMOTE_ASIDE)
        for session in running_sessions():
            recorded.add(session.get("pid"))
            remote = had_remote_control(session, aside)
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
                                                account=arguments.account or None)
            if arguments.moved:
                kept[session.get("pid")].update(moved=True, wrapped=wrapped, asks_from=arguments.asks_from)
        # The sessions Claude Code keeps no record of, those of Yep Anywhere for instance, known by their waiter alone:
        # no Remote Control or model of theirs to bring back.
        for session in waiters():
            pid, waiting = session.get("pid"), kept.get(session.get("pid"))
            if pid in recorded:
                continue
            if waiting is None or waiting.get("start") != session.get("procStart"):
                kept[pid] = {"pid": pid, "start": session.get("procStart"), "pane": None, "name": name_of(session),
                             "since": now, "remote": False, "off": False, "typed": None, "tries": 0,
                             "tell": not following, "waiter": True}
            if arguments.moved:
                kept[pid].update(moved=True, asks_from=arguments.asks_from)
        write_private(REMOTE, {"sessions": list(kept.values())})
        if not following:
            # Used once, by the switch itself: the model step comes after a switch to a token too.
            REMOTE_ASIDE.unlink(missing_ok=True)
    return bind() if kept else 0


def bind():
    """Binds the two keys where the user left them free, and writes /after-switch for its own. Returns 0."""
    if key_bindings(write=True)[TELL] == "bound":
        write_message()
    return 0


def woken_lately(identifier, now):
    """How often the session IDENTIFIER was woken in the last AGAIN_WINDOW."""
    try:
        moments = (WOKEN / identifier).read_text(encoding="utf-8").split()
    except (OSError, UnicodeDecodeError):
        return 0
    return sum(1 for moment in moments if moment.isdigit() and int(moment) > now - AGAIN_WINDOW)


def goes_again(session, reading, now):
    """True when the last turn of SESSION stopped on an error of its account that is over, as READING tells, taken since
    on the account in use, which has room. A limit of some models alone holds until its own reset: the room of an
    account says nothing of it. A session is left to Claude Code for a while after a reset where it waits for it itself,
    and to the user where they cancelled that wait."""
    identifier, last = session.get("sessionId"), last_turn(session)
    if not api_error(last) or not of_account(last) or not isinstance(identifier, str) \
            or not SESSION_ID.fullmatch(identifier) or wait_cancelled(session):
        return False
    when = epoch_ms(last.get("timestamp"))
    if when is None or (reading.get("at") or 0) <= when:
        return False
    resets, limit = reset_of(last)
    if resets is not None:
        if now < resets and limit not in ("five_hour", "seven_day"):
            return False
        if resets <= now < resets + (OWN_WAIT if said_since(session, WAITING) else RESET_MARGIN):
            return False
    return woken_lately(identifier, now) < AGAIN_MAX


def command_remote_again(arguments):
    """Remembers, for restore to hand them /after-switch, the sessions an error of their account stopped, once
    --account, the file of the account the machine is on, has room again without a switch: its limit reset, or a gateway
    gave a key more budget. Claude Code goes on by itself at a reset only where it waits for one: up to 24 hours away,
    and never with Remote Control on, on a key or in a program of the Agent SDK. Nothing goes on where the user turned
    that off, autoContinueAtUsageLimit in settings.json. Exit 1 when there is none."""
    now = now_ms()
    account = load(arguments.account) if arguments.account else None
    if account is None or (load(os.path.realpath(SETTINGS)) or {}).get("autoContinueAtUsageLimit") is False:
        return 1
    reading = latest(arguments.account, account)
    if signed_out(account, now, reading) or refused_until(arguments.account, now) or full_until(reading, now, True):
        return 1
    found, recorded = [], set()
    for session in running_sessions():
        recorded.add(session.get("pid"))
        # At its prompt, or at the menu of the limit, which restore leaves first.
        if (session.get("status") in AT_PROMPT or at_dialog(session)) and goes_again(session, reading, now):
            found.append((session, {}))
    found += [(session, {"waiter": True}) for session in waiters()
              if session.get("pid") not in recorded and goes_again(session, reading, now)]
    if not found:
        return 1
    WOKEN.mkdir(mode=0o700, parents=True, exist_ok=True)
    for session in remember_to_go_on(found, now):
        with open(WOKEN / session["sessionId"], "a", encoding="utf-8") as handle:
            handle.write(f"{now}\n")
    return bind()


def remember_to_go_on(found, now):
    """Remembers for restore the sessions FOUND, each with what else is known of it, that carry on with no switch: those
    remembered now, without the ones a switch remembered already."""
    added = []
    with remote_lock(".remote.lock") as lock:
        take(lock)
        kept = {entry.get("pid"): entry for entry in remembered(REMOTE)}
        for session, known in found:
            waiting = kept.get(session.get("pid"))
            if waiting is not None and waiting.get("start") == session.get("procStart"):
                continue
            kept[session.get("pid")] = {"pid": session.get("pid"), "start": session.get("procStart"),
                                        "pane": None if known.get("waiter") else pane_of(session),
                                        "name": name_of(session), "since": now, "remote": False, "off": False,
                                        "typed": None, "tries": 0, "tell": False, "moved": True, **known}
            added.append(session)
        write_private(REMOTE, {"sessions": list(kept.values())})
    return added


def command_remote_woken(arguments):
    """Remembers the session --session, which the hook of claude-switch wakes with words of its own, for restore to
    leave the menu of the limit that stopped it, see leave_menu: in a terminal Claude Code opens it as soon as the limit
    comes, and the words wait behind it. At its prompt, for restore to see that the words start a turn, see tell_step. A
    switch that comes with them remembers the session already, but one that came just before can be done with it. Exit 1
    when the session waits on neither."""
    found = [(session, {} if at_dialog(session) else {"woken": True}) for session in running_sessions()
             if arguments.session and session.get("sessionId") == arguments.session
             and (at_dialog(session) or session.get("status") in AT_PROMPT)]
    if not found:
        return 1
    remember_to_go_on(found, now_ms())
    return 0


def command_remote_held(arguments):
    """The sessions a switch would take Remote Control from for good: outside tmux, unless the root service can press
    the key there, and on Windows outside a terminal whose console it can read, or with --all every one, as a switch
    to a long-lived token does, where Remote Control can't run."""
    held = [name_of(session) for session in with_remote_control()
            if arguments.all or (not in_its_pane(session) and not through_root(session, ("bound", "free")))]
    for name in held:
        print(name)
    return 0 if held else 1


def reached(session):
    """True when claude-switch can type in SESSION: in its console on Windows and its tmux pane elsewhere, or through
    the root service outside tmux, where the session has a terminal of its own."""
    return in_its_pane(session) or (root_service() and own_terminal(session.get("pid")))


def command_remote_would(arguments):
    """What a switch that leaves the machine on --account, a file of the store, none for an account of Anthropic's,
    would do to the running sessions, as a JSON array: each one's name, where it runs, terminal, or yep-anywhere for a
    session Claude Code keeps no record of, known by its waiter alone, whether claude-switch reaches it to type /model
    there, the model it runs and the one it would move to, null where it stays, as model_target has them after any
    switch, and whether it stops at its next request, see stops. settings.json holds the model before the switch.
    Nothing changes."""
    account = load(arguments.account) if arguments.account else None
    account = account if isinstance(account, dict) else None
    before = settings_model()
    before = before if isinstance(before, str) else None
    sessions, recorded = [], set()
    for session in running_sessions():
        recorded.add(session.get("pid"))
        running = running_model(session, before)
        sessions.append({"name": name_of(session), "where": "terminal", "reached": bool(reached(session)),
                         "from": running, "to": model_target(running, account), "stops": stops(running, account)})
    for session in waiters():
        if session.get("pid") in recorded:
            continue
        running = running_model(session, before)
        sessions.append({"name": name_of(session), "where": "yep-anywhere", "reached": False, "from": running,
                         "to": model_target(running, account), "stops": stops(running, account)})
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
    if leave_menu(entry, session, now) or answer_question(entry, session, now):
        return None
    if not at_dialog(session):
        for mark in ("left", "menu"):
            entry.pop(mark, None)
    if awaits_remote_control(entry):
        outcome = remote_control_step(entry, session, now)
        if outcome == "back":
            entry["back"] = now
            rename(session)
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
    hand. /model and that model, typed in its console or its tmux pane where nothing is typed at its prompt, or by the
    claude-switch-remote service outside tmux, and Yes in the dialog Claude Code opens first while the conversation is
    cached for the model it leaves. Then settings.json gets back the model the switch gave it, which /model changes
    too. Returns moved, kept or lost once done with, None while it waits."""
    pane, alias, typed = entry.get("pane"), entry.get("alias"), entry.get("model_typed")
    # /model asks the account whether it has the model, and the one left until then.
    if now < (entry.get("asks_from") or 0):
        return None
    if typed is not None:
        if model_set(session, alias, typed):
            return "moved" if put_back_model(alias, entry.get("target", False)) else None
        if pane and at_dialog(session) and (entry.get("model_yes") or 0) < REMOTE_TRIES \
                and model_question(pane, entry.get("pid")):
            # The dialog of /model opens on Yes.
            send_keys(pane, entry.get("pid"), "Enter")
            entry["model_yes"] = (entry.get("model_yes") or 0) + 1
            return None
        if now - typed <= REMOTE_BACK * 1000:
            return None
    elif alias is None or entry.get("model_seen") != session.get("statusUpdatedAt"):
        # What the session runs on, read again whenever its status changed: a turn may have moved it meanwhile.
        account = load(entry["account"]) if isinstance(entry.get("account"), str) else None
        alias = model_target(running_model(session, entry.get("before")),
                             account if isinstance(account, dict) else None)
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
            # Outside tmux only the root service can press the key, in a session on a terminal of its own. On Windows
            # a session with no console, one of Claude Desktop, has nothing to press it in.
            return None if entry.get("pane") or through_root(session) else "lost"
        return "gone" if now - entry.get("since", now) > REMOTE_DROP * 1000 else None
    if connected:
        return "back"
    tries = entry.get("tries") or 0
    pane = entry.get("pane")
    if entry.get("typed") and now - entry["typed"] <= REMOTE_BACK * 1000:
        if pane and session.get("status") == "waiting" and remote_dialog(pane, entry.get("pid")):
            # The key came while Remote Control was still on, and opened its dialog. Escape closes it, as its Continue
            # does, once a try, and the next try waits as long again. On Windows in the console of the session.
            send_keys(pane, entry.get("pid"), "Escape")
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
    if status in TAKES_KEY and press(entry, tries, status in AT_PROMPT):
        entry["typed"] = now_ms()
        entry["tries"] = tries + 1
    return None


def tell_step(entry, session, now):
    """Runs /after-switch in the session of ENTRY once it waits at its prompt, a few seconds after Remote Control came
    back and its model moved, or after the switch where neither was due: handed to its waiter where one waits, else by
    its key. Words of a hook that Claude Code holds, see unanswered, start no turn and no others would, so the key
    starts it there: Claude Code takes it for a prompt of the user. Nothing goes to a session used meanwhile: what it
    does shows as it happens. Returns back for a session that had Remote Control, held for one stopped that no key
    reaches, told or gone for another, once it's done with, None while it waits."""
    if entry.get("waiter"):
        return waiter_tell_step(entry, session, now)
    done = "back" if entry.get("back") is not None else "gone"
    told = entry.get("told")
    # After a switch that brings no Remote Control back, only a session with work to carry on is told.
    if told is None and not entry.get("tell", True) and not carries_on(entry, session):
        return done
    if told is not None and ((session.get("statusUpdatedAt") or 0) >= told
                             or session.get("status") not in AT_PROMPT):
        # It took: the session started a turn since. Words handed to its waiter show there too, a moment later in the
        # conversation, where Claude Code holds them.
        if entry.get("handed") and session.get("status") in AT_PROMPT and now - told <= REMOTE_SETTLE * 1000:
            return None
        if not entry.get("handed") or unanswered(session) is None:
            return "back" if done == "back" else "told"
        entry["told"] = told = None
    if told is None and session.get("status") not in AT_PROMPT:
        return done
    if key_bindings()[TELL] != "bound" or not MESSAGE.exists():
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
    if not entry.get("held"):
        since = unanswered(session)
        if since is None and entry.get("woken"):
            # The words of the hook are on their way, or were answered: none but those go there.
            return None if now - ready <= REMOTE_HOLD * 1000 else done
        if since is not None and now - since <= REMOTE_HOLD * 1000:
            return None
        entry["held"] = since is not None
    waiting = not entry["held"] and waiter_of(entry.get("pid"), entry.get("start")) is not None
    # Outside tmux, with no waiter, only the root service can press the key, in a session on a terminal of its own. On
    # Windows a session with no console, one of Claude Desktop, has nothing to press it in.
    if not waiting and not entry.get("pane") and not (root_service() and own_terminal(session.get("pid"))):
        return "held" if entry["held"] and api_error(last_turn(session)) else done
    # From before the key: the turn it starts can begin before the press is over.
    pressed = now_ms()
    entry["handed"] = waiting and hand_over(entry)
    if entry["handed"] or tell(entry):
        entry["told"] = pressed
        entry["tells"] = tells + 1
    return None


def waiter_tell_step(entry, session, now):
    """Hands /after-switch to the waiter of a session Claude Code keeps no record of, one of Yep Anywhere for instance,
    which nothing tells waiting at its prompt: only once an error of the API stopped its last turn, one with work to
    carry on where the switch didn't otherwise remember the sessions, as tell_step has it. Returns told or gone once
    it's done with, None while it waits."""
    stopped = stopped_since(session, 0) if entry.get("tell", True) else carries_on(entry, session)
    if key_bindings()[TELL] != "bound" or not stopped:
        return "gone"
    if now - entry.get("since", now) < REMOTE_SETTLE * 1000:
        return None
    return "told" if hand_over(entry) else "gone"


def command_remote_restore(arguments):
    """Brings Remote Control back in the remembered sessions and runs /after-switch there, one step each second until
    none waits."""
    with remote_lock(".remote.restore.lock") as running:
        if not take(running, wait=False):
            return 1
        while True:
            with remote_lock(".remote.lock") as lock:
                take(lock)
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
                    if entry.get("menu"):
                        print(f"menu\t{entry.get('name')}", flush=True)
                    if outcome != "gone":
                        print(f"{outcome}\t{entry.get('name')}", flush=True)
                if waiting:
                    write_private(REMOTE, {"sessions": waiting})
                else:
                    REMOTE.unlink(missing_ok=True)
            if not waiting:
                return 0
            time.sleep(1)


def command_remote_console(arguments):
    """Windows: attached to the console of the process PID, prints where its cursor is on its line, a tab and the text
    of that line (line), or the lines the console shows, one a line (screen), or presses and lets go each key of TEXT
    (text TEXT), Enter (enter), Esc (escape) or Ctrl and LETTER (ctrl LETTER) there, as its keyboard would. console()
    starts this with no console of its own. Exit 1 when it can't."""
    import ctypes
    from ctypes import wintypes
    try:
        pid, what = int(arguments.rest[0]), arguments.rest[1]
        given = arguments.rest[2] if len(arguments.rest) > 2 else ""
        keys = {"enter": "\r", "escape": "\x1b", "text": given}.get(what)
        if what == "ctrl":
            # Ctrl and a letter types the control character of the letter: 0x18 for X.
            keys = chr(ord(given.upper()) & 0x1F) if len(given) == 1 and given.isascii() and given.isalpha() else ""
        if what not in ("line", "screen") and not keys:
            return 2
    except (IndexError, ValueError):
        return 2

    class Coord(ctypes.Structure):
        # ctypes.wintypes has it only under a private name.
        _fields_ = (("X", wintypes.SHORT), ("Y", wintypes.SHORT))

    class Buffer(ctypes.Structure):
        _fields_ = (("dwSize", Coord), ("dwCursorPosition", Coord), ("wAttributes", wintypes.WORD),
                    ("srWindow", wintypes.SMALL_RECT), ("dwMaximumWindowSize", Coord))

    class Key(ctypes.Structure):
        _fields_ = (("bKeyDown", wintypes.BOOL), ("wRepeatCount", wintypes.WORD), ("wVirtualKeyCode", wintypes.WORD),
                    ("wVirtualScanCode", wintypes.WORD), ("UnicodeChar", wintypes.WCHAR),
                    ("dwControlKeyState", wintypes.DWORD))

    class Event(ctypes.Union):
        # A key event is as large as the largest event of the union, a mouse event.
        _fields_ = (("KeyEvent", Key),)

    class Record(ctypes.Structure):
        _fields_ = (("EventType", wintypes.WORD), ("Event", Event))

    try:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        user = ctypes.WinDLL("user32")
        kernel.AttachConsole.argtypes = (wintypes.DWORD,)
        kernel.SetConsoleCtrlHandler.argtypes = (wintypes.LPVOID, wintypes.BOOL)
        kernel.CreateFileW.restype = wintypes.HANDLE
        kernel.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        kernel.GetConsoleScreenBufferInfo.argtypes = (wintypes.HANDLE, ctypes.POINTER(Buffer))
        kernel.ReadConsoleOutputCharacterW.argtypes = (wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, Coord,
                                                       ctypes.POINTER(wintypes.DWORD))
        kernel.WriteConsoleInputW.argtypes = (wintypes.HANDLE, ctypes.POINTER(Record), wintypes.DWORD,
                                              ctypes.POINTER(wintypes.DWORD))
        user.VkKeyScanW.restype = ctypes.c_short
        user.VkKeyScanW.argtypes = (wintypes.WCHAR,)
        user.MapVirtualKeyW.argtypes = (wintypes.UINT, wintypes.UINT)
        if not kernel.AttachConsole(pid):
            return 1
        # Ctrl+C typed there meanwhile isn't for this run.
        kernel.SetConsoleCtrlHandler(None, True)
        # GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, OPEN_EXISTING.
        handle = kernel.CreateFileW("CONOUT$" if what in ("line", "screen") else "CONIN$", 0xC0000000, 3, None, 3, 0,
                                    None)
        if not handle or handle == wintypes.HANDLE(-1).value:
            return 1
        try:
            if what in ("line", "screen"):
                buffer = Buffer()
                if not kernel.GetConsoleScreenBufferInfo(handle, ctypes.byref(buffer)) or buffer.dwSize.X <= 0:
                    return 1
                cells = ctypes.create_unicode_buffer(buffer.dwSize.X)
                count = wintypes.DWORD()

                def row(y):
                    """The text of the line Y of the buffer, None when it can't be read."""
                    if not kernel.ReadConsoleOutputCharacterW(handle, cells, buffer.dwSize.X, Coord(0, y),
                                                              ctypes.byref(count)):
                        return None
                    return cells[:count.value]

                if what == "line":
                    line = row(buffer.dwCursorPosition.Y)
                    if line is None:
                        return 1
                    print(f"{buffer.dwCursorPosition.X}\t{line}", end="", flush=True)
                    return 0
                # The lines of the window of the console, where its program draws: a dialog shows there.
                lines = [row(y) for y in range(buffer.srWindow.Top, buffer.srWindow.Bottom + 1)]
                if any(line is None for line in lines):
                    return 1
                print("\n".join(line.rstrip() for line in lines), end="", flush=True)
                return 0
            if what == "ctrl":
                # Ctrl down, the letter down and up with Ctrl held, then Ctrl up, as a keyboard sends them.
                # LEFT_CTRL_PRESSED is 0x0008, VK_CONTROL 0x11, and the virtual key of a letter its capital.
                letter = ord(given.upper())
                presses = [(True, 0x11, "\0", 0x0008), (True, letter, keys, 0x0008), (False, letter, keys, 0x0008),
                           (False, 0x11, "\0", 0)]
            elif what == "escape":
                # VK_ESCAPE, which a keyboard sends with the character Esc.
                presses = [(True, 0x1B, keys, 0), (False, 0x1B, keys, 0)]
            else:
                presses = []
                for char in keys:
                    # The character carries the key, so no Shift or AltGr goes with it.
                    found = user.VkKeyScanW(char)
                    virtual = found & 0xFF if found != -1 else 0
                    presses += [(True, virtual, char, 0), (False, virtual, char, 0)]
            records = (Record * len(presses))()
            for at, (down, virtual, char, state) in enumerate(presses):
                scan = user.MapVirtualKeyW(virtual, 0) if virtual else 0
                # KEY_EVENT.
                records[at].EventType = 1
                records[at].Event.KeyEvent = Key(down, 1, virtual, scan, char, state)
            written = wintypes.DWORD()
            if not kernel.WriteConsoleInputW(handle, records, len(records), ctypes.byref(written)):
                return 1
            return 0 if written.value == len(records) else 1
        finally:
            kernel.CloseHandle(handle)
    except Exception:
        return 1


def command_remote_bind(_arguments):
    """A session that started without a folder of skills in ~/.claude doesn't know the skill a switch writes there
    first: its key says Unknown command (2.1.358). So auto on writes it, before the sessions it is for."""
    return bind()


def command_remote_unbind(_arguments):
    for file, changed in ((KEYBINDINGS, unbind()), (MESSAGE, unwrite_message())):
        if changed:
            print(file)
    return 0


def main(argv):
    parser = argparse.ArgumentParser(prog="usage.py", description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("sessions")
    commands.add_parser("busy")
    read = commands.add_parser("read")
    read.add_argument("--max-age", type=float, default=300)
    read.add_argument("--timeout", type=float, default=10)
    # claude-switch.py passes the 5-hour flag to every reading command, which read takes and reads the same with.
    read.add_argument("--five-hour", action="store_true")
    read.add_argument("files", nargs="*")
    for name in ("left", "first", "accounts"):
        command = commands.add_parser(name)
        command.add_argument("--five-hour", action="store_true")
        if name == "accounts":
            command.add_argument("--own")
        command.add_argument("files", nargs="*")
    for name in ("best", "order"):
        command = commands.add_parser(name)
        if name == "best":
            command.add_argument("--hold")
            command.add_argument("--five-hour", action="store_true")
        command.add_argument("--active")
        command.add_argument("--order", default=",".join(KINDS))
        command.add_argument("--saved")
        command.add_argument("files", nargs="*")
    refuse = commands.add_parser("refuse")
    refuse.add_argument("--timeout", type=float, default=10)
    refuse.add_argument("--transcript")
    refuse.add_argument("file")
    refuse.add_argument("reason")
    refuse.add_argument("message", nargs="?", default="")
    why = commands.add_parser("why")
    why.add_argument("--five-hour", action="store_true")
    why.add_argument("file")
    learn = commands.add_parser("learn")
    learn.add_argument("--since", type=float, default=0)
    remote = commands.add_parser("remote")
    remote.add_argument("step", choices=("save", "aside", "again", "woken", "restore", "held", "would", "bind",
                                         "unbind", "console"))
    remote.add_argument("--all", action="store_true")
    remote.add_argument("--moved", action="store_true")
    remote.add_argument("--from", dest="asks_from", type=int)
    remote.add_argument("--model")
    remote.add_argument("--account")
    remote.add_argument("--left")
    remote.add_argument("--session")
    remote.add_argument("rest", nargs="*")
    arguments = parser.parse_args(argv)
    if arguments.command == "remote":
        if arguments.step != "console" and arguments.rest:
            parser.error(f"remote {arguments.step} takes no argument")
        return {"save": command_remote_save, "aside": command_remote_aside, "again": command_remote_again,
                "woken": command_remote_woken, "restore": command_remote_restore, "held": command_remote_held,
                "would": command_remote_would, "bind": command_remote_bind, "unbind": command_remote_unbind,
                "console": command_remote_console}[arguments.step](arguments)
    return {"sessions": command_sessions, "busy": command_busy, "read": command_read, "left": command_left,
            "best": command_best, "order": command_order, "refuse": command_refuse, "why": command_why,
            "first": command_first, "accounts": command_accounts, "learn": command_learn}[arguments.command](arguments)


if __name__ == "__main__":
    if WINDOWS:
        # The paths and names go to claude-switch in UTF-8, not in the code page of Windows.
        for stream in (sys.stdout, sys.stderr):
            if stream is not None:
                stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1:]))
