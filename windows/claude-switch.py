#!/usr/bin/env -S python3 -I
"""Switches the Claude Code account of the whole machine, from any folder. The Windows port of bin/claude-switch.

Only the account changes: the login in ~/.claude/.credentials.json and the account in ~/.claude.json, which are
%USERPROFILE%\\.claude\\.credentials.json and %USERPROFILE%\\.claude.json on Windows. There is one ~/.claude, so the
configuration, rules, MCP servers and their logins, sessions and memory stay as they are. Never use
CLAUDE_CONFIG_DIR for this: it splits all of that.

Each account is one file in ~/.claude-accounts. It holds the login, so only you can read it.

This file follows bin/claude-switch function by function and keeps its messages, so the suites in tests/ check it
on Linux too. What only Windows does is marked TODO(windows) until it ran there, see windows/README.md.

The accounts that are not active stay signed in through `claude-switch refresh`, which the claude-switch-refresh
task runs at logon and every 4 hours. claude refreshes each of them in a folder of its own where no session runs,
and the rotated login comes back to its file. That renews the login, not the sign-in: only a new sign-in moves the
date a sign-in ends, so that is announced.

claude.ai in Chrome follows a switch when the companion in ~/.local/share/claude-switch is installed: its extension
swaps the claude.ai session cookies, see chrome-host.py there. Claude Desktop follows too, through desktop.py
there, once it is closed.

With claude-switch auto on, the machine goes to the best account with room by itself: the claude-switch-watch task
checks every 5 minutes while a session is open, and a StopFailure hook in ~/.claude/settings.json moves the machine as
soon as a session meets a limit, then wakes that session. usage.py in ~/.local/share/claude-switch reads what each
account has left and ranks them. Before it reads, the login the machine is on is renewed once its access token runs
out, which only the port does yet: where only Claude Desktop runs, which keeps a sign-in of its own, no session renews
it, see windows/README.md.
"""
import codecs
import contextlib
import datetime
import hashlib
import importlib.util
import json
import os
import pathlib
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import types
import unicodedata

WINDOWS = os.name == "nt"
if WINDOWS:
    import msvcrt
else:
    import fcntl
    import select
    import termios

HOME = pathlib.Path.home()
CREDENTIALS = HOME / ".claude" / ".credentials.json"
CONFIG = HOME / ".claude.json"
SETTINGS = HOME / ".claude" / "settings.json"
STORE = HOME / ".claude-accounts"
SHARE = HOME / ".local" / "share" / "claude-switch"
CHROME_HOST = SHARE / "chrome-host.py"
DESKTOP_HELPER = SHARE / "desktop.py"
NOTIFY = SHARE / "notify.ps1"
USAGE_HELPER = SHARE / "usage.py"
SIGNIN_HELPER = SHARE / "signin.py"
# The waiter Claude Code runs in the background at the start of each session and at the end of each turn, which hands
# the session /after-switch from inside once claude-switch says so, where no key reaches it too: wake.py on Windows, and
# share/wake.sh elsewhere.
WAKE_HELPER = SHARE / ("wake.py" if WINDOWS else "wake.sh")
# Windows: what Claude Code runs as the StopFailure hook, which runs claude-switch hook, see hook.py.
HOOK_HELPER = SHARE / "hook.py"
SELF = pathlib.Path(__file__).resolve()
# When this run started: a hook tells by it whether its session failed before the last switch.
STARTED = int(time.time() * 1000)

# Automatic switching is on while this file is there.
AUTO_FLAG = STORE / ".auto"
# The account a switch typed by hand holds while automatic switching is on, until it runs out: one an earlier
# claude-switch made, since a switch by hand turns automatic switching off now, see chosen_by_hand.
HOLD = STORE / ".hold"
# The order the kinds of account rank in, see claude-switch auto order, and the one with no such file.
ORDER_FILE = STORE / ".auto-order"
DEFAULT_ORDER = ("ultra", "key", "max")
# An order of your own, one account file name a line, see claude-switch order: automatic switching takes the first
# account with room in it, before the kinds.
ACCOUNT_ORDER = STORE / ".order"
# The 5-hour limit of a plan counts too while this file is there, see claude-switch auto 5-hour.
FIVE_HOUR_FLAG = STORE / ".auto-5-hour"
# From when the running sessions ask the account of the last switch, in milliseconds, see asks_from.
SWITCHED = STORE / ".switched"
# How long Claude Code needs to take in a key, which settings.json holds, in milliseconds: it waits for the file to
# rest, 1.0 to 1.31 s after its last write with 2.1.358. Until then a running session asks the account it had.
TAKE_IN_MS = int(os.environ.get("CLAUDE_SWITCH_TAKE_IN_MS") or 2000)
# The sessions a switch to another claude.ai account took Remote Control from, until claude-switch remote is done.
REMOTE = STORE / ".remote.json"
# When each session was woken, one file per session.
WOKEN = STORE / ".woken"
# There while Claude Desktop is on the account an automatic switch left, until the next watch brings it along: see
# desktop_catches_up.
DESKTOP_LEFT = STORE / ".desktop-left"
# What the automatic switches did and what claude-switch said meanwhile: a hook's stderr goes to Claude.
AUTO_LOG = STORE / ".auto.log"
# What the helpers keep of each claude.ai account, by its accountUuid: its session of claude.ai in Chrome, and its
# sign-in of Desktop with, on Windows, the storage of Desktop's window beside it.
WEB_SAVED = STORE / ".web"
DESKTOP_SAVED = STORE / ".desktop"
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
# What runs the watch: its systemd timer elsewhere, the scheduled task install.ps1 registers on Windows.
WATCH_TIMER = "claude-switch-watch.timer"
WATCH_TASK = "claude-switch-watch"
# What Claude Code passes to the StopFailure hook of claude-switch. A budget comes back as unknown.
HOOK_MATCHER = "rate_limit|billing_error|authentication_failed|oauth_org_not_allowed|account_on_hold|unknown"
# How long a request may wait for the reset of a limit, in milliseconds, in a program that has Claude Code wait one out,
# CLAUDE_CODE_RETRY_WATCHDOG, as Yep Anywhere does: that request keeps the account it went out on, and its turn never
# ends, so the hook never runs. With a reset further away it fails at once (2.1.301 and later).
LIMIT_WAIT = "CLAUDE_CODE_RETRY_WATCHDOG_MAX_USAGE_LIMIT_WAIT_MS"
LIMIT_WAIT_MS = "60000"
# How long Claude Code lets the waiter wait, in seconds: a week. The timeout of a hook ends it, and the end of the next
# turn starts another one.
WAKE_TIMEOUT = 604800
# The words a gateway answers with when a key spent its budget, which Claude Code reports as unknown.
BUDGET_WORDS = re.compile(r"budget|credit balance|insufficient_quota|spend limit")
# The key a gateway's error names, by its last 4 characters, as LiteLLM writes it: sk-...wxyz.
NAMED_KEY = re.compile(r"sk-\.\.\.([A-Za-z0-9_-]{4})(?![A-Za-z0-9_-])")

# What belongs to the account in .credentials.json: what claude's own logout deletes with the login (2.1.314).
# mcpOAuth and the rest never move.
LOGIN_KEYS = ("claudeAiOauth", "designOauth", "cloudSessionsOauth", "organizationUuid", "trustedDeviceToken",
              "trustedDeviceEnrolledAfterRefusalAtMs", "enterpriseGateway")

# What claude itself clears in .claude.json when the account changes. It fetches them again.
CACHES = ("managedSettingsNoticeSeenOrg", "additionalModelOptionsCache", "additionalModelOptionsAnsweredAt",
          "additionalModelCostsCache", "modelAccessCache", "orgModelDefaultCache", "cachedArtifactRoster",
          "artifactRosterDenied", "lastSeenOrgDefaultUpdatedAt", "clientDataCache", "clientDataCacheSlots",
          "autoCompactWindowsCache", "cachedUsageUtilization", "metricsStatusCache", "metricsStatusCacheByPrincipal",
          "githubWebConnectionStatusCache", "unusedLimitResetStatusCache", "startupPrefetchedAt")

# The names that are commands of this script, which no account may take: claude-switch NAME switches. The words of the
# protocol are among them, see docs/protocol.md.
COMMANDS = ("list", "login", "key", "rename", "delete", "order", "backup", "refresh", "help", "auto", "watch", "hook",
            "remote", "use", "add", "renew", "group", "protocol", "start", "state", "input", "cancel", "worker", "set",
            "own")

# The accounts are in two groups, and the machine is on an account of one of them, the active one, where automatic
# switching goes: own, your accounts and keys, and proxy, gateway keys another program keeps, whose model names that
# program writes in settings.json. A key of proxy owns only these entries of the env, so a switch, the saving of entries
# changed by hand and the keeping of a key no account keeps leave the model names there alone. The settings of own stay
# where they always were, in the store, and those of proxy go in a folder of their own.
GROUP_NAMES = ("own", "proxy")
PROXY_ENV = ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "ANTHROPIC_CUSTOM_HEADERS")
GROUP_FILE = STORE / ".group"
# The account that was active in a group when the machine left it, which group use goes back to.
LAST = ".last"
# The protocol other programs drive claude-switch with, see docs/protocol.md: the commands with --json answer one JSON
# object on the standard output, and every word for people goes to the standard error.
PROTOCOL = 1
# How long a command with --json waits for the store another run holds before it answers busy, in seconds.
LOCK_WAIT = float(os.environ.get("CLAUDE_SWITCH_LOCK_WAIT") or 20)
# The sign-ins login start leads, one file each, and how long one waits for its code, in seconds. Claude Code's own
# sign-in sets no limit: 2.1.340 still took a code after 14 minutes and a half.
FLOWS = STORE / ".flows"
SIGNIN_TIMEOUT = int(os.environ.get("CLAUDE_SWITCH_SIGNIN_TIMEOUT") or 900)
# The commit install.ps1 or install.sh installed from, which protocol gives as the version.
VERSION_FILE = SHARE / "version"
# What an Anthropic API key starts with: sk-ant-usr is the key of a person, sk-ant-svc of a service account and
# sk-ant-api of a workspace, the legacy kind. What they share is all that's asked, so the next kind is taken too.
API_KEY_PREFIX = "sk-ant-"
# What an Admin API key starts with, which manages an organization and can't call Claude.
ADMIN_KEY_PREFIX = "sk-ant-admin"
# The ellipsis of the placeholders protocol gives, kept out of this file's text, which stays ASCII.
ELLIPSIS = chr(0x2026)

# A gateway key account is the set of these entries in the env of ~/.claude/settings.json: a token there goes before the
# claude.ai login, and the model names and the URL belong to the gateway. A switch replaces all of them, the other
# entries of env stay. A long-lived token, from claude setup-token, is kept as a key account too, its token in
# CLAUDE_CODE_OAUTH_TOKEN, which claude takes before the claude.ai login when another program writes it there: a switch
# puts it in .credentials.json instead, see token_login_of. The model names are every one Claude Code reads
# (code.claude.com/docs/en/env-vars, 2026-12-09): the model, the small fast one, the default of new sessions, what each
# alias resolves to with the name, the description and the capabilities the /model picker shows for it, a custom entry
# of the picker with the same three, and the model of auto mode.
KEY_ENV = ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "ANTHROPIC_CUSTOM_HEADERS",
           "CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_MODEL", "ANTHROPIC_SMALL_FAST_MODEL", "ANTHROPIC_DEFAULT_MODEL",
           "ANTHROPIC_DEFAULT_HAIKU_MODEL", "ANTHROPIC_DEFAULT_HAIKU_MODEL_NAME",
           "ANTHROPIC_DEFAULT_HAIKU_MODEL_DESCRIPTION", "ANTHROPIC_DEFAULT_HAIKU_MODEL_SUPPORTED_CAPABILITIES",
           "ANTHROPIC_DEFAULT_SONNET_MODEL",
           "ANTHROPIC_DEFAULT_SONNET_MODEL_NAME", "ANTHROPIC_DEFAULT_SONNET_MODEL_DESCRIPTION",
           "ANTHROPIC_DEFAULT_SONNET_MODEL_SUPPORTED_CAPABILITIES", "ANTHROPIC_DEFAULT_OPUS_MODEL",
           "ANTHROPIC_DEFAULT_OPUS_MODEL_NAME", "ANTHROPIC_DEFAULT_OPUS_MODEL_DESCRIPTION",
           "ANTHROPIC_DEFAULT_OPUS_MODEL_SUPPORTED_CAPABILITIES", "ANTHROPIC_DEFAULT_FABLE_MODEL",
           "ANTHROPIC_DEFAULT_FABLE_MODEL_NAME", "ANTHROPIC_DEFAULT_FABLE_MODEL_DESCRIPTION",
           "ANTHROPIC_DEFAULT_FABLE_MODEL_SUPPORTED_CAPABILITIES", "ANTHROPIC_CUSTOM_MODEL_OPTION",
           "ANTHROPIC_CUSTOM_MODEL_OPTION_NAME", "ANTHROPIC_CUSTOM_MODEL_OPTION_DESCRIPTION",
           "ANTHROPIC_CUSTOM_MODEL_OPTION_SUPPORTED_CAPABILITIES", "CLAUDE_CODE_AUTO_MODE_MODEL")
# The model names of a key, which a key of proxy owns too once add or set gave it some: see owned_env.
MODEL_ENV = tuple(name for name in KEY_ENV if name not in PROXY_ENV and name != "CLAUDE_CODE_OAUTH_TOKEN")
# What a long-lived token starts with, which claude setup-token prints.
TOKEN_PREFIX = "sk-ant-oat"
# A year, the most a long-lived token lasts: how far ahead the login a switch makes of one ends.
TOKEN_YEAR_MS = 31536000000
# The values you had of the gateway entries, kept while the machine is on a key: see set_key_env.
OWN_ENV = STORE / ".own-env"
# Your own model and modelPicker of settings.json, kept while claude-switch has others there, and the ones it wrote
# last, which tell a /model made since: see write_models.
MODEL_ASIDE = STORE / ".own-model"
MODEL_WRITTEN = STORE / ".model-written"
# Your own model and modelPicker as a program that wrote its own in settings.json gave them (own) while none is kept
# aside: each the value and what settings.json held then. They count as yours until settings.json holds another value
# than then, a /model of yours, and go aside or back in settings.json at the next write: see own_models.
OWN_VALUES = STORE / ".own-values"
# Yours, in place of a model or of the rows of the picker write_models takes.
OWN = object()

# A stored access token with less than this left is refreshed. The task runs every 4 hours.
REFRESH_AHEAD_MS = 270 * 60 * 1000
# A live access token with less than this left is renewed before automatic switching reads with it: the watch runs
# every 5 minutes, and usage.py reads with a token that has more than READABLE_MS left.
RENEW_AHEAD_MS = 5 * 60 * 1000
READABLE_MS = 60 * 1000
# A sign-in that ends within this is announced.
WARN_AHEAD_MS = 3 * 24 * 3600 * 1000
# A sign-in that ends within this is reminded of by list, the prompt and a switch.
REMIND_AHEAD_MS = 7 * 24 * 3600 * 1000
# Offline, claude retries without end, so each run of it gets this long.
CLAUDE_SECONDS = 60

# What stops the script: TERM, INT and HUP here, Ctrl+C and Ctrl+Break on Windows.
STOPS = tuple(getattr(signal, name) for name in ("SIGTERM", "SIGINT", "SIGHUP", "SIGBREAK") if hasattr(signal, name))
# A claude run in the background opens no console window on Windows.
NO_WINDOW = subprocess.CREATE_NO_WINDOW if WINDOWS else 0
# Windows: a Remote Control server, and the programs of Claude Desktop, which has a sign-in of its own.
REMOTE_CONTROL = re.compile(r"\sremote-control(\s|$)")
DESKTOP_PROGRAM = re.compile(r"\\WindowsApps\\Claude_|\\AnthropicClaude\\|\\Claude-Data\\[^\\]+\\claude-code\\|"
                             r"\\Packages\\Claude_[^\\]+\\LocalCache\\|\\Roaming\\Claude\\claude-code\\", re.IGNORECASE)
CREDMAN = ("Claude Code keeps its login in the Windows Credential Manager now (its flag tengu_windows_credman is on), "
           "and claude-switch switches .credentials.json only.")

LOCKS = []
# The files this run is writing aside, which only it may remove.
WRITING = []
SIGNIN = None
STUB = None
DEAD = False
# Set while claude.ai in Chrome is on the account of a sign-in rather than on the live one.
WEB_AWAY = False
# The open file that holds the store lock.
STORE_LOCK = None
# Set while claude-switch switches on its own: Desktop restarts without a question.
AUTO = False
# Set when Claude Desktop stayed on its account because it runs this, one of its Code sessions for instance.
DESKTOP_KEPT = False
# The account the last route went to, and why, for the hook.
ROUTED_TO = ""
ROUTED_WHY = ""
# The sessions the last route stayed for, which a switch would take Remote Control from for good.
ROUTED_HELD = ""
# The Code sessions of Claude Desktop the last route stayed for, in the middle of a turn a restart would cut.
ROUTED_BUSY = ""
# The model of settings.json before this run first changed it, and whether it did: the running sessions follow at the
# end, see model_follow, each keeping its own model under the name of the account the machine is on (Lucas, 2026-12-17:
# the model new sessions start on is theirs alone).
MODEL_BEFORE = ""
MODEL_CHANGED = False
MODEL_FOLLOWED = False
# The account the machine was on before the switch of this run, see model_follow.
LEFT_ACCOUNT = None
# Set once this run put a key in settings.json or took one out, see asks_from.
KEY_MOVED = False
# Set by --dry-run. DRY is set in the run on a copy --dry-run makes, see cmd_dry_run, where nothing reaches claude.ai in
# Chrome, Claude Desktop, the sessions, the scheduled task, a notification or claude. DRY_HOME is that copy, which goes
# at the end.
DRY_RUN = False
DRY = bool(os.environ.get("CLAUDE_SWITCH_DRY"))
DRY_HOME = None
# usage.py as a module, see process_tools.
PROCESS_TOOLS = None
# What each account has left, by file, for list and the prompt.
LEFT_OF = {}
# Set once the prompt hid the cursor of the terminal, which an exit shows again.
MENU_SHOWN = False
# Windows: the functions of the console the prompt uses, and the modes it changed, as (handle, mode before), which an
# exit puts back.
CONSOLE = None
CONSOLE_MODES = []
# ~/.claude-accounts/.auto.log while what claude-switch and its helpers say goes there, and where a hook's last
# sentence goes, to Claude.
LOGGING = None
HOOK_ERR = None
# Set by --json. Then what claude-switch says to people goes to WORDS, a file the answer carries as its message, and so
# does what its helpers print, every warning to NOTES as well as to the standard error, and the answer goes to
# ANSWER_FD, the standard output it had. ANSWER is what the command answers, CHANGED is set when it changed something,
# and a refusal leaves its code in ERROR, with ERROR_ACCOUNT, the account it names, when there is one.
JSON = False
JSON_DIR = None
WORDS = None
ANSWER_FD = None
ANSWER = None
CHANGED = False
ERROR = None
ERROR_ACCOUNT = ""
NOTES = []
# The group of the command, see use_group, its account files, and the group the machine is on.
GROUP = "own"
GROUP_DIR = STORE
GROUP_FILES = []
ACTIVE_GROUP = "own"
# The account keep_unkept_key kept last, None when it kept none.
KEPT = None

USAGE = """\
Usage:
  claude-switch                          Open the list of the accounts, to switch, add, rename, delete or put
                                         them in order, and to turn automatic switching on or off.
  claude-switch NAME                     Switch the whole machine to NAME, a name or an email.
  claude-switch list                     Print the accounts and what each has left. * marks the active one.
  claude-switch login [ACCOUNT] [--switch] [OPTIONS]
                                         Sign in an account and keep it here. The machine stays on its
                                         account, and claude.ai in Chrome goes back to it when it can,
                                         unless --switch puts the machine on the new one. With ACCOUNT,
                                         a name or an email already here, it renews that one: claude.ai
                                         in Chrome goes to it first and the sign-in page asks for its
                                         email. A new account goes to the end of the order. With
                                         automatic switching on, the accounts are ranked at once after
                                         an add or a renewal. OPTIONS go to claude auth login.
  claude-switch key import NAME          Keep the gateway key now in ~/.claude/settings.json as the
                                         account NAME: its token, URL and model names.
  claude-switch key add NAME [--switch] [--token] [--like KEY] [--api-key] [--base-url URL] [--env VAR=VALUE]...
                    [--backup-of ACCOUNT]
                                         Keep a gateway key as the account NAME, and switch to it with
                                         --switch. The token is asked on the terminal, where it shows
                                         as you type or paste it, or read from the standard input.
                                         --like takes the URL and model names of KEY, --api-key sends
                                         the token as an Anthropic API key, x-api-key, rather than a
                                         bearer token. A long-lived token, which claude setup-token
                                         prints, sk-ant-oat..., is kept as the login of its
                                         subscription, and so is any token with --token. --backup-of
                                         keeps it as the backup of the claude.ai account ACCOUNT, see
                                         backup.
  claude-switch key renew NAME           Give the gateway key or the long-lived token NAME a new token,
                                         asked the same way.
  claude-switch key remove NAME          Forget the gateway key or the long-lived token NAME, and take it
                                         out of ~/.claude/settings.json when it is active.
  claude-switch set NAME --field ID=VALUE...
                                         Change what the gateway key NAME holds besides its token: a model
                                         name, such as default_model, the model a session opened while it is
                                         in use starts with, models, the JSON list of the models it serves, or
                                         model_picker, its rows of the /model picker in JSON. On any other
                                         account, its default_model alone. An empty VALUE takes it away.
  claude-switch own --field ID=VALUE...  Your own model and model_picker, for a program that wrote its own
                                         in ~/.claude/settings.json: they come back on your own accounts.
  claude-switch order [NAME...]          Put the accounts NAME... first, in that order, the others after them
                                         in the order they had, or print the order. Automatic switching takes
                                         the first account with room in it. An account added later goes
                                         to its end.
  claude-switch order --by-kind [KIND...]
                                         Rank the accounts by kind, those added later too, the KINDs
                                         first, as auto order does.
  claude-switch backup NAME --of ACCOUNT Keep the long-lived token NAME as the backup of the claude.ai account
                                         ACCOUNT, the login of the same subscription: automatic switching
                                         ranks it right after ACCOUNT, goes to it when the sign-in of
                                         ACCOUNT ends, and a limit either one meets holds for both. Once
                                         ACCOUNT signs in again, the machine leaves the token for it. With
                                         --none in place of --of ACCOUNT it backs up no account.
  claude-switch rename NAME NEW_NAME     Rename an account.
  claude-switch delete NAME              Delete the account NAME: a gateway key as key remove does, a
                                         claude.ai account with its login saved here and its saved
                                         sessions of claude.ai in Chrome and of Desktop. Not the account
                                         Claude Code is on.
  claude-switch refresh [--force]        Refresh the login of the accounts that are not active.
                                         The claude-switch-refresh task runs it at logon and every
                                         4 hours. --force refreshes them even when not due.
  claude-switch auto [on|off]            Turn automatic switching on or off, or say how it stands.
                                         On, the machine goes to the best account with room: every 5
                                         minutes while a session is open, and as soon as a session
                                         meets a limit, which then carries on by itself.
  claude-switch auto order [KIND...]     Say which kind of account comes first, or print the order. A
                                         KIND is ultra, a subscription with no 5-hour limit, max, Max
                                         and the other plans, or key, an API or gateway key. Those left
                                         out follow in the order ultra, key, max. It takes the place of
                                         the order of the accounts, and ranks those added later too.
  claude-switch auto 5-hour [on|off]     Count the 5-hour limit of Max, Pro and the other plans too, or
                                         only the week, or say which. On, an account that used up its 5
                                         hours has no room until they reset.
  claude-switch use NAME                 Switch the whole machine to NAME, as claude-switch NAME does. NAME
                                         may be the id of an account too.
  claude-switch group [use GROUP | move NAME GROUP]
                                         Say the groups of the accounts, put the machine on an account of
                                         GROUP, or move the account NAME to GROUP. own holds your accounts,
                                         proxy gateway keys another program keeps and writes the model names
                                         of. Automatic switching goes within the group the machine is on.
  claude-switch protocol                 Say the versions of the protocol claude-switch speaks with other
                                         programs, which add --json to a command, and use add, renew and
                                         login start, state, input and cancel. See docs/protocol.md.
  claude-switch help                     Print this help, as -h and --help do.

A switch changes the account only, wherever you call it. New sessions start on it and running
sessions move to it at their next request. claude.ai in Chrome follows it too, once the companion
extension in ~/.local/share/claude-switch/chrome-extension is loaded in Chrome. Claude Desktop
follows it as well: an open Desktop is restarted when you answer yes in a terminal. A Remote Control
server (claude remote-control) is stopped when you answer yes, so what keeps it running starts it
again on the new account.

A switch to a gateway key puts its entries in the env of ~/.claude/settings.json, a switch to a
claude.ai account empties them again, which running sessions follow too. The model of
settings.json new sessions start on follows the claude.ai account then: a model of the gateway
there becomes the claude.ai one of its family, opus, fable, sonnet or haiku as its name says. A
running session keeps its model, under the account's name for it, at its empty prompt: claude-switch
types /model there, in its console on Windows and its tmux pane elsewhere, or has the
claude-switch-remote service do it outside tmux. A switch to an Anthropic API key also approves it for
Claude Code, as Use custom API key in /config does. claude.ai in Chrome and Claude Desktop stay on
their account. A gateway key settings.json holds that no account keeps is kept as an account named
after its gateway, which key import NAME names instead.

A sign-in lasts about 28 days, and only a new sign-in moves its end. From 7 days before, list, the
prompt and a switch say when it ends, with the claude-switch login that renews it.

Automatic switching goes to the first account with room, whatever models it serves. Through a switch,
automatic or by hand, each running session keeps its model, under the account's own name for it; one
whose model the account doesn't serve stops at its next request. A session you open starts with the
default of the account: the default model of a gateway key, which shows its rows of /model too, or of
any other account, set with claude-switch set NAME --field default_model=MODEL, else
your own. Meanwhile your own model and rows of /model are kept aside, and come back once the machine
is on an account of yours again. A /model you pick while an account with a default is in use, a
gateway key with one for instance, becomes the default model of that account.

The best account with room is the first one with room in the order. The order is the one the accounts
were added in, until you move one with claude-switch order or in the list claude-switch opens: an
account you add goes to the end. The kinds rank only if you ask for them, with claude-switch order
--by-kind or auto order: an Ultra subscription first, then a key, then another plan, or as you say,
and between accounts of the same kind the one the machine is on stays until it runs out. Several
accounts kept before that, with no order set, rank by kind the same way until you add the next one,
which keeps the order they have then and goes after them. Only the weekly limit counts, unless
claude-switch auto 5-hour on counts the 5-hour limit too. An account that stops a session waits until
its limit resets. A switch typed by hand turns automatic switching off and says so: the machine stays
on the account you chose until claude-switch auto on, which goes at once to the first account with
room.

Adding an account doesn't switch to it, unless with --switch. With automatic switching on, the
machine goes to a new account only once none before it has room. Added with --switch, the machine is
on it until the next check, which moves it to an account before it with room.

A switch to another claude.ai account takes Remote Control from the sessions. claude-switch brings it
back in each, at its prompt or mid-turn: it presses Ctrl+X Ctrl+Q, which it binds to /remote-control in
~/.claude/keybindings.json, in the console of the session on Windows and in its tmux pane elsewhere,
or has the claude-switch-remote service press it outside tmux. A session you named keeps its name:
claude-switch renames it on claude.ai once Remote Control is back. Then it presses Ctrl+X Ctrl+R the
same way in every running session, bound to /after-switch, a skill it writes in ~/.claude/skills: the
session sends its last reply again, which the Claude app may not show, or carries on where it stopped.
claude-switch names the sessions it can't bring back. While one it can't reach has Remote Control on,
automatic switching doesn't go to a better claude.ai account, only away from one that runs out.

A long-lived token goes in ~/.claude/.credentials.json, as the login of a subscription, so the sessions
that read that file follow a switch to it, as they follow a switch between claude.ai accounts. It ranks
as the plan it was made on, and what it has left is read from the headers of a request to the Anthropic
API that asks for no output. Remote Control doesn't run on it: automatic switching doesn't go to it while
a session has Remote Control on and the account in use has room, and the sessions that had it get it back
at the next switch to a claude.ai account.

The credit an Anthropic API key has left is not readable: no API gives it out, and the Billing page
of the Claude Console shows it.

Don't use /logout on an account you want to keep: it revokes the login saved here too.
To forget an account, delete it with claude-switch delete NAME, or with d in the prompt.
"""


def fail(code, message):
    """Stops on MESSAGE, nothing changed, which goes to the standard error. With --json it's the message of the refusal
    CODE, one of the protocol's, and a wrong call exits 2, a store another run holds 75. Every other stop exits 1."""
    global ERROR
    print(f"claude-switch: {message}", file=sys.stderr)
    if not JSON:
        sys.exit(1)
    ERROR = {"code": code, "message": message, **({"account": ERROR_ACCOUNT} if ERROR_ACCOUNT else {})}
    sys.exit(2 if code == "usage" else 75 if code == "busy" else 1)


def die(message):
    fail("internal", message)


def warn(message):
    print(f"claude-switch: {message}", file=sys.stderr)
    if JSON:
        NOTES.append(message)


def stop(number, frame):
    sys.exit(143)


@contextlib.contextmanager
def stops_deferred():
    """A stop that comes during the block waits until it is done, then ends the script as it would have."""
    caught = []
    previous = {number: signal.signal(number, lambda number, frame: caught.append(number)) for number in STOPS}
    try:
        yield
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)
    if caught:
        sys.exit(143)


def dig(data, *keys):
    """DATA[key][key]..., None as soon as a level is not an object."""
    for key in keys:
        if not isinstance(data, dict):
            return None
        data = data.get(key)
    return data


def alt(value, default):
    """jq's VALUE // DEFAULT: null and false don't count."""
    return default if value is None or value is False else value


def number(value):
    """A time in ms of the store, 0 when there is none."""
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def now_ms():
    return int(time.time() * 1000)


def load(path):
    """The JSON in PATH. A BOM a Windows editor may have added is skipped."""
    return json.loads(pathlib.Path(path).read_text(encoding="utf-8-sig"))


def load_or_none(path):
    try:
        return load(path)
    except (OSError, ValueError):
        return None


def dumps(data):
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def write_private(path, text):
    """TEXT in PATH, readable only by you. UTF-8 without a BOM and with Linux line ends, as claude writes it."""
    pathlib.Path(path).unlink(missing_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def replace(source, target):
    """os.replace. On Windows a file another program reads can't be replaced for a moment, so it tries again."""
    tries = 50 if WINDOWS else 1
    while True:
        try:
            os.replace(source, target)
            return
        except PermissionError:
            tries -= 1
            if tries <= 0:
                raise
            time.sleep(0.1)


def save(path, data):
    """DATA in PATH, written aside first and renamed after."""
    temporary = pathlib.Path(f"{path}.tmp")
    write_private(temporary, dumps(data))
    replace(temporary, path)


def make_store():
    STORE.mkdir(parents=True, exist_ok=True)
    if not WINDOWS:
        STORE.chmod(0o700)


def accounts():
    """The account files, in the order of the list."""
    return sorted(path for path in STORE.glob("*.json") if path.is_file() and not path.name.startswith("."))


def quote(text):
    """TEXT as one argument of a command to type: as is when nothing in it needs quotes, else quoted for PowerShell
    on Windows and for the shell elsewhere. Windows PowerShell may split a word at a comma, and cmd expands %."""
    if not WINDOWS:
        return shlex.quote(text)
    if re.fullmatch(r"[\w.:/=+-][\w@.:/=+-]*", text):
        return text
    return "'" + text.replace("'", "''") + "'"


def is_dead(data):
    return alt(dig(data, "dead"), None) is not None


def signed_in(credentials):
    """A login with a token in it. claude empties both tokens when the server refuses a refresh."""
    token = dig(credentials, "claudeAiOauth", "accessToken")
    return isinstance(token, str) and len(token) > 0


def account_file(config_path):
    """The file of the account in a .claude.json, None when it holds no account."""
    account = dig(load_or_none(config_path), "oauthAccount")
    email = dig(account, "emailAddress")
    if email is None:
        return None
    organization = str(alt(dig(account, "organizationUuid"), "none"))[:8]
    return STORE / (re.sub(r"[^\w@.-]", "_", f"{email}_{organization}") + ".json")


def renewable(credentials):
    """A login claude renews, with its refresh token: the login of a claude.ai account. One signed in without it is a
    long-lived token, which claude setup-token makes, see keep_live_token."""
    token = dig(credentials, "claudeAiOauth", "refreshToken")
    return isinstance(token, str) and len(token) > 0


def live_file():
    """The file of the live account, None when nobody is signed in, and when a long-lived token is: it's no claude.ai
    account's login, and would sign out the account whose file took it."""
    credentials = load_or_none(CREDENTIALS)
    if not signed_in(credentials) or not renewable(credentials):
        return None
    return account_file(CONFIG)


def ended_file():
    """The file of the claude.ai account whose sign-in ended while Claude Code was on it: claude empties both tokens
    when the server refuses to renew them, and ~/.claude.json goes on naming the account. None when the login there has
    a token, and when no account keeps it."""
    login = dig(load_or_none(CREDENTIALS), "claudeAiOauth")
    if not isinstance(login, dict) or login.get("accessToken") != "" or login.get("refreshToken") != "":
        return None
    file = account_file(CONFIG)
    return file if file is not None and file.is_file() else None


def note_ended():
    """The account whose sign-in ended while Claude Code was on it is signed out from then on, as one whose refresh was
    refused: only a new sign-in helps, and nothing puts the login kept here back, which the server refused too."""
    file = ended_file()
    if file is not None and not is_dead(load(file)):
        mark_signed_out(file)


def mark_signed_out(file):
    data = load(file)
    data["dead"] = datetime.date.today().strftime("%d/%m/%Y")
    save(file, data)
    label = read_account(file).label
    notify_once(f"dead:{file.name}", f"Claude account {label} is signed out", f"Sign in again: {login_hint(label)}")


def free_key_name(base):
    """BASE, or BASE with a number when an account has that name or its file already: the name of a key claude-switch
    keeps by itself."""
    name, number = base, 1
    while name_problem(name) is not None or key_file(name).exists():
        number += 1
        name = f"{base} {number}"
    return name


def token_login():
    """True when Claude Code is signed in with a long-lived token in .credentials.json: a login without a refresh
    token."""
    credentials = load_or_none(CREDENTIALS)
    return signed_in(credentials) and not renewable(credentials)


def live_token():
    """The long-lived token account whose token Claude Code is signed in with in .credentials.json. None when it isn't
    signed in with a token, or no account keeps it. Tokens are compared here, never printed."""
    if not token_login():
        return None
    live = dig(load_or_none(CREDENTIALS), "claudeAiOauth", "accessToken")
    return next((file for file in accounts()
                 if is_token(file) and dig(load_or_none(file), "env", "CLAUDE_CODE_OAUTH_TOKEN") == live), None)


def keep_live_token():
    """A long-lived token Claude Code is signed in with in .credentials.json would be lost by the next switch to a
    claude.ai account, which writes its own login there. So it's kept first, as key add --token keeps one, named after
    its kind, with a number when that name is taken. A switch to it later puts it back there."""
    if not token_login() or live_token() is not None:
        return
    name = free_key_name("long-lived token")
    make_store()
    save(key_file(name), token_dated({"kind": "key", "name": name, "id": new_id(), "env": {
        "CLAUDE_CODE_OAUTH_TOKEN": dig(load(CREDENTIALS), "claudeAiOauth", "accessToken")}}))
    warn(f"~/.claude/.credentials.json held a long-lived token no account kept: it is kept as {name}. Rename it with: "
         f"claude-switch rename {quote(name)} NEW_NAME")


def pick_login(credentials):
    return {key: value for key, value in credentials.items() if key in LOGIN_KEYS and value is not None}


def store_account(credentials_path, config_path, file):
    """The account of CREDENTIALS_PATH and CONFIG_PATH in FILE. The name and the default model stay when the file
    exists."""
    make_store()
    before = load_or_none(file) if file.is_file() else None
    name, default = dig(before, "name"), dig(before, "default_model")
    credentials = load(credentials_path)
    config = load(config_path)
    save(file, {"name": name if isinstance(name, str) else "", "id": login_id(config),
                "login": pick_login(credentials), "oauthAccount": dig(config, "oauthAccount"),
                **({} if default is None else {"default_model": default})})


def login_id(data):
    """The id of the claude.ai account in DATA, a .claude.json or an account file: the same for the same account in the
    same organization, so it stays across renames, sign-ins and refreshes, and comes back with the account. As
    bin/claude-switch makes it: the first 12 hex digits of the SHA-256 of ACCOUNT/ORGANIZATION and a newline."""
    def part(value):
        # jq's string interpolation: null as nothing, a string as it is, anything else as JSON.
        return "" if value is None or value is False else value if isinstance(value, str) else json.dumps(value)

    oauth = dig(data, "oauthAccount")
    text = f"{part(dig(oauth, 'accountUuid'))}/{part(dig(oauth, 'organizationUuid'))}\n"
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def new_id():
    """The id of a new key: 12 random hex digits."""
    return os.urandom(6).hex()


def ensure_store():
    """Brings a store of an earlier version to this one, under the lock: an account without an id gets one, which stays
    across renames, a long-lived token without the day it stops being valid gets one, and an account named like a
    command of this script, which claude-switch NAME would take for that command, gets another name."""
    for file in accounts():
        data = load_or_none(file)
        if not isinstance(data, dict):
            continue
        # An older claude-switch kept the token without that day. Its file was written when it was kept and only changed
        # after, so a year from its last change is the latest the day can be. Before the id, which changes it.
        if token_data(data) and "valid_until" not in data:
            data["valid_until"] = int(file.stat().st_mtime) * 1000 + TOKEN_YEAR_MS
            save(file, data)
        if not isinstance(data.get("id"), str) or not data["id"]:
            data["id"] = new_id() if data.get("kind") == "key" else login_id(data)
            save(file, data)
        name = data.get("name")
        if not isinstance(name, str) or name not in COMMANDS:
            continue
        number = 2
        while name_problem(f"{name} {number}", file) is not None:
            number += 1
        set_name(file, f"{name} {number}")
        warn(f"{name} is a command of claude-switch now, so that account is called {name} {number}. Rename it with: "
             f"claude-switch rename {quote(f'{name} {number}')} NEW_NAME")


def fingerprint(path, under_login):
    """A fingerprint of the tokens of every grant in PATH, never the tokens themselves. None when PATH can't be read."""
    data = load_or_none(path)
    if data is None:
        return None
    if under_login:
        data = dig(data, "login")
    tokens = []
    for grant in ("claudeAiOauth", "designOauth", "cloudSessionsOauth"):
        tokens += [dig(data, grant, "accessToken"), dig(data, grant, "refreshToken")]
    return hashlib.sha256(json.dumps(tokens).encode()).hexdigest()


def holder_of_live(file):
    """The stored account, other than FILE, whose tokens are the live ones. Two accounts never share a token."""
    live = fingerprint(CREDENTIALS, False)
    if live is None:
        return None
    return next((other for other in accounts()
                 if other != file and not is_key(other) and fingerprint(other, True) == live), None)


def save_live():
    """Refresh tokens rotate, so the live login is saved before anything replaces it."""
    file = live_file()
    if file is not None:
        store_account(CREDENTIALS, CONFIG, file)


def repair_live():
    """A switch cut between its two renames, by a kill or a power cut, leaves the login of one account under the name
    of the other. Every command completes it before it saves the live login."""
    file = live_file()
    other = holder_of_live(file) if file is not None else None
    if other is None:
        return
    lock_live()
    apply_account(other)
    release_locks()
    warn(f"A switch to {read_account(other).label} had been cut short, it is completed.")


def local_date(ms):
    seconds = number(ms) // 1000
    return datetime.datetime.fromtimestamp(seconds).strftime("%d/%m/%Y") if seconds > 0 else "-"


# Max 20x is called Ultra since 30/10/2026, and Max 5x Max (Claude Help Center, "What is the Ultra plan?"). Claude Code
# still says max for both, and tells Ultra by this rate limit tier (read in the 2.1.302 binary).
ULTRA_TIER = "default_claude_max_20x"


def plan_of(data, login):
    """The plan of an account, as claude.ai names it. Claude Code fetches the profile of the account again at its
    start, while a token refresh leaves the plan of the login as it was, so the profile comes first."""
    organization = dig(data, "oauthAccount", "organizationType")
    plan = organization[len("claude_"):] if isinstance(organization, str) and organization.startswith("claude_") else ""
    plan = plan or alt(dig(login, "subscriptionType"), "-")
    tier = alt(dig(data, "oauthAccount", "organizationRateLimitTier"), dig(login, "rateLimitTier"))
    return "ultra" if plan == "max" and tier == ULTRA_TIER else str(plan)


def read_account(file):
    """name, email, plan, ends (the date the sign-in ends or "signed out") and label of an account file. A gateway key
    shows its URL as the email and key as the plan, a long-lived token long-lived token and token."""
    data = load(file)
    login = dig(data, "login", "claudeAiOauth")
    name = dig(data, "name")
    name = name if isinstance(name, str) else ""
    if token_data(data):
        return types.SimpleNamespace(data=data, name=name, email="long-lived token", plan="token",
                                     ends=local_date(alt(dig(data, "valid_until"), 0)),
                                     label=name or "long-lived token")
    if dig(data, "kind") == "key":
        url = alt(dig(data, "env", "ANTHROPIC_BASE_URL"), "gateway key")
        url = url if isinstance(url, str) else json.dumps(url)
        return types.SimpleNamespace(data=data, name=name, email=url, plan="key", ends="-", label=name or url)
    email = dig(data, "oauthAccount", "emailAddress")
    email = email if isinstance(email, str) else ""
    ends = "signed out" if is_dead(data) else local_date(alt(dig(login, "refreshTokenExpiresAt"), 0))
    return types.SimpleNamespace(data=data, name=name, email=email, plan=plan_of(data, login), ends=ends,
                                 label=name or email)


def login_hint(label):
    """The command that renews the account called LABEL."""
    return f"claude-switch login {quote(label)}"


def signin_over(file):
    """True for a claude.ai account whose login is no more: signed out, or past the date its sign-in ends."""
    data = load_or_none(file)
    if not isinstance(data, dict) or dig(data, "kind") == "key":
        return False
    ends = number(dig(data, "login", "claudeAiOauth", "refreshTokenExpiresAt"))
    return is_dead(data) or 0 < ends <= now_ms()


def find_account(who):
    """The files of the accounts called WHO, by id, name or email."""
    found = []
    for file in accounts():
        data = load_or_none(file)
        if dig(data, "id") == who or dig(data, "name") == who or dig(data, "oauthAccount", "emailAddress") == who:
            found.append(file)
    return found


def require_account(who):
    """The file of the account called WHO, or the reason it can't be chosen and an exit."""
    found = find_account(who)
    if len(found) > 1:
        fail("invalid", f"Several accounts match {who}. Name them in the prompt (r) and use the name.")
    if not found:
        fail("not-found", f"No account called {who}. Add it with: claude-switch login")
    return found[0]


def refuse_name(problem):
    """Refuses a name for what name_problem says of it."""
    fail("exists" if problem.startswith("Another account") else "invalid", problem)


def name_problem(name, file=None):
    """What is wrong with NAME for FILE, None when it's fine."""
    if name == "" or name.startswith("-") or any(unicodedata.category(char) == "Cc" for char in name):
        return "A name must not be empty, start with - or hold control characters."
    if name in COMMANDS:
        return f"{name} is a command of this script, choose another name."
    if re.fullmatch(r"[0-9]+", name):
        return f"{name} can only be a number in the list, the prompt selects by number."
    found = find_account(name)
    if len(found) > 1 or (len(found) == 1 and found[0] != file):
        return f"Another account is already called {name}."
    return None


def set_name(file, name):
    data = load(file)
    data["name"] = name
    save(file, data)


def group_of(file):
    """The group of the account FILE: own, unless it says another."""
    group = dig(load_or_none(file), "group")
    return group if isinstance(group, str) and group else "own"


def require_group(group):
    """Refuses a group claude-switch doesn't have."""
    if group not in GROUP_NAMES:
        fail("not-found", f"There is no group {group}: the groups are {', '.join(GROUP_NAMES)}.")


def group_dir(group):
    """The folder of the settings of GROUP: the store itself for own, where they were before there were groups."""
    return STORE if group == "own" else STORE / ".groups" / group


def group_files(group):
    """The account files of GROUP."""
    return [file for file in accounts() if group_of(file) == group]


def group_settings(group):
    """The settings of GROUP are those of what comes next, without reading the accounts."""
    global GROUP, GROUP_DIR, AUTO_FLAG, HOLD, ORDER_FILE, ACCOUNT_ORDER, FIVE_HOUR_FLAG
    GROUP = group
    GROUP_DIR = group_dir(group)
    AUTO_FLAG = GROUP_DIR / ".auto"
    HOLD = GROUP_DIR / ".hold"
    ORDER_FILE = GROUP_DIR / ".auto-order"
    ACCOUNT_ORDER = GROUP_DIR / ".order"
    FIVE_HOUR_FLAG = GROUP_DIR / ".auto-5-hour"


def use_group(group):
    """GROUP is the group of what comes next: its settings, and its accounts in GROUP_FILES."""
    global GROUP_FILES
    group_settings(group)
    GROUP_FILES = group_files(group)


def read_active_group():
    """The group the machine is on, as the store says. A name it doesn't know is own."""
    try:
        group = GROUP_FILE.read_text(encoding="utf-8").splitlines()[0].strip()
    except (OSError, IndexError, ValueError):
        group = ""
    return group if group in GROUP_NAMES else "own"


def set_active_group(group):
    """Makes GROUP the group the machine is on."""
    global ACTIVE_GROUP
    if group == "own":
        GROUP_FILE.unlink(missing_ok=True)
    else:
        write_text(GROUP_FILE, f"{group}\n")
    ACTIVE_GROUP = group


def owned_env(group, *files):
    """The entries of the env a key of GROUP owns: a key of own every gateway entry, a key of proxy its credential, URL
    and headers, and the model names add or set gave the key FILES holds, which it owns from then on. With the files of
    every key of proxy, those a switch between two of them empties."""
    if group == "own":
        return KEY_ENV
    names = set()
    for file in files:
        env = dig(load_or_none(file), "env") if file is not None else None
        names |= {name for name, value in (env if isinstance(env, dict) else {}).items()
                  if name in MODEL_ENV and isinstance(value, str) and value}
    return PROXY_ENV + tuple(sorted(names))


def owned_set(env, owned):
    """The entries of ENV among OWNED, see owned_env, that hold a value."""
    if not isinstance(env, dict):
        return {}
    return {key: value for key, value in env.items() if key in owned and value != ""}


def landed(file, previous=None):
    """The machine is on FILE now: its group is the active one, and the group it left goes back to PREVIOUS, the account
    it was on there, when group use brings it back."""
    global ACTIVE_GROUP, CHANGED
    group = group_of(file)
    if previous is not None and pathlib.Path(previous).is_file() and pathlib.Path(previous) != pathlib.Path(file):
        left = group_of(previous)
        if left != group:
            folder = group_dir(left)
            folder.mkdir(parents=True, exist_ok=True)
            write_text(folder / LAST, f"{pathlib.Path(previous).name}\n")
    if group != read_active_group():
        set_active_group(group)
        CHANGED = True
    ACTIVE_GROUP = group


def any_auto():
    """True while automatic switching is on in a group."""
    return any((group_dir(group) / ".auto").exists() for group in GROUP_NAMES)


def in_group():
    """" in the group GROUP" for a group other than own, which every word of the commands has always been about."""
    return "" if GROUP == "own" else f" in the group {GROUP}"


def existing_groups():
    """The groups there are: own, and proxy once an account or a setting names it."""
    return [group for group in GROUP_NAMES if group == "own" or group_dir(group).is_dir() or group_files(group)]


def group_state(group):
    """Where GROUP stands, as protocol answers give it: waiting is "" while its rotation is on and none of its accounts
    has room, rotation then staying where it is (dev-ai's model sets, R13'), else None."""
    folder, files, current = group_dir(group), group_files(group), GROUP
    auto, waiting = (folder / ".auto").exists(), None
    if auto and files and helper_command(USAGE_HELPER) is not None:
        group_settings(group)
        if best_of(files) is None:
            waiting = ""
        group_settings(current)
    return {"name": group, "active": group == ACTIVE_GROUP, "auto": auto,
            "five_hour": (folder / ".auto-5-hour").exists(), "order": "own" if own_order(folder / ".order") else "kind",
            "accounts": len(files), "waiting": waiting}


def ids_of(files):
    """The ids of the account files FILES, in their order."""
    ids = []
    for file in files:
        ident = dig(load_or_none(file), "id")
        ids.append(ident if isinstance(ident, str) else "")
    return ids


def make_group_dir():
    """The folder of the settings of the group of the command, made when it's the first setting. Another program sees
    the group from then on."""
    GROUP_DIR.mkdir(parents=True, exist_ok=True)
    if not WINDOWS:
        GROUP_DIR.chmod(0o700)


def forget_in_group(group, name):
    """The account file NAME is out of the settings of GROUP: an order of your own, where the same account added again
    later comes last as any new one, a hold, the account group use goes back to."""
    folder = group_dir(group)
    for marker in (".hold", LAST):
        with contextlib.suppress(OSError, IndexError):
            if (folder / marker).read_text(encoding="utf-8").splitlines()[0].strip() == name:
                (folder / marker).unlink(missing_ok=True)
    order = folder / ".order"
    try:
        lines = order.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, ValueError):
        return
    kept = [line for line in lines if line != name]
    if kept:
        write_text(order, "".join(f"{line}\n" for line in kept))
    else:
        order.unlink(missing_ok=True)


def is_key(file):
    """True when FILE is a gateway key account, a long-lived token included."""
    return dig(load_or_none(file), "kind") == "key"


def token_data(data):
    """True when DATA is a long-lived token: a key account with a token in CLAUDE_CODE_OAUTH_TOKEN, and none claude
    takes before it."""
    if dig(data, "kind") != "key":
        return False
    env = dig(data, "env")
    env = env if isinstance(env, dict) else {}
    return (alt(env.get("CLAUDE_CODE_OAUTH_TOKEN"), "") != "" and alt(env.get("ANTHROPIC_AUTH_TOKEN"), "") == ""
            and alt(env.get("ANTHROPIC_API_KEY"), "") == "")


def is_token(file):
    """True when FILE is a long-lived token, see token_data."""
    return token_data(load_or_none(file))


def token_dated(data):
    """DATA, an account about to be kept, with the day its long-lived token stops being valid when it's one: claude
    setup-token makes it valid a year, a date nothing reads from the token, so the year counts from now, the moment
    claude-switch keeps it, the moment it was made or after it. In milliseconds, as the end of a sign-in. A key keeps no
    date."""
    if token_data({**data, "kind": "key"}):
        data["valid_until"] = int(time.time()) * 1000 + TOKEN_YEAR_MS
    return data


def backs_up(token, account):
    """True when the long-lived token TOKEN is kept as the backup of the claude.ai account ACCOUNT, see cmd_backup."""
    if not is_token(token) or is_key(account):
        return False
    backed = dig(load_or_none(token), "backup_of")
    return isinstance(backed, str) and backed != "" and backed == dig(load_or_none(account), "id")


def key_noun(file):
    """What the key account FILE is, as messages name it."""
    return "long-lived token" if is_token(file) else "gateway key"


def filled(value):
    """jq's VALUE | length > 0: null and false are empty, a number counts by its size."""
    if value is None or isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return abs(value) > 0
    return len(value) > 0


def key_set(env):
    """The gateway entries of ENV that hold a value. claude takes an empty one as unset, and a switch leaves "" in place
    of an entry it takes out: a running session takes in an entry that changes, but keeps one that is gone."""
    if not isinstance(env, dict):
        return {}
    return {key: value for key, value in env.items() if key in KEY_ENV and value != ""}


def key_token(entries):
    """After key_set: the token, which claude takes before the claude.ai login, a long-lived token's included."""
    return alt(entries.get("ANTHROPIC_AUTH_TOKEN"),
               alt(entries.get("ANTHROPIC_API_KEY"), alt(entries.get("CLAUDE_CODE_OAUTH_TOKEN"), "")))


def key_credential(entries):
    """After key_set: what a gateway knows its key by, the token or else the headers of a gateway that takes the key
    there."""
    return alt(entries.get("ANTHROPIC_AUTH_TOKEN"),
               alt(entries.get("ANTHROPIC_API_KEY"),
                   alt(entries.get("CLAUDE_CODE_OAUTH_TOKEN"), alt(entries.get("ANTHROPIC_CUSTOM_HEADERS"), ""))))


def settings_data():
    """settings.json, {} when it is missing or empty, None when it can't be read as a JSON object."""
    try:
        if not SETTINGS.exists() or SETTINGS.stat().st_size == 0:
            return {}
        data = load(SETTINGS)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def settings_env():
    """The env of settings.json, {} when there is none to read."""
    env = alt(dig(settings_data(), "env"), {})
    return env if isinstance(env, dict) else {}


def key_in_settings(credential=False):
    """True when the env of settings.json holds a gateway token, or with CREDENTIAL what a gateway knows its key by.
    settings.json may be missing or empty."""
    entries = key_set(settings_env())
    return filled(key_credential(entries) if credential else key_token(entries))


def key_group():
    """The group whose accounts the key in the env of settings.json belongs to: the group the machine is on, own for a
    long-lived token, which only own keeps. Each group keeps a key once, so the same key can be an account of both, and
    the one of this group is the key in use."""
    entries = key_set(settings_env())
    if entries.get("CLAUDE_CODE_OAUTH_TOKEN") is not None and entries.get("ANTHROPIC_AUTH_TOKEN") is None \
            and entries.get("ANTHROPIC_API_KEY") is None:
        return "own"
    return ACTIVE_GROUP


def live_key(group=None):
    """The key account of GROUP, key_group's by default, whose gateway entries are those in the env of settings.json, as
    (STATUS, FILE). A key is known by its credential, then by its URL, then by the rest, within the entries its group
    owns, so entries changed by hand still name it, see save_live_key. STATUS is 0 with the file of that key, 1 when no
    key is there, 2 when the token there is kept by no account of the group, or by several that can't be told apart.
    Headers without a token are 1: claude takes no key from them before the login, and a proxy in front of claude.ai may
    want headers too. Tokens are compared here, never printed."""
    if not key_in_settings(credential=True):
        return 1, None
    group = group or key_group()
    env = settings_env()
    best, found = 0, []
    for file in accounts():
        data = load_or_none(file)
        if dig(data, "kind") != "key" or group_of(file) != group:
            continue
        # Within the entries its group owns: the model names in the env aren't those of a key of proxy, unless add or
        # set gave it some.
        owned = owned_env(group, file)
        key, live = owned_set(dig(data, "env"), owned), owned_set(env, owned)
        if key_credential(key) != key_credential(live):
            continue
        score = 3 if key == live else 2 if key.get("ANTHROPIC_BASE_URL") == live.get("ANTHROPIC_BASE_URL") else 1
        if score > best:
            best, found = score, [file]
        elif score == best:
            found.append(file)
    if len(found) == 1:
        return 0, found[0]
    return (2, None) if key_in_settings() else (1, None)


def save_live_key():
    """Gateway entries changed by hand in settings.json belong to the active key, as a rotated login belongs to its
    account, so they're saved to it before anything replaces them: those its group owns, so a key of proxy never takes
    the model names another program wrote."""
    status, file = live_key()
    if status:
        return
    data = load(file)
    owned = owned_env(group_of(file), file)
    live = owned_set(settings_env(), owned)
    if owned_set(dig(data, "env"), owned) != live:
        data["env"] = live
        save(file, data)


def keep_unkept_key(quiet=False):
    """A gateway token in settings.json that no account keeps would be lost by a switch, which would refuse, and the
    hook and the watch, finding no active account, would leave the machine on it however spent: another program writes
    one there, the key of a gateway it keeps for instance. So it's kept as key import keeps it, under the host of its
    gateway, else its kind, with a number when that name is taken. A host no name can be, one that starts with - or
    holds a control character, which no number would mend, gives way to the kind too. A token several accounts keep is
    not this case. It goes in the group the machine is on, as key_group says, with the entries that group owns, also
    when the other group keeps the same key: each group keeps it as an account of its own. KEPT is the file it kept.
    With QUIET it says nothing."""
    global KEPT
    KEPT = None
    if not key_in_settings():
        return
    group = key_group()
    live = key_set(settings_env())
    credential = key_credential(live)
    if any(is_key(file) and group_of(file) == group
           and key_credential(key_set(dig(load_or_none(file), "env"))) == credential for file in accounts()):
        return
    url = live.get("ANTHROPIC_BASE_URL")
    host = url if isinstance(url, str) else ""
    for pattern in (r"^[A-Za-z][A-Za-z0-9+.-]*://", r"[/?#].*$", r"^.*@", r":[0-9]*$"):
        host = re.sub(pattern, "", host)
    if host.startswith("-") or not all(ord(char) > 32 and not 127 <= ord(char) <= 159 for char in host):
        host = ""
    base = host or ("gateway key" if filled(live.get("ANTHROPIC_AUTH_TOKEN"))
                    else "API key" if filled(live.get("ANTHROPIC_API_KEY")) else "long-lived token")
    name = free_key_name(base)
    file = key_file(name)
    make_store()
    save(file, token_dated({"kind": "key", "name": name, "id": new_id(), **({} if group == "own" else {"group": group}),
                            "env": owned_set(settings_env(), owned_env(group))}))
    KEPT = file
    if not quiet:
        warn(f"~/.claude/settings.json held a {key_noun(file)} no account kept: it is kept as {name}. Rename it with: "
             f"claude-switch rename {quote(name)} NEW_NAME")


def active_file():
    """The account the next session starts on: a gateway key before the claude.ai login, as claude chooses, the account
    whose sign-in ended there too, and None when that key is kept by no account. The login is a claude.ai account's or a
    long-lived token's."""
    status, file = live_key()
    if status == 0:
        return file
    return (live_file() or live_token() or ended_file()) if status == 1 else None


def require_kept_key():
    """A switch replaces the gateway entries of settings.json, so a token no account keeps is kept first, also when it
    came while the prompt waited, see keep_unkept_key, and so is a long-lived token Claude Code is signed in with, see
    keep_live_token. When several accounts keep the token there and none has all of its entries, entries changed there
    by hand belong to none, so the switch stops rather than lose them."""
    keep_unkept_key()
    keep_live_token()
    if live_key()[0] == 2:
        die("~/.claude/settings.json holds a gateway key several accounts keep, which a switch can't tell apart, "
            "nothing changed. Delete the one you don't use: claude-switch delete NAME")


def real_path(path):
    """The file PATH stands for: the one behind a symbolic link, a dotfiles manager's, or a folder shared with another
    user as a dev container shares ~/.claude and ~/.claude.json. A rename over the link would put a copy of its own in
    its place, and leave the file it stands for as it was."""
    return pathlib.Path(os.path.realpath(path))


def settings_target():
    """settings.json itself, behind the symbolic link a dotfiles manager may keep in its place."""
    return real_path(SETTINGS)


def put_in_place(new, target):
    """Puts NEW, written beside TARGET, in place of TARGET in one rename, so a running session never reads half a file,
    with the mode, owner and group TARGET had: a group that shares it keeps it. A file this user can't give that owner
    becomes its own, as claude's own writes make it, with that group when this user is in it. Windows has none of them:
    the file keeps the ACL of its folder."""
    if not WINDOWS and os.path.exists(target):
        status = os.stat(target)
        with contextlib.suppress(OSError):
            os.chmod(new, stat.S_IMODE(status.st_mode))
        try:
            os.chown(new, status.st_uid, status.st_gid)
        except OSError:
            with contextlib.suppress(OSError):
                os.chown(new, -1, status.st_gid)
    replace(new, target)


def folder_writable(folder):
    """True when this user can make a file in FOLDER. Windows ignores the read-only attribute of a folder, and an ACL
    that denies writing shows only when a file is made, so one is made there and removed. Not with tempfile: it takes
    the access denied of Windows for a name already used and tries other names without end."""
    if not WINDOWS:
        return os.access(folder, os.W_OK)
    for _ in range(3):
        probe = pathlib.Path(folder) / f".claude-switch.{os.getpid()}.{os.urandom(6).hex()}"
        try:
            os.close(os.open(probe, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            continue
        except OSError:
            return False
        with contextlib.suppress(OSError):
            os.remove(probe)
        return True
    return False


def require_writable_settings():
    """Stops a switch before anything changes when settings.json can't be written aside, in a read-only store a dotfiles
    manager links it to for instance. Windows can't rename a file over one marked read-only either."""
    target = settings_target()
    if not folder_writable(target.parent):
        die(f"~/.claude/settings.json is {target}, in a folder this user can't write, nothing changed.")
    if WINDOWS and target.is_file() and not os.access(target, os.W_OK):
        die(f"~/.claude/settings.json is {target}, which is read-only, nothing changed. Clear that with: "
            f"attrib -r {quote(str(target))}")


def kept_owner(target, path):
    """Gives PATH the mode, owner and group of TARGET, False when this user can't. Windows has none of them: a file
    renamed into place keeps the ACL it was made with, which is its folder's, as .claude.json gets at a switch."""
    if WINDOWS:
        return True
    status = target.stat()
    try:
        os.chmod(path, stat.S_IMODE(status.st_mode))
        os.chown(path, status.st_uid, status.st_gid)
    except OSError:
        return False
    return True


def settings_to_change():
    """settings.json as a switch or auto finds it, once this user may write it there: {} when it's missing or empty,
    None when it can't be read as JSON."""
    require_writable_settings()
    target = settings_target()
    try:
        return load(target) if target.is_file() and target.stat().st_size > 0 else {}
    except (OSError, ValueError):
        return None


def settings_free():
    """True when settings.json can be changed without a word: missing, or one this user can write that is a JSON object.
    What claude-switch writes there beside a switch leaves any other as it is."""
    target = settings_target()
    if not folder_writable(target.parent) or (WINDOWS and target.is_file() and not os.access(target, os.W_OK)):
        return False
    return settings_data() is not None


def write_settings(settings):
    """SETTINGS in settings.json, the rest of what was read there kept. It's written aside and renamed, since running
    sessions read it at any moment, with the mode, owner and group it had."""
    target = settings_target()
    aside = pathlib.Path(f"{target}.switch")
    WRITING[:] = [aside]
    write_private(aside, dumps(settings))
    if not target.exists() or kept_owner(target, aside):
        replace(aside, target)
    else:
        # An owner or a group this user can't give a file of its own: written in place, which keeps them.
        with open(target, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(aside.read_text(encoding="utf-8"))
        aside.unlink(missing_ok=True)
    WRITING.clear()


def dialog_off():
    """Claude Code 2.1.339 and later ask "This session belongs to another account" in a session that goes on after a
    switch between a key and a claude.ai account too, and keep no "don't ask again" for a key, so account_moves can't
    spare it. CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG in the env of settings.json turns the question off in the sessions
    that start after it. So while a key is among the accounts, a switch and a key kept set it to 1 there, unless it's
    set already, in settings.json or in the environment claude-switch runs in, whatever its value: the user's own
    stays. A settings.json this user can't write, or that isn't JSON, is left as it is."""
    if "CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG" in os.environ or not any(is_key(path) for path in accounts()) \
            or not settings_free():
        return
    settings = settings_data()
    env = alt(settings.get("env"), {})
    if not isinstance(env, dict) or "CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG" in env:
        return
    settings["env"] = {**env, "CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG": "1"}
    write_settings(settings)


def approve_api_key(file):
    """Claude Code takes an ANTHROPIC_API_KEY in an interactive session only once the key is approved: the question it
    asks at the start of a session, and Use custom API key in /config, keep the last 20 characters of the key in
    customApiKeyResponses of ~/.claude.json. A session a switch brings a key to was never asked about it: it goes on
    without a credential, "Not logged in". A switch to the key is the choice of it, so the key is approved, and taken
    out of the keys refused there, as the toggle does. Written under the locks of claude, aside and renamed."""
    token = key_set(dig(load(file), "env")).get("ANTHROPIC_API_KEY")
    if not isinstance(token, str) or not token:
        return
    key = token[-20:]

    def listed(value):
        return value if isinstance(value, list) else []

    def answers_of(config):
        answers = config.get("customApiKeyResponses") if isinstance(config, dict) else None
        return answers if isinstance(answers, dict) else {}

    answers = answers_of(load_or_none(CONFIG))
    if key in listed(answers.get("approved")) and key not in listed(answers.get("rejected")):
        return
    lock_live()
    target = real_path(CONFIG)
    if not target.exists():
        write_private(target, "{}\n")
    config = load_or_none(target)
    if not isinstance(config, dict):
        die("~/.claude.json can't be read as JSON, nothing changed.")
    answers = answers_of(config)
    config["customApiKeyResponses"] = {
        **answers,
        "approved": [item for item in listed(answers.get("approved")) if item != key] + [key],
        "rejected": [item for item in listed(answers.get("rejected")) if item != key]}
    aside = pathlib.Path(f"{target}.switch")
    WRITING[:] = [aside]
    write_private(aside, dumps(config))
    put_in_place(aside, target)
    WRITING.clear()
    release_locks()


def set_key_env(file=None, models_file=None, emptied_too=()):
    """Puts the entries of the key account FILE in the env of settings.json in place of the gateway entries there, or
    only empties those without FILE: an entry taken out stays as "", which claude takes as unset, so running sessions
    leave it too. The rest of the file stays, and a missing or empty one is taken as {}. The token never goes on a
    command line. A session keeps the ANTHROPIC_MODEL it started on, which is said. The values you had of those entries
    before the machine went to a key, a model name set by hand for instance, are kept in OWN_ENV then, and put back once
    no key is in use again: one you didn't have stays "". They come back once: a key that comes some other way later
    never brings back values older than yours. MODELS_FILE is the account a switch to a login goes to, for the models
    the login runs on, see apply_models. EMPTIED_TOO names more entries to empty, those set just took from the key in
    use."""
    global KEY_MOVED
    # What the group the machine leaves owns goes, the key it's on telling which, and what the group it goes to owns:
    # own owns every gateway entry, proxy its credential, URL and headers, and the model names add or set gave one of
    # its keys.
    live = live_key()[1]
    source = group_of(live) if live is not None else ACTIVE_GROUP
    to = group_of(file) if file is not None else "own"
    emptied = set(KEY_ENV if "own" in (source, to) else owned_env("proxy", *group_files("proxy"))) | set(emptied_too)
    settings = settings_to_change()
    current = alt(dig(settings, "env"), {}) if isinstance(settings, dict) else None
    if not isinstance(current, dict):
        die("~/.claude/settings.json can't be read as JSON, nothing changed.")
    # The model new sessions started on before, for the sessions that sent nothing yet, see follow_model.
    before = settings.get("model") if isinstance(settings.get("model"), str) else ""
    going = {key: value for key, value in key_set(current).items() if key in emptied}
    # Of the entries that go: a model name another program writes stays, and changes nothing.
    model = going.get("ANTHROPIC_MODEL")
    if file is not None:
        account = owned_set(dig(load(file), "env"), owned_env(to, file))
    else:
        # Without a key, the values you had come back, when the machine left them for a key.
        account = key_set(dig(load_or_none(OWN_ENV), "env"))
    # The model names of the gateway left that the account switched to doesn't share, as a conversation sends them:
    # without the [1m] that only asks for the longer context.
    new = account
    gone = sorted({re.sub(r"\[1m\]$", "", value) for name, value in going.items()
                   if name.endswith("MODEL") and isinstance(value, str) and new.get(name) != value})
    env = {key: "" if key in emptied else value for key, value in current.items()}
    env.update(account)
    if env:
        settings["env"] = env
    else:
        settings.pop("env", None)
    if file is not None:
        # Approved before it is in settings.json, so no running session meets the key unapproved.
        approve_api_key(file)
        # From no key to a key: the values you have of the entries that go are kept until no key is in use again. A
        # token there is a key in use, even one whose new token is in its file already, as key renew writes it.
        if not filled(key_token(key_set(current))):
            make_store()
            save(OWN_ENV, {"env": going})
    write_settings(settings)
    KEY_MOVED = True
    if file is None:
        # Back once: a key that comes some other way later never brings back values older than yours then.
        OWN_ENV.unlink(missing_ok=True)
    # On a login, claude-switch remote moves such a session to the login's model (follow_model).
    if file is not None and model and model != account.get("ANTHROPIC_MODEL"):
        warn(f"A running session that started on the model {model} keeps it: /model in it picks another.")
    # claude --resume and --continue bring back the model of the conversation, not the one of the account now.
    if gone:
        warn(f"A conversation resumed with claude --resume or --continue keeps the model it used, {', '.join(gone)}: "
             "/model in it picks another.")
    # On the claude.ai login again: the model and the rows of /model that login runs on, then the model new sessions
    # start on follows it.
    if file is None:
        apply_models(models_file or live_file() or live_token())
        follow_model(before)


def login_model(model):
    """The model a claude.ai login serves in place of MODEL, a model name of a gateway: the alias of its family, the
    first of opus, fable, sonnet and haiku its name holds, or "" when its name holds none. The [1m] that asks for the
    longer context stays where Claude Code has it, opus[1m] and sonnet[1m]. None for an alias of Claude Code or a
    claude- model of Anthropic's, which a claude.ai login serves as it is."""
    name = model[:-len("[1m]")] if model.endswith("[1m]") else model
    if name in ("default", "best", "opusplan", "opus", "fable", "sonnet", "haiku") or name.startswith("claude-"):
        return None
    family = next((family for family in ("opus", "fable", "sonnet", "haiku") if family in name.lower()), "")
    return f"{family}[1m]" if family in ("opus", "sonnet") and name != model else family


def model_now():
    """The model of settings.json, the one new sessions start on, "" without one or when it can't be read."""
    model = dig(settings_data(), "model")
    return model if isinstance(model, str) else ""


def follow_model(before=None):
    """The model of settings.json, the one new sessions start on, once the machine is on a claude.ai login or a
    long-lived token: a model name only a gateway serves, the one /model picked there for instance, becomes the model
    of the same family the login serves (login_model), or goes when its name tells no family, for the account's
    default. The rest of settings.json stays, and a settings.json this user can't write or that isn't JSON too. The
    running sessions follow at their prompt (model_follow). BEFORE is the model settings.json had before the switch, the
    one of a session that sent nothing yet, the model there now without it."""
    model = model_now()
    settings = settings_data()
    new = login_model(model) if model and settings_free() else None
    if new:
        settings["model"] = new
        write_settings(settings)
        warn(f"New sessions start on {new}, the claude.ai model of the gateway's {model}.")
    elif new is not None:
        del settings["model"]
        write_settings(settings)
        warn(f"New sessions start on the account's default model, as the gateway's {model} names no family of Claude.")
    model_follow(model if before is None else before, moved=True)


def model_follow(before, moved=False):
    """A running session keeps its model whatever settings.json says (Claude Code 2.1.345), and keeps it through a
    switch: claude-switch remote moves each one whose model the account takes under another name to that name, at its
    prompt, by /model (usage.py remote restore), and leaves one whose model the account doesn't serve, which stops at
    its next request. BEFORE is the model of settings.json before the switch, the one of a session that sent nothing
    yet. The account is the gateway key the machine went to, none for an account of Anthropic's. With MOVED, once the
    account changed, from LEFT_ACCOUNT, each session a limit of the one left stopped carries on, on a long-lived token
    and a key too, where no Remote Control comes back, once it asks the account the machine went to."""
    global MODEL_FOLLOWED
    MODEL_FOLLOWED = True
    if DRY:
        return
    account = active_file()
    options = [f"--model={before}"]
    if account is not None and is_gateway(account):
        options.append(f"--account={account}")
    if moved:
        options += ["--moved", f"--from={asks_from()}"]
        if LEFT_ACCOUNT is not None:
            options.append(f"--left={LEFT_ACCOUNT}")
    if usage_helper("remote", "save", *options)[0] == 0:
        remote_follow()


def is_gateway(file):
    """True when FILE is a gateway key: a key with the URL of a gateway rather than of the Anthropic API, not a
    long-lived token."""
    data = load_or_none(file)
    env = dig(data, "env")
    if dig(data, "kind") != "key" or not isinstance(env, dict) or token_data(data):
        return False
    url = env.get("ANTHROPIC_BASE_URL")
    host = url if isinstance(url, str) else ""
    for pattern in (r"^[A-Za-z][A-Za-z0-9+.-]*://", r"[/?#].*$", r"^.*@", r":[0-9]*$"):
        host = re.sub(pattern, "", host)
    host = host.lower()
    return host not in ("", "api.anthropic.com") and not host.endswith(".anthropic.com")


def models_in(data):
    """The model and the modelPicker of DATA, a settings.json or what claude-switch keeps of one, each None when it has
    none."""
    return {key: alt(dig(data, key), None) for key in ("model", "modelPicker")}


def settings_models():
    """The model and the modelPicker of settings.json, the model new sessions start on and the rows /model lists."""
    return models_in(settings_data())


def own_models():
    """Your own model and modelPicker, as settings_models gives them: those MODEL_ASIDE keeps while claude-switch has
    others in settings.json, else those settings.json holds, or those a program gave (OWN_VALUES) where settings.json
    still holds what it did then."""
    aside = load_or_none(MODEL_ASIDE)
    if isinstance(aside, dict):
        return models_in(aside)
    return given_models(load_or_none(OWN_VALUES), settings_models())


def given_models(given, now):
    """NOW, the models of settings.json, each in place of which stands the value a program gave in GIVEN, see
    OWN_VALUES, while settings.json holds what it did then."""
    found = dict(now)
    for key, value in now.items():
        entry = dig(given, key)
        if isinstance(entry, dict) and entry.get("seen") == value:
            found[key] = entry.get("value")
    return found


def write_models(model, picker):
    """Writes MODEL and PICKER as the model and the modelPicker of settings.json, each a value, None for none, or OWN
    for yours. Yours are kept aside in MODEL_ASIDE the first time they make way, and come back, the copy gone, once both
    are yours again. MODEL_WRITTEN keeps what was written, which tells a /model made since, see save_live_model. A
    settings.json this user can't write, or that isn't JSON, is left as it is. A running session lists the rows of a
    modelPicker written or taken out at once, and starts no other model: Claude Code 2.1.347."""
    global MODEL_BEFORE, MODEL_CHANGED
    if not settings_free():
        return
    own, current = own_models(), settings_models()
    new = {"model": own["model"] if model is OWN else model,
           "modelPicker": own["modelPicker"] if picker is OWN else picker}
    if new != current:
        if not MODEL_CHANGED and new["model"] != current["model"]:
            MODEL_CHANGED = True
            MODEL_BEFORE = current["model"] if isinstance(current["model"], str) else ""
        settings = settings_data()
        for key, value in new.items():
            if value is None:
                settings.pop(key, None)
            else:
                settings[key] = value
        write_settings(settings)
    make_store()
    if new == own:
        MODEL_ASIDE.unlink(missing_ok=True)
        MODEL_WRITTEN.unlink(missing_ok=True)
    else:
        if not MODEL_ASIDE.is_file():
            save(MODEL_ASIDE, own)
        save(MODEL_WRITTEN, new)
    # The values a program gave are in settings.json or kept aside now.
    OWN_VALUES.unlink(missing_ok=True)


def apply_models(file, keep_model=False):
    """The model and the rows of the /model picker the machine runs on FILE, which go in settings.json, at a switch by
    hand and by rotation alike: the default model of the account, a gateway key's or the one set on any other account,
    else yours. It is the model a session opened there starts with, nothing else (Lucas, 2026-12-17). With KEEP_MODEL,
    the model settings.json has. The rows of a gateway key's picker, or none, else yours."""
    data = load_or_none(file) if file is not None else None
    if not isinstance(data, dict):
        return
    if is_gateway(file):
        model, picker = alt(dig(data, "env", "ANTHROPIC_DEFAULT_MODEL"), ""), alt(data.get("model_picker"), None)
    else:
        model, picker = alt(data.get("default_model"), ""), OWN
    write_models(settings_models()["model"] if keep_model else model or OWN, picker)


def save_live_model():
    """A model or rows of the picker changed in settings.json since claude-switch wrote them, by /model for instance,
    are kept before anything replaces them: on a gateway key they become its default model and its rows of the picker,
    which go with it from then on; on any other account they are yours, but a model picked on one with a default of its
    own, which becomes that default. Before every command, as save_live_key."""
    if not MODEL_WRITTEN.is_file():
        return
    written = load_or_none(MODEL_WRITTEN)
    if not isinstance(written, dict):
        MODEL_WRITTEN.unlink(missing_ok=True)
        return
    written, current = models_in(written), settings_models()
    if current == written:
        return
    picked = current["model"] != written["model"]
    key = live_key()[1]
    if key is not None and is_gateway(key):
        data = load(key)
        if picked:
            env = data["env"]
            if current["model"] is None:
                env.pop("ANTHROPIC_DEFAULT_MODEL", None)
            else:
                env["ANTHROPIC_DEFAULT_MODEL"] = current["model"]
        if current["modelPicker"] != written["modelPicker"]:
            if current["modelPicker"] is None:
                data.pop("model_picker", None)
            else:
                data["model_picker"] = current["modelPicker"]
        save(key, data)
        # The default model of the key in use is in settings.json too, which save_live_key would bring back.
        if picked:
            settings = settings_data()
            settings["env"] = {**settings_env(), "ANTHROPIC_DEFAULT_MODEL": current["model"] or ""}
            write_settings(settings)
    else:
        account = active_file()
        default = dig(load_or_none(account), "default_model") if account is not None else None
        if picked and isinstance(default, str) and default:
            data = load(account)
            if current["model"] is None:
                data.pop("default_model", None)
            else:
                data["default_model"] = current["model"]
            save(account, data)
            written["model"] = current["model"]
        aside = load_or_none(MODEL_ASIDE)
        if isinstance(aside, dict):
            save(MODEL_ASIDE, {**aside, **{name: value for name, value in current.items() if value != written[name]}})
    save(MODEL_WRITTEN, current)


def switch_to_key(file, account, previous=None):
    global CHANGED
    require_kept_key()
    if live_key()[1] == file:
        # A key put in settings.json some other way may never have been approved.
        approve_api_key(file)
        apply_models(file)
        print(f"Already on {account.label}.")
        landed(file, previous)
        return
    # The model new sessions started on before, for the sessions that sent nothing yet.
    before = model_now()
    set_key_env(file)
    apply_models(file)
    # Each running session keeps its model, under the name the key gives it, and one a limit stopped carries on.
    model_follow(before, moved=True)
    CHANGED = True
    landed(file, previous)
    note_switch()
    dialog_off()
    warn_environment(file)
    remind_overrides(file)
    print(f"Switched to {account.label}, a gateway key. claude.ai in Chrome and Claude Desktop stay on their account.")


def say_switched(file, account):
    """What a switch to the login FILE says once it's done."""
    if is_token(file):
        print(f"Switched to {account.label}, a long-lived token. Remote Control doesn't run on one, and claude.ai in "
              "Chrome and\nClaude Desktop stay on their account.")
    else:
        print(f"Switched to {account.label}.")


def write_text(path, text):
    """TEXT in PATH, written aside first and renamed after, so a run that reads it never finds it half written."""
    temporary = pathlib.Path(f"{path}.{os.getpid()}.tmp")
    write_private(temporary, text)
    replace(temporary, path)


def asks_from():
    """From when the running sessions ask the account this run switched to, in milliseconds: at once on a login, which
    they read at each request, and once they took in settings.json where a key came or went, see TAKE_IN_MS."""
    return now_ms() + (TAKE_IN_MS if KEY_MOVED else 0)


def note_switch():
    """From when the sessions ask the account of this switch, for automatic switching: one that failed on a request from
    before only has to send it again."""
    if any_auto():
        write_text(SWITCHED, f"{asks_from()}\n")


def wait_taken_in():
    """Waits until the sessions ask the account of the last switch. A clock set back since leaves that moment far
    ahead."""
    time.sleep(max(0, min(switched_at() - now_ms(), TAKE_IN_MS)) / 1000)


def key_usage():
    fail("usage", "Usage: claude-switch key import NAME, key add NAME [--switch] [--token] [--like KEY] [--api-key] "
         "[--base-url URL] [--env VAR=VALUE]... [--backup-of ACCOUNT], key renew NAME or key remove NAME")


def read_token(label, what="Gateway key"):
    """A token asked on the terminal, where it shows as it's typed or pasted, so a paste can be checked, or read from
    the standard input. WHAT is what it asks for. The store is unlocked while someone types it. Windows PowerShell can
    put a BOM before what it pipes, which is no part of a token."""
    unlock_store()
    token = ""
    try:
        # Under --json nothing is asked: the token is a line of the standard input, whatever it is.
        if not JSON and sys.stdin is not None and sys.stdin.isatty():
            token = input(f"{what} for {label}: ")
        elif sys.stdin is not None:
            token = sys.stdin.buffer.readline().decode("utf-8-sig", errors="replace")
    except EOFError:
        pass
    except KeyboardInterrupt:
        sys.exit(143)
    lock_store()
    token = token.strip()
    if not token:
        fail("invalid", "No key given, nothing changed.")
    return token


def key_twin(data, replaced=None):
    """The key account of the group of DATA with the same gateway entries, other than REPLACED: no switch could tell
    them apart. The other group keeps the same key as an account of its own."""
    entries = key_set(dig(data, "env"))
    group = alt(dig(data, "group"), "own")
    for other in accounts():
        found = load_or_none(other)
        if other != replaced and dig(found, "kind") == "key" and alt(dig(found, "group"), "own") == group \
                and key_set(dig(found, "env")) == entries:
            return other
    return None


def store_key(file, data):
    """Puts DATA in the key account FILE, unless another account of its group is the same key."""
    global CHANGED, ERROR_ACCOUNT
    twin = key_twin(data, file)
    if twin is not None:
        ERROR_ACCOUNT = alt(dig(load_or_none(twin), "id"), "")
        fail("exists", f"The same gateway key is already kept as {read_account(twin).label}, nothing changed.")
    make_store()
    save(file, data)
    CHANGED = True


def key_file(name):
    return STORE / ("key_" + re.sub(r"[^\w@.-]", "_", name) + ".json")


def key_new(action, name, options):
    """Keeps a gateway key as the account NAME: the one in settings.json (import), or a token asked on the terminal or
    read from the standard input (add)."""
    global ERROR_ACCOUNT
    problem = name_problem(name)
    if problem is not None:
        refuse_name(problem)
    file = key_file(name)
    if file.exists():
        fail("exists", f"Another account is kept as {file.name}, choose another name.")
    switch = False
    if action == "import":
        if options:
            key_usage()
        if not key_in_settings(credential=True):
            fail("not-found", "The env of ~/.claude/settings.json holds no gateway key.")
        # Kept in own, so refused only where own keeps it.
        status, held = live_key("own")
        if status == 0:
            ERROR_ACCOUNT = alt(dig(load_or_none(held), "id"), "")
            fail("exists", f"The gateway key in ~/.claude/settings.json is already kept as {read_account(held).label}.")
        data = token_dated({"kind": "key", "name": name, "id": new_id(), "env": key_set(settings_env())})
    elif action == "add":
        like = like_name = backup = backup_name = None
        base, api, oauth, extra = "", False, False, []
        while options:
            if options[0] == "--api-key":
                api = True
                options = options[1:]
                continue
            if options[0] == "--switch":
                switch = True
                options = options[1:]
                continue
            if options[0] == "--token":
                oauth = True
                options = options[1:]
                continue
            if len(options) < 2:
                key_usage()
            option, value = options[:2]
            if option == "--like":
                like, like_name = require_account(value), value
                if not is_key(like):
                    fail("invalid", f"{value} is a claude.ai account, --like takes a gateway key.")
                if is_token(like):
                    fail("invalid", f"{value} is a long-lived token, --like takes a gateway key.")
            elif option == "--base-url":
                base = value
            elif option == "--env":
                var, equals, setting = value.partition("=")
                if not equals or not setting:
                    fail("usage", "--env takes VAR=VALUE.")
                if var in ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY"):
                    fail("usage", "The token is asked, never given on the command line.")
                if var not in KEY_ENV:
                    fail("invalid", f"{var} is not an entry of a gateway key: {', '.join(KEY_ENV)}")
                extra.append((var, setting))
            elif option == "--backup-of":
                backup, backup_name = require_account(value), value
                if is_key(backup):
                    fail("invalid", f"{value} is no claude.ai account: a long-lived token backs up the sign-in of its "
                         "subscription.")
            else:
                key_usage()
            options = options[2:]
        backup_label = read_account(backup).label if backup is not None else ""
        token = read_token(name, "Long-lived token" if oauth else "Gateway key")
        # The store was unlocked while the token was typed.
        problem = name_problem(name)
        if problem is not None:
            refuse_name(problem)
        if file.exists():
            fail("exists", f"Another account is kept as {file.name}, choose another name.")
        if like is not None and not like.is_file():
            fail("not-found", f"{like_name} is gone, nothing changed.")
        if backup is not None and not backup.is_file():
            fail("not-found", f"{backup_name} is gone, nothing changed.")
        backed = alt(dig(load(backup), "id"), "") if backup is not None else ""
        if oauth or token.startswith(TOKEN_PREFIX):
            # A long-lived token is the login of a claude.ai subscription, which claude sends to the Anthropic API
            # alone, with no model name of a gateway.
            if like is not None or base or api or extra:
                fail("invalid", "A long-lived token goes to the Anthropic API as it is: --like, --base-url, --api-key "
                     "and --env don't go with it. Nothing changed.")
            data = token_dated({"kind": "key", "name": name, "id": new_id(),
                                **({"backup_of": backed} if backed else {}), "env": {"CLAUDE_CODE_OAUTH_TOKEN": token}})
        else:
            if backup is not None:
                fail("invalid", "Only a long-lived token backs up a claude.ai account.")
            like_env = key_set(dig(load(like), "env")) if like is not None else {}
            # The token goes in the variable of the key it is like: a gateway that wants x-api-key refuses a bearer
            # token.
            var = ("ANTHROPIC_API_KEY" if api or (like_env.get("ANTHROPIC_API_KEY") is not None
                                                  and like_env.get("ANTHROPIC_AUTH_TOKEN") is None)
                   else "ANTHROPIC_AUTH_TOKEN")
            env = {key: value for key, value in like_env.items()
                   if key not in ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY")}
            if base:
                env["ANTHROPIC_BASE_URL"] = base
            env[var] = token
            env.update(extra)
            data = {"kind": "key", "name": name, "id": new_id(), "env": env}
    else:
        key_usage()
    store_key(file, data)
    if action == "add" and backup is not None:
        check_backup_owner(file, backup, drop=True)
    comes_last(file)
    dialog_off()
    after_adding(file, switch, f"Kept the {key_noun(file)} {name}"
                 f"{f', the backup of {backup_label}' if action == 'add' and backup is not None else ''}.", new=True)


def key_renew(who):
    """A new token for the gateway key WHO, in the variable its token is in. Its URL and model names stay, and
    settings.json takes the new token too when it is the active key. A long-lived token gets a new one the same way, and
    .credentials.json takes it when Claude Code is signed in with that token."""
    file = require_account(who)
    if not is_key(file):
        fail("invalid", f"{who} is a claude.ai account, renew it with: claude-switch login {quote(who)}")
    account = read_account(file)
    if not filled(key_token(key_set(dig(account.data, "env")))):
        fail("unsupported", f"{account.label} has no token, its key is in its headers. Keep new headers with: "
             "claude-switch key import NAME")
    oauth = is_token(file)
    token = read_token(account.label, "Long-lived token" if oauth else "Gateway key")
    # The store was unlocked while the token was typed.
    if not file.is_file():
        fail("not-found", f"{account.label} is gone, nothing changed.")
    if not oauth and token.startswith(TOKEN_PREFIX):
        fail("invalid", f"That is a long-lived token, and {account.label} is a gateway key, nothing changed. Keep the "
             "token as an account of its own: claude-switch key add NAME")
    active = live_key()[1] == file
    login = live_token() == file
    data = load(file)
    env = data.get("env") if isinstance(data.get("env"), dict) else {}
    entries = key_set(env)
    env["ANTHROPIC_AUTH_TOKEN" if entries.get("ANTHROPIC_AUTH_TOKEN") is not None
        else "ANTHROPIC_API_KEY" if entries.get("ANTHROPIC_API_KEY") is not None else "CLAUDE_CODE_OAUTH_TOKEN"] = token
    data["env"] = env
    store_key(file, token_dated(data))
    forget_refusal(file)
    # A token the API refused at its last reading is known by that reading: the new one starts without it.
    if oauth:
        forget_reading(file)
    if login:
        lock_live()
        apply_account(file)
        release_locks()
    if active:
        set_key_env(file)
    if active or login:
        print(f"Renewed {account.label}. Running sessions take the new token at their next request.")
    else:
        print(f"Renewed the {key_noun(file)} {account.label}.")


def key_remove(who):
    """Forgets the gateway key WHO. The active key is emptied in settings.json first, as on a switch to the claude.ai
    login. A long-lived token Claude Code is signed in with stays: the next run would keep it again."""
    global CHANGED
    file = require_account(who)
    if not is_key(file):
        fail("invalid", f"{who} is a claude.ai account. To forget it: claude-switch delete {quote(who)}")
    account = read_account(file)
    if file == live_token():
        fail("active", f"{account.label} is the account Claude Code is on: switch to another one before you remove it.")
    noun = key_noun(file)
    CHANGED = True
    if forget_key(file):
        print(f"Removed the {noun} {account.label}, and emptied its entries in ~/.claude/settings.json.")
    else:
        print(f"Removed the {noun} {account.label}.")


def forget_key(file):
    """Removes the key account FILE, True when it was the active key, whose entries go out of settings.json first."""
    active = live_key()[1] == file
    if active:
        set_key_env()
    file.unlink(missing_ok=True)
    return active


def delete_account(file):
    """Deletes the account FILE with what automatic switching read of it and a hold on it: a gateway key as key remove
    does, a claude.ai account with its saved sessions of claude.ai in Chrome and of Desktop, unless another account kept
    here is the same login in another organization. The login in ~/.claude can't go, even under an active key: the next
    run would keep it again."""
    global CHANGED
    account = read_account(file)
    group = group_of(file)
    in_use = f"{account.label} is the account Claude Code is on: switch to another one before you delete it."
    # Another program never deletes the account the machine is on: it switches away first, as its group needs. One whose
    # sign-in ended is no login the machine could be on.
    if JSON and file == active_file() and file != ended_file():
        fail("active", in_use)
    if is_key(file):
        # A long-lived token Claude Code is signed in with: the next run would keep it again.
        if file == live_token():
            fail("active", in_use)
        emptied = forget_key(file)
    else:
        if file == live_file():
            fail("active", in_use)
        emptied = False
        file.unlink(missing_ok=True)
        uuid = dig(account.data, "oauthAccount", "accountUuid")
        # An account file that can't be read may be the same login: its saved sessions stay then.
        kept = [load_or_none(other) for other in accounts()]
        if isinstance(uuid, str) and UUID.fullmatch(uuid) \
                and not any(not isinstance(data, dict) or dig(data, "oauthAccount", "accountUuid") == uuid
                            for data in kept):
            for path in (WEB_SAVED / f"{uuid}.json", DESKTOP_SAVED / f"{uuid}.json"):
                path.unlink(missing_ok=True)
            for suffix in (".web", ".web.tmp", ".web.old"):
                shutil.rmtree(DESKTOP_SAVED / f"{uuid}{suffix}", ignore_errors=True)
    for suffix in (".json", ".refused.json"):
        (STORE / ".usage" / f"{file.stem}{suffix}").unlink(missing_ok=True)
    CHANGED = True
    # Out of an order of your own too, where the same account added again later comes last as any new one, a hold on
    # it and the account group use goes back to.
    forget_in_group(group, file.name)
    print(f"Deleted {account.label}, and emptied its entries in ~/.claude/settings.json." if emptied
          else f"Deleted {account.label}.")


def cmd_backup(arguments):
    """Keeps the long-lived token NAME as the backup of the claude.ai account ACCOUNT, the login of the same
    subscription: automatic switching ranks it right after ACCOUNT and goes to it when the sign-in of ACCOUNT ends, and
    a limit one of them meets holds for both, see usage.py. The token's file names ACCOUNT by its id, which stays across
    renames. --none ends it. The file is written only when that changes something, which a call that changes nothing
    says so, with --json. NAME (--of ACCOUNT | --none)"""
    global ANSWER, CHANGED
    if not ((len(arguments) == 3 and arguments[1] == "--of") or (len(arguments) == 2 and arguments[1] == "--none")):
        fail("usage", "Usage: claude-switch backup NAME --of ACCOUNT, or claude-switch backup NAME --none")
    file = require_account(arguments[0].strip())
    token = read_account(file)
    if not is_token(file):
        fail("invalid", f"{token.label} is no long-lived token: only one backs up a claude.ai account, nothing "
             "changed.")
    before = token.data.get("backup_of") if isinstance(token.data.get("backup_of"), str) else ""
    account = ident = None
    if arguments[1] == "--of":
        account = require_account(arguments[2].strip())
        if is_key(account):
            fail("invalid", f"{arguments[2]} is no claude.ai account: a long-lived token backs up the sign-in of its "
                 "subscription.")
        ident = dig(load(account), "id")
        ident = ident if isinstance(ident, str) else ""
    # A link drop_wrong_backups took is said until the token backs up an account again, or none.
    if (ident or "") != before or "backup_dropped" in token.data:
        if account is not None:
            check_backup_owner(file, account)
        data = load(file)
        data.pop("backup_dropped", None)
        if ident:
            data["backup_of"] = ident
        else:
            data.pop("backup_of", None)
        save(file, data)
        CHANGED = True
    if account is None:
        print(f"{token.label} backs up no account now.")
    else:
        print(f"{token.label} backs up {read_account(account).label} now: it comes right after it, and takes its place "
              "when its sign-in ends.")
    if JSON:
        ANSWER = {"account": entry_of(file)}


def login_with_id(ident):
    """The file of the claude.ai account whose id is IDENT. None when none is kept here."""
    if not isinstance(ident, str) or not ident:
        return None
    return next((other for other in accounts() if not is_key(other) and dig(load_or_none(other), "id") == ident), None)


def backed_file(file):
    """The file of the claude.ai account the long-lived token FILE is kept as the backup of, see cmd_backup. None when
    it backs up no account kept here."""
    return login_with_id(dig(load_or_none(file), "backup_of")) if is_token(file) else None


def plan_of_token(file):
    """The plan the long-lived token FILE spends, as the sign-in of the claude.ai account it backs up names it, or else
    that of one kept here whose organization the token's reading names. claude's default model is Opus on every plan,
    and Sonnet on a login that names none: a session on that default went from one to the other as the machine went to
    the token (2.1.358)."""
    account = backed_file(file)
    made = dig(reading_of(file), "organization")
    if account is None and isinstance(made, str) and made:
        account = next((other for other in accounts()
                        if dig(load_or_none(other), "oauthAccount", "organizationUuid") == made), None)
    login = dig(load_or_none(account), "login", "claudeAiOauth") if account is not None else None
    return {key: dig(login, key) for key in ("subscriptionType", "rateLimitTier") if dig(login, key) is not None}


def backed_label(file):
    """The name of the claude.ai account the long-lived token FILE is kept as the backup of, None when it backs up no
    account kept here."""
    account = backed_file(file)
    return read_account(account).label if account is not None else None


def reading_of(file):
    """The reading usage.py keeps of the account FILE, None when there is none."""
    reading = load_or_none(STORE / ".usage" / f"{pathlib.Path(file).stem}.json")
    return reading if isinstance(reading, dict) else None


def drop_wrong_backups(quiet=False):
    """A long-lived token kept as the backup of a claude.ai account whose reading says it belongs to another
    organization was made for another account, the one the browser held when claude setup-token ran: it backs up no
    account from then on, and that's said. A link kept before claude-switch checked them, or while the token couldn't be
    read, goes this way at the token's first reading. The token keeps which account it backed up, and since when, for
    list to say until it's linked again or set to back up none, see note_dropped_backups. With QUIET, the run says it
    there, so neither a warning nor a notification. Under the store lock, which it takes when it isn't held."""
    took = False
    for file in sorted(STORE.glob("key_*.json")):
        account = backed_file(file) if file.is_file() else None
        if account is None:
            continue
        made = dig(reading_of(file), "organization")
        wanted = dig(load_or_none(account), "oauthAccount", "organizationUuid")
        if not isinstance(made, str) or not made or not isinstance(wanted, str) or not wanted or made == wanted:
            continue
        if STORE_LOCK is None:
            lock_store()
            took = True
        data = load(file)
        token, label = read_account(file).label, read_account(account).label
        data["backup_dropped"] = {"of": data.pop("backup_of", None), "name": label, "at": now_ms()}
        save(file, data)
        if quiet:
            continue
        warn(f"{token} was made by another claude.ai account than {label}: it backs up no account now.")
        notify(f"{token} backs up no account now", f"It was made by another claude.ai account than {label}. Make one "
               f"with claude setup-token signed in as {label}.")
    if took:
        unlock_store()


def note_dropped_backups(prompt=False):
    """Says of each long-lived token of the group whose link drop_wrong_backups took that it backs up no account since
    then, and why, until it's linked again or set to back up none: by the name the account it backed up has now, else
    the one it had then. How to do that: by the command, or by the key in the PROMPT."""
    for file in GROUP_FILES:
        dropped = dig(load_or_none(file), "backup_dropped")
        if not isinstance(dig(dropped, "of"), str):
            continue
        account = login_with_id(dropped["of"])
        name = read_account(account).label if account is not None else alt(dropped.get("name"), "")
        since = datetime.datetime.fromtimestamp(number(dropped.get("at")) // 1000).strftime("%d/%m/%Y")
        label = read_account(file).label
        how = ("b on its row links it to the one that made it, 0 to none." if prompt else
               f"claude-switch backup {label} --of ACCOUNT links it to the one that made it, --none to none.")
        print(f"{label} backs up no account since {since}: it was made by another claude.ai account than {name}. {how}")


def token_organization(file):
    """The organization the long-lived token FILE belongs to, which the Anthropic API names in every answer to it: as a
    reading taken now says it, else an earlier one of the same token. None when none says."""
    if helper_command(USAGE_HELPER) is None:
        return None
    usage_helper("read", "--max-age", "0", "--timeout", "10", file)
    made = dig(reading_of(file), "organization")
    return made if isinstance(made, str) and made else None


def check_backup_owner(token, account, drop=False):
    """Refuses the long-lived token TOKEN as the backup of the claude.ai account ACCOUNT when the Anthropic API says it
    belongs to another organization: claude setup-token signs in whichever account the browser holds, and the token of
    another one would spend that one's subscription. The members of a Team or Enterprise plan share their organization,
    so there it tells the plan apart, not the member. A token whose organization nothing says is kept, and said. With
    DROP, TOKEN was kept just now, and goes with the refusal."""
    global CHANGED
    wanted = dig(load_or_none(account), "oauthAccount", "organizationUuid")
    if not isinstance(wanted, str) or not wanted:
        return
    name, label = read_account(token).label, read_account(account).label
    made = token_organization(token)
    if made is None:
        warn(f"Which subscription {name} was made for couldn't be read now: it's kept as the backup of {label} "
             "unchecked.")
        return
    if made == wanted:
        return
    if drop:
        pathlib.Path(token).unlink(missing_ok=True)
        forget_reading(token)
        CHANGED = False
    fail("invalid", f"{name} was made by another claude.ai account than {label}, so it would spend that account's "
         f"subscription, nothing changed. Make it with claude setup-token signed in as {label}.")


def cmd_key(arguments):
    """Keeps, renews or forgets a gateway key account."""
    if len(arguments) < 2:
        key_usage()
    action, name, options = arguments[0], arguments[1].strip(), arguments[2:]
    if action in ("import", "add"):
        key_new(action, name, options)
    elif action in ("renew", "remove"):
        if options:
            key_usage()
        if action == "renew":
            key_renew(name)
        else:
            key_remove(name)
    else:
        key_usage()


def forget_refusal(file):
    """A new token or a new sign-in ends the wait a refused account was in."""
    (STORE / ".usage" / f"{pathlib.Path(file).stem}.refused.json").unlink(missing_ok=True)


def forget_reading(file):
    """What the account FILE was read to have left: the next reading starts anew."""
    (STORE / ".usage" / f"{pathlib.Path(file).stem}.json").unlink(missing_ok=True)


def try_lock(handle):
    try:
        if WINDOWS:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def lock_store():
    """One switch, sign-in or refresh at a time on the store. A refresh holds it while its folder has the login, so a
    switch never puts live a token that is being rotated. flock here, a byte range lock on Windows."""
    global STORE_LOCK, ACTIVE_GROUP
    unlock_store()
    make_store()
    handle = open(STORE / ".lock", "a+b")
    if not try_lock(handle):
        # Another program waits a little, then tries again: a switch can hold the store for more than a minute while
        # Chrome and Desktop follow.
        if not JSON:
            warn("Waiting for the background refresh of an account...")
        deadline = time.monotonic() + (LOCK_WAIT if JSON else 300)
        while not try_lock(handle):
            if time.monotonic() > deadline:
                handle.close()
                fail("busy", "Another run of claude-switch holds the accounts, nothing changed. Try again." if JSON
                     else "The accounts stayed locked for 5 minutes, nothing changed.")
            time.sleep(0.2)
    STORE_LOCK = handle
    # The run that held the store may have moved the machine to the other group.
    ACTIVE_GROUP = read_active_group()


def unlock_store():
    global STORE_LOCK
    if STORE_LOCK is not None:
        STORE_LOCK.close()
        STORE_LOCK = None


def take_lock(path):
    """The locks claude takes itself, with mkdir. A holder touches its lock every 5 seconds, so one older than 15 is
    dead: claude auth status leaves them behind. Without these locks a session in the middle of a write brings the
    previous account back. The Windows claude takes the same ones (.oauth_refresh.lock through proper-lockfile's
    <file>.lock folders, read in the 2.1.302 binary on 09/11/2026)."""
    tries = 0
    while True:
        try:
            os.mkdir(path)
            break
        except OSError:
            pass
        with contextlib.suppress(OSError):
            if time.time() - os.stat(path).st_mtime > 15:
                os.rmdir(path)
                continue
        tries += 1
        if tries >= 200:
            die(f"A running session holds {path}, nothing changed. Try again.")
        time.sleep(0.1)
    LOCKS.append(path)


def release_locks():
    for path in LOCKS:
        with contextlib.suppress(OSError):
            os.rmdir(path)
    LOCKS.clear()


def lock_live():
    take_lock(HOME / ".claude" / ".oauth_refresh.lock")
    take_lock(HOME / ".claude.lock")
    take_lock(pathlib.Path(f"{CONFIG}.lock"))


def account_moves():
    """Every move between the claude.ai accounts of the store, as approvedAccountMoves of ~/.claude.json keeps the
    answer "Continue, and don't ask again": login:ACCOUNT:ORGANIZATION>login:ACCOUNT:ORGANIZATION. Claude Code
    2.1.337 and later stop the next message of a session that started on another account than the one the machine is
    on, turn its Remote Control off and ask whether to exit, change the login, copy the session or continue, with exit
    chosen. A switch between these accounts is the move the user asked for, so it is approved before the account
    changes, and no session waits on the question. A key has no such answer: Claude Code asks about it each time."""
    logins = set()
    for path in accounts():
        oauth = dig(load_or_none(path), "oauthAccount")
        uuid = dig(oauth, "accountUuid")
        if isinstance(uuid, str) and uuid:
            logins.add(f"login:{uuid}:{alt(oauth.get('organizationUuid'), '')}")
    return {f"{source}>{target}": True for source in sorted(logins) for target in sorted(logins) if source != target}


def token_login_of(file):
    """The login the long-lived token FILE goes in .credentials.json as: the token as the access token, no refresh
    token, so claude never tries to renew it, a year ahead, the most such a token lasts, inference, the one scope it
    has, and its plan, where an account kept here tells it, see plan_of_token. claude takes it as the login of a
    subscription, and the sessions that read .credentials.json follow a switch to it, also those a sandbox that copied
    settings.json once starts after it."""
    return {"claudeAiOauth": {"accessToken": dig(load(file), "env", "CLAUDE_CODE_OAUTH_TOKEN"), "refreshToken": None,
                              "expiresAt": int(time.time()) * 1000 + TOKEN_YEAR_MS, "scopes": ["user:inference"],
                              **plan_of_token(file)}}


def remote_comes_back():
    """True when remote_save remembered a session with Remote Control on, which gets it back after this switch. Until
    the one-time confirmation of Remote Control is accepted, /remote-control opens a dialog, Enable Remote Control or
    Never mind, and the key would leave the session waiting there: where Remote Control comes on by itself, with the
    setting for all sessions, nobody accepted it. The session had Remote Control on, so the switch accepts it, as
    remoteDialogSeen in ~/.claude.json, which the running sessions read within seconds."""
    sessions = dig(load_or_none(REMOTE), "sessions")
    return any(dig(entry, "remote") is True for entry in (sessions if isinstance(sessions, list) else []))


def apply_account(file):
    """Puts FILE in place of the live login. Nothing but the account changes. Both files are written aside first and
    renamed after, since running sessions read them at any moment: a failure on the way leaves the previous account
    whole, never half a switch. Each is written behind its symbolic link, with its mode, owner and group. A long-lived
    token goes there as token_login_of makes it, and ~/.claude.json names no account of claude.ai then, as when claude
    is signed in with one."""
    targets = real_path(CREDENTIALS), real_path(CONFIG)
    for path in targets:
        if not path.exists():
            write_private(path, "{}\n")
    account = load(file)
    token = token_data(account)
    credentials = {key: value for key, value in load(CREDENTIALS).items() if key not in LOGIN_KEYS}
    credentials.update(token_login_of(file) if token else dig(account, "login") or {})
    config = load(CONFIG)
    for key in CACHES:
        config.pop(key, None)
    if token:
        config.pop("oauthAccount", None)
    else:
        config["oauthAccount"] = dig(account, "oauthAccount")
        moves = account_moves()
        if moves:
            approved = config.get("approvedAccountMoves")
            config["approvedAccountMoves"] = {**(approved if isinstance(approved, dict) else {}), **moves}
        if remote_comes_back():
            config["remoteDialogSeen"] = True
    asides = [pathlib.Path(f"{target}.switch") for target in targets]
    WRITING[:] = asides
    write_private(asides[0], dumps(credentials))
    write_private(asides[1], dumps(config))
    # A stop between the renames would leave the login of one account under the name of the other, so it waits
    # until both are done.
    with stops_deferred():
        put_in_place(asides[0], targets[0])
        put_in_place(asides[1], targets[1])
        WRITING.clear()


def check_login_keys():
    """A login a later claude keeps under a new key would stay behind on a switch, so it is announced."""
    credentials = load_or_none(CREDENTIALS)
    unknown = sorted(set(credentials) - {"mcpOAuth"} - set(LOGIN_KEYS)) if isinstance(credentials, dict) else []
    if unknown:
        warn(f"~/.claude/.credentials.json also holds {', '.join(unknown)}, which a switch does not move.")


def claude_env():
    """The environment without what a calling Claude Code session or an API key would pass on to claude."""
    return {key: value for key, value in os.environ.items() if not key.upper().startswith(("CLAUDE", "ANTHROPIC"))}


def claude():
    return shutil.which("claude") or "claude"


def helper_command(path):
    """How to run a helper of SHARE, None when it is not installed. Windows runs a .py through this Python."""
    if WINDOWS:
        return [sys.executable, "-I", str(path)] if path.is_file() else None
    return [str(path)] if path.is_file() and os.access(path, os.X_OK) else None


def run(command):
    """The status of COMMAND, run in this terminal, or with what it says in ~/.claude-accounts/.auto.log while
    claude-switch writes there. Windows hands a program its standard handles, not the files Python writes to, so the
    log is given to it."""
    try:
        if LOGGING is not None:
            LOGGING.flush()
            return subprocess.run(command, stdin=subprocess.DEVNULL, stdout=LOGGING, stderr=subprocess.STDOUT,
                                  creationflags=NO_WINDOW).returncode
        if JSON:
            # What a helper says to people goes with the words of the answer, never on the standard output it takes.
            WORDS.flush()
            return subprocess.run(command, stdin=subprocess.DEVNULL, stdout=WORDS, creationflags=NO_WINDOW).returncode
        return subprocess.run(command).returncode
    except OSError:
        return 127


def web_switch(file):
    """claude.ai in Chrome follows the switch, when the Chrome companion is installed."""
    helper = None if DRY else helper_command(CHROME_HOST)
    account = dig(load_or_none(file), "oauthAccount", "accountUuid") if helper else None
    if not account:
        return
    if run(helper + ["--switch", account]) != 0:
        warn("Switch claude.ai in Chrome by hand this time.")


def web_back():
    """claude.ai in Chrome back on the account Claude Code is on."""
    global WEB_AWAY
    WEB_AWAY = False
    live = live_file()
    if live is not None:
        web_switch(live)


def web_restore():
    """After a sign-in that added an account and didn't switch: claude.ai in Chrome back on the account Claude Code is
    on, since the browser may have signed in the new one there. Without a session saved for that account the companion
    leaves Chrome as it is, because putting back none would sign Chrome out."""
    live = live_file()
    helper = None if DRY else helper_command(CHROME_HOST)
    account = dig(load_or_none(live), "oauthAccount", "accountUuid") if helper and live is not None else None
    if account and run(helper + ["--back", account]) != 0:
        warn("Put claude.ai in Chrome back on its account by hand this time.")


def terminal():
    """True when a person answers in this terminal. Never under --json, where nothing is asked."""
    return not JSON and bool(sys.stdin and sys.stdout and sys.stdin.isatty() and sys.stdout.isatty())


def ask(question, seconds):
    """The answer typed in the terminal, "" when none comes within SECONDS."""
    sys.stdout.write(question)
    sys.stdout.flush()
    if WINDOWS:
        # TODO(windows): try the question in Windows Terminal, with PowerShell and with cmd.
        answer = ""
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if not msvcrt.kbhit():
                time.sleep(0.05)
                continue
            char = msvcrt.getwche()
            if char in "\r\n":
                print()
                return answer.strip()
            if char == "\x03":
                sys.exit(143)
            if char == "\b":
                answer = answer[:-1]
                sys.stdout.write(" \b")
                sys.stdout.flush()
            else:
                answer += char
        print()
        return ""
    if not select.select([sys.stdin], [], [], seconds)[0]:
        print()
        return ""
    return sys.stdin.readline().strip()


def desktop_left():
    """Claude Desktop stays on its account at this switch. One claude-switch makes by itself leaves a note of it, and
    the next watch brings Desktop along."""
    global DESKTOP_KEPT
    DESKTOP_KEPT = True
    if AUTO:
        write_text(DESKTOP_LEFT, "")


def desktop_switch(file, label):
    """Claude Desktop follows the switch, when it is installed. It must be closed for that, so an open one is
    restarted: on a switch claude-switch makes by itself, and on one typed in a terminal unless it says no. A Desktop
    that runs this, through one of its Code sessions, stays on its account: desktop.py says so with 6, not 3. True once
    an open one was restarted on FILE."""
    global DESKTOP_KEPT
    helper = None if DRY else helper_command(DESKTOP_HELPER)
    account = dig(load_or_none(file), "oauthAccount", "accountUuid") if helper else None
    if not account:
        return
    DESKTOP_LEFT.unlink(missing_ok=True)
    status = run(helper + ["switch", account])
    if status == 6:
        desktop_left()
        if JSON:
            warn("Claude Desktop stays on its account: it runs this, from one of its sessions.")
    if status != 3:
        return
    answer = "no"
    # Under --json nobody answers the question: Desktop restarts, as on a switch claude-switch makes by itself.
    if AUTO or JSON:
        # A Desktop restarted without a sign-in for the account comes back signed out, its Code sessions out of sight:
        # a switch claude-switch makes by itself leaves it on its account instead. The desktop.py of Windows tells.
        if WINDOWS and run(helper + ["ready", account]) != 0:
            DESKTOP_KEPT = True
            print(f"Claude Desktop keeps no sign-in of {label} that would take, so it stays on its account. Sign in to "
                  f"it once as {label} and it follows the switches from then on.")
            return
        answer = "yes"
    elif terminal():
        answer = ask(f"Claude Desktop is open. Restart it on {label}? Code and Cowork tasks running in it stop. [Y/n] ",
                     60) or "yes"
    if answer not in ("y", "Y", "yes", "Yes", "YES"):
        print(f"Claude Desktop is open, so it stays on its account. Close it and run claude-switch {quote(label)} "
              "to bring it along.")
        return
    if run(helper + ["quit"]) != 0:
        desktop_left()
        warn("Claude Desktop didn't close, it stays on its account.")
        return
    # It was open before, so it opens again whatever the switch says.
    moved = run(helper + ["switch", account]) == 0
    if not moved:
        desktop_left()
    if run(helper + ["start"]) != 0:
        warn("Start Claude Desktop again by hand.")
    return moved


def remote_control_servers():
    """Windows: the pids of the Remote Control servers here, claude remote-control run outside Claude Desktop."""
    if not WINDOWS or DRY:
        return []
    command = ("[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false; "
               "ConvertTo-Json -Compress -InputObject @(Get-CimInstance Win32_Process -Filter "
               "\"Name = 'claude.exe'\" | Select-Object ProcessId, ExecutablePath, CommandLine)")
    try:
        output = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                                capture_output=True, timeout=60, creationflags=NO_WINDOW).stdout
        processes = json.loads(output.decode("utf-8") or "[]")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []
    return [process["ProcessId"] for process in (processes if isinstance(processes, list) else [processes])
            if isinstance(process, dict) and REMOTE_CONTROL.search(process.get("CommandLine") or "")
            and not DESKTOP_PROGRAM.search(process.get("ExecutablePath") or "")]


def remote_control_switch(label):
    """Windows: a Remote Control server registered itself with the account it started on, so after a switch it serves
    that account still. In a terminal it stops when you say so, and whatever keeps it running starts it on LABEL."""
    servers = remote_control_servers()
    if not servers:
        return
    answer = ""
    if terminal():
        answer = ask("Remote Control serves this PC on the account it started on. Stop its server, so it starts again "
                     f"on {label}? Sessions started from the phone stop. [y/N] ", 60)
    if answer not in ("y", "Y", "yes", "Yes"):
        print("Remote Control stays on the account it started on, until its server starts again.")
        return
    for pid in servers:
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=30,
                           creationflags=NO_WINDOW)
    print(f"Remote Control: its server stopped. A keep-alive starts it again on {label}, else run "
          "claude remote-control.")


def credential_manager():
    """Windows: True when Claude Code keeps its login in the Windows Credential Manager instead of .credentials.json,
    which its flag tengu_windows_credman turns on (read in the 2.1.302 binary, off on the PC on 09/11/2026). The files
    a switch moves would then not be the login."""
    return WINDOWS and dig(load_or_none(CONFIG), "cachedGrowthBookFeatures", "tengu_windows_credman") is True


def warn_environment(file):
    """The variables of this shell that a claude started from it takes before the account FILE. claude ranks a cloud
    provider, ANTHROPIC_AUTH_TOKEN, ANTHROPIC_API_KEY, then CLAUDE_CODE_OAUTH_TOKEN before the claude.ai login, and what
    settings.json sets, "" too, goes before the shell. CLAUDE_CONFIG_DIR takes another folder altogether."""
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        warn("CLAUDE_CONFIG_DIR is set in this shell, a claude started from here doesn't follow the switch.")
    # A long-lived token is the login: each of them goes before it.
    account = {} if is_token(file) else alt(dig(load_or_none(file), "env"), {})
    settings = settings_env()
    for var in ("CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY", "ANTHROPIC_AUTH_TOKEN",
                "ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"):
        # The token of a key, and what claude ranks after it, doesn't count.
        if isinstance(account, dict) and filled(alt(account.get(var), "")):
            break
        if os.environ.get(var, "").lower() in ("", "0", "false", "no", "off"):
            continue
        if var in settings:
            continue
        warn(f"{var} is set in this shell, a claude started from here doesn't follow the switch.")


def as_text(value):
    """jq's tostring: a string as it is, anything else as JSON."""
    return value if isinstance(value, str) else json.dumps(value)


def remind_overrides(file):
    """What settings.json sets that claude takes before the account FILE, ranked as claude ranks them: a cloud provider
    before everything, then a gateway token, then apiKeyHelper, CLAUDE_CODE_OAUTH_TOKEN and a profile named in
    ANTHROPIC_PROFILE, then the claude.ai login. A gateway key that sends only headers ranks with the login, and so does
    a long-lived token, which a switch makes the login, but with CLAUDE_CODE_OAUTH_TOKEN where settings.json holds it
    there, as another program writes it."""
    account = read_account(file)
    rank = 7
    settings = settings_data()
    variables = alt(dig(settings, "env"), {})
    if settings is None or not isinstance(variables, dict):
        return
    if is_key(file):
        key = key_set(dig(account.data, "env"))
        if alt(key.get("ANTHROPIC_AUTH_TOKEN"), alt(key.get("ANTHROPIC_API_KEY"), "")) != "":
            rank = 2
        elif key.get("CLAUDE_CODE_OAUTH_TOKEN") is not None \
                and key.get("CLAUDE_CODE_OAUTH_TOKEN") == variables.get("CLAUDE_CODE_OAUTH_TOKEN"):
            rank = 5
    found = [(1, var) for var in ("CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY")
             if as_text(alt(variables.get(var), "")).lower() not in ("", "0", "false", "no", "off")]
    if alt(settings.get("apiKeyHelper"), "") != "":
        found.append((4, "apiKeyHelper"))
    found += [(at, var) for at, var in ((5, "CLAUDE_CODE_OAUTH_TOKEN"), (6, "ANTHROPIC_PROFILE"))
              if alt(variables.get(var), "") != ""]
    override = next((name for at, name in found if at < rank), None)
    if override:
        warn(f"~/.claude/settings.json sets {override}, which claude uses before {account.label}.")


def switch_to(file):
    """Puts the machine on FILE: a gateway key in settings.json, see switch_to_key, a claude.ai account or a long-lived
    token in .credentials.json, as the login, the active key out of settings.json then."""
    global CHANGED, LEFT_ACCOUNT
    previous = LEFT_ACCOUNT = active_file()
    account = read_account(file)
    token = is_token(file)
    if is_key(file) and not token:
        switch_to_key(file, account, previous)
        return
    require_kept_key()
    # The model new sessions started on before the switch, for those that sent nothing yet, see follow_model.
    before = model_now()
    # The active key goes out of settings.json once the login is in place.
    key = live_key()[1]
    if key is not None:
        require_writable_settings()
    if file == (live_file() or live_token()):
        if key is not None:
            set_key_env(models_file=file)
            CHANGED = True
            landed(file, previous)
            note_switch()
            dialog_off()
            warn_environment(file)
            remind_overrides(file)
            say_switched(file, account)
        else:
            apply_models(file)
            landed(file, previous)
            print(f"Already on {account.label}.")
        # claude.ai in Chrome and Claude Desktop follow a claude.ai account. A long-lived token has none.
        if not token:
            web_switch(file)
            desktop_switch(file, account.label)
        return
    if is_dead(account.data):
        fail("signed-out",
             f"{account.label} was signed out, nothing changed. Sign in again: {login_hint(account.label)}")
    ends = number(dig(account.data, "login", "claudeAiOauth", "refreshTokenExpiresAt"))
    if 0 < ends < now_ms():
        fail("signed-out", f"The login of {account.label} ended on {account.ends}, nothing changed. "
             f"Sign in again: {login_hint(account.label)}")
    # The login of .credentials.json goes, and one no account keeps would be lost: one without its account in
    # ~/.claude.json, which claude-switch can't name.
    if signed_in(load_or_none(CREDENTIALS)) and live_file() is None and live_token() is None:
        fail("unwritable", "~/.claude/.credentials.json holds a login no account keeps, which the switch would lose, "
             "nothing changed.")
    lock_live()
    save_live()
    # Remote Control can't run on a long-lived token: nothing brings it back there, the next claude.ai account does. The
    # sessions with work to carry on are remembered with their models then, see model_follow.
    remote_save("aside" if token else "save")
    apply_account(file)
    release_locks()
    if (live_file() or live_token()) != file:
        die("A running session wrote over the switch. Run it again.")
    # From one claude.ai login to another: the model and the rows of /model it runs on, then the model new sessions
    # start on follows it, as set_key_env has them follow when the machine leaves a key.
    if key is None:
        apply_models(file)
        follow_model(before)
    else:
        set_key_env(models_file=file)
    CHANGED = True
    landed(file, previous)
    note_switch()
    dialog_off()
    warn_environment(file)
    remind_overrides(file)
    check_login_keys()
    say_switched(file, account)
    # claude.ai in Chrome, Claude Desktop and Remote Control follow a claude.ai account. A long-lived token has none.
    if token:
        return
    web_switch(file)
    desktop_switch(file, account.label)
    remote_control_switch(account.label)
    remote_follow()
    # Another program learns at once which sessions keep Remote Control off, where nothing can press its key.
    if JSON and not DRY and helper_command(USAGE_HELPER) is not None:
        status, output = usage_helper("remote", "held")
        names = [name for name in output.splitlines() if name]
        if status == 0 and names:
            warn(f"Remote Control can't come back by itself in {', '.join(names)}: run /remote-control there.")


def remote_save(step="save"):
    """Remembers the running sessions before a switch to another claude.ai account, and which have Remote Control on:
    Claude Code drops it within seconds and only /remote-control brings it back. Each gets /after-switch then. With
    aside for STEP, before a switch to a long-lived token, it sets those with Remote Control on aside for the next
    claude.ai account."""
    if not DRY:
        usage_helper("remote", step)


def apart(command, scope=False, **streams):
    """COMMAND started in a process of its own, which outlives what starts it: Claude Code, a scheduled task or a
    timer's service, a terminal. STREAMS are its standard streams, none by default. On Windows it has no console, and is
    out of the job of this run when that job lets it go. Elsewhere it's in a session of its own, with SCOPE in a scope
    of its own too where a systemd of the user runs. None when it can't start."""
    streams = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, **streams}
    if WINDOWS:
        detached = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        for flags in (detached | subprocess.CREATE_BREAKAWAY_FROM_JOB, detached):
            with contextlib.suppress(OSError):
                return subprocess.Popen(command, creationflags=flags, **streams)
        return None
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if scope and runtime and os.path.exists(os.path.join(runtime, "systemd", "private")) \
            and shutil.which("systemd-run"):
        command = ["systemd-run", "--user", "--scope", "--quiet", "--collect", "--", *command]
    try:
        return subprocess.Popen(command, start_new_session=True, **streams)
    except OSError:
        return None


def remote_follow():
    """Starts claude-switch remote out of this run: the watch or the hook that switched ends long before the sessions
    are idle again. It doesn't hold the store."""
    with contextlib.suppress(OSError):
        if not DRY and REMOTE.stat().st_size > 0 and helper_command(USAGE_HELPER) is not None:
            apart([sys.executable, "-I", str(SELF), "remote"], scope=True)


def cmd_remote(arguments):
    """Runs /remote-control in each session remote_save remembered with it, once it dropped Remote Control, at its
    prompt or mid-turn, and /after-switch in every one, then says where Remote Control is back and where it isn't."""
    if arguments:
        die("Usage: claude-switch remote")
    command = helper_command(USAGE_HELPER)
    if command is None:
        return 0
    try:
        # It waits for the sessions for minutes, as long as they take.
        output = subprocess.run(command + ["remote", "restore"], stdin=subprocess.DEVNULL, capture_output=True,
                                creationflags=NO_WINDOW).stdout.decode("utf-8", "replace")
    except OSError:
        output = ""
    named = {"back": [], "lost": [], "stuck": [], "menu": [], "held": []}
    for line in output.splitlines():
        outcome, _, name = line.partition("\t")
        if outcome in named:
            named[outcome].append(name)
    if named["menu"]:
        notify(f"A usage limit's menu is open in {', '.join(named['menu'])}",
               "Press Enter in the session: it carries on then.")
    if named["held"]:
        notify(f"A usage limit stopped {', '.join(named['held'])}",
               "Write in the session, continue for instance: it carries on then.")
    if named["stuck"]:
        notify(f"The model didn't follow in {', '.join(named['stuck'])}",
               "Run /model in the session to pick a model of this account.")
    back = len(named["back"])
    if named["lost"]:
        notify(f"Remote Control is off in {', '.join(named['lost'])}",
               "Run /remote-control in the session to bring it back on this account.")
    elif back > 0:
        try:
            label = read_account(live_file()).label
        except (OSError, TypeError, ValueError):
            return 0
        notify("Remote Control is back", f"In {back} session{'' if back == 1 else 's'}, under {label}: open it on "
               "claude.ai or in the Claude app signed in to it.")
    return 0


def cmd_login(arguments):
    """Signs in beside the store and not in ~/.claude, so the live account changes only on a switch, the one --switch
    asks for once the account is kept. No session ever runs from that folder, it's gone when this ends."""
    global SIGNIN, WEB_AWAY
    switch = "--switch" in arguments
    arguments = [argument for argument in arguments if argument != "--switch"]
    wanted = wanted_email = None
    if arguments and not arguments[0].startswith("-"):
        wanted = require_account(arguments[0])
        if is_key(wanted):
            die(f"{arguments[0]} is a {key_noun(wanted)}, it has no sign-in. Give it a new token with: "
                f"claude-switch key renew {quote(arguments[0])}")
        wanted_email = read_account(wanted).email
        # The sign-in page uses the claude.ai session of the browser, so that session goes first. It comes back
        # however the sign-in ends.
        WEB_AWAY = True
        web_switch(wanted)
        arguments = ["--email", wanted_email] + arguments[1:]
    make_store()
    SIGNIN = pathlib.Path(tempfile.mkdtemp(prefix=".signin.", dir=STORE))
    print("If the browser offers an account you already use here, switch it there or open the link in a private "
          "window.")
    command = [claude(), "auth", "login", *arguments]
    # Claude Code's own prompt hides the code pasted into it: signin.py asks for it where it shows, then types it there.
    helper = helper_command(SIGNIN_HELPER) if WINDOWS and sys.stdin and sys.stdin.isatty() else None
    if subprocess.run(helper + ["--"] + command if helper else command,
                      env=dict(claude_env(), CLAUDE_CONFIG_DIR=str(SIGNIN))).returncode != 0:
        die("The sign-in failed, nothing changed.")
    # A Claude Code that keeps its login in the Windows Credential Manager writes no .credentials.json here. main()
    # stops before that when its flag is on, and this says it if the login moves there some other way.
    file = account_file(SIGNIN / ".claude.json") if signed_in(load_or_none(SIGNIN / ".credentials.json")) else None
    if file is None:
        die("The sign-in returned, but it left no Claude login. Nothing changed.")
    lock_store()
    known = file.is_file()
    store_account(SIGNIN / ".credentials.json", SIGNIN / ".claude.json", file)
    forget_refusal(file)
    if not known:
        comes_last(file)
    account = read_account(file)
    if wanted is not None and file != wanted:
        warn(f"The browser signed in {account.email}, not {wanted_email}. {account.email} is kept, "
             f"{wanted_email} is unchanged.")
    if WEB_AWAY:
        web_back()
    elif not known and not switch:
        web_restore()
    if known:
        if file == (live_file() or ended_file()):
            lock_live()
            apply_account(file)
            release_locks()
        renewed = f"{account.label} was already here, its login is renewed."
        token = backup_in_use(file)
        if token is not None:
            print(f"{account.label} was already here, its login is renewed, so the machine leaves "
                  f"{read_account(token).label}, its backup:")
            back_from_backup(file, token)
        elif switch:
            after_adding(file, True, renewed)
        elif auto_on():
            # A renewed login brings back an account automatic switching couldn't take while it was signed out, maybe
            # the best one now: the account in use can have met its limit meanwhile.
            after_adding(file, False, renewed)
        else:
            print(renewed)
        return
    unlock_store()
    if sys.stdin and sys.stdin.isatty():
        while True:
            try:
                answer = input(f"Name for this account (Enter to keep {account.email}): ").strip()
            except EOFError:
                break
            if not answer:
                break
            problem = name_problem(answer, file)
            if problem is None:
                lock_store()
                set_name(file, answer)
                unlock_store()
                break
            print(problem)
        account = read_account(file)
    after_adding(file, switch, f"Added {account.label}.", new=True)


def backup_in_use(file):
    """The long-lived token the machine is on, when it is kept as the backup of the claude.ai account FILE: it stood in
    for FILE while FILE couldn't sign in. None otherwise."""
    token = active_file()
    return token if token is not None and backs_up(token, file) else None


def back_from_backup(file, token):
    """Puts the machine back on the claude.ai account FILE, signed in again, from TOKEN, its backup in use, with
    rotation on or off: Remote Control and the connectors of claude.ai take the login of claude.ai, never the token. A
    hold of the token by hand holds FILE now."""
    use_group(group_of(file))
    held = held_file()
    switch_to(file)
    if held == token:
        write_text(HOLD, f"{file.name}\n")


def after_adding(file, switch, done, new=False):
    """DONE says the account FILE was kept. With SWITCH the machine goes to it now, and nothing holds it there: it's
    no choice by hand, so automatic switching moves the machine on at its next check when another account comes
    first. Without, the machine stays, and automatic switching, when it is on in the group the machine is on and the
    account is of that group, ranks the accounts at once: NEW ones come last, see comes_last, so the machine goes to
    one only when none before it has room."""
    use_group(group_of(file))
    if switch:
        print(done)
        lock_store()
        switch_to(file)
        if auto_on():
            HOLD.unlink(missing_ok=True)
            print("Automatic switching is on: at its next check it goes to the best account with room, which may be "
                  "another one.")
    elif auto_on() and GROUP == ACTIVE_GROUP:
        print(f"{done} Automatic switching {ranking_words(file, new)}:")
        lock_store()
        route_and_say(apply=True)
    else:
        print(f"{done} Switch to it with: claude-switch {quote(read_account(file).label)}")


def rename_account(file, new):
    global CHANGED
    new = new.strip()
    problem = name_problem(new, file)
    if problem is not None:
        refuse_name(problem)
    account = read_account(file)
    if new != account.name:
        CHANGED = True
    set_name(file, new)
    print(f"Renamed {account.label} to {new}.")


def truncated(dividend, divisor):
    """Integer division toward zero, as the shell does it."""
    quotient = abs(dividend) // divisor
    return quotient if dividend >= 0 else -quotient


def hours(ms):
    whole = truncated(ms, 3600000)
    return f"{whole}.{truncated(ms - whole * 3600000, 360000)}h"


def stub_moved(stub):
    """True when claude changed the tokens in STUB."""
    with contextlib.suppress(OSError):
        return fingerprint(stub / ".credentials.json", False) != (stub / ".base").read_text(encoding="utf-8").strip()
    return True


def show_notification(title, body):
    """True once the desktop showed it: notify-send here, a toast through Windows PowerShell on Windows."""
    if DRY:
        return True
    if WINDOWS:
        # The toast shows on the PC. TODO(windows): see one the task shows itself, with no console window.
        if not NOTIFY.is_file():
            return False
        command = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                   str(NOTIFY), "-Title", title, "-Body", body]
    else:
        if not shutil.which("notify-send"):
            return False
        command = ["notify-send", "--app-name=Claude accounts", title, body]
    try:
        return subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              creationflags=NO_WINDOW, timeout=60).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def notify_once(key, title, body):
    """A desktop notification, once a day for each KEY. One that could not be shown, at boot before the desktop is up
    for instance, is tried again on the next run."""
    today = datetime.date.today().isoformat()
    notified = STORE / ".notified"
    try:
        lines = notified.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    if f"{key} {today}" in lines or not show_notification(title, body):
        return
    kept = [line for line in lines if line.endswith(f" {today}")] + [f"{key} {today}"]
    write_private(STORE / ".notified.tmp", "".join(f"{line}\n" for line in kept))
    replace(STORE / ".notified.tmp", notified)


def stub_claude(stub, seconds, *arguments):
    """Runs claude on the folder STUB alone, never on ~/.claude: no update, no extra traffic, no connectors, and
    nothing of a calling Claude Code session or an API key in place of the login. A stop waits for claude to end,
    so a login it is writing is kept, and never reaches claude itself, which has a session of its own, or no console
    on Windows: stopped between its request for a new login and the answer, claude has used the old one up. In a dry
    run it renews no login."""
    if DRY:
        return
    env = dict(claude_env(), CLAUDE_CONFIG_DIR=str(stub), DISABLE_AUTOUPDATER="1",
               CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1", ENABLE_CLAUDEAI_MCP_SERVERS="false", PWD=str(stub))
    with open(stub / ".out", "ab") as output, stops_deferred():
        try:
            process = subprocess.Popen([claude(), *arguments], cwd=stub, env=env, stdin=subprocess.DEVNULL,
                                       stdout=output, stderr=subprocess.STDOUT, creationflags=NO_WINDOW,
                                       start_new_session=True)
        except OSError:
            return
        try:
            process.wait(seconds)
        except subprocess.TimeoutExpired:
            process.terminate()
            process.wait()


def live_claude(seconds, *arguments):
    """The same on the live login, ~/.claude itself, as a session that starts there does."""
    if DRY:
        return
    env = dict(claude_env(), DISABLE_AUTOUPDATER="1", CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
               ENABLE_CLAUDEAI_MCP_SERVERS="false", PWD=str(HOME))
    with stops_deferred():
        try:
            process = subprocess.Popen([claude(), *arguments], cwd=HOME, env=env, stdin=subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW,
                                       start_new_session=True)
        except OSError:
            return
        try:
            process.wait(seconds)
        except subprocess.TimeoutExpired:
            process.terminate()
            process.wait()


def first_line(path):
    """The first line of claude's output that is not JSON."""
    with contextlib.suppress(OSError):
        lines = path.read_bytes().decode("utf-8", "replace").splitlines()
        return next((line for line in lines if not line.startswith("{")), "")
    return ""


def finish_stub(stub):
    """Brings the login claude left in STUB back to its account, or says why not. Only while the account still holds
    the tokens STUB started from: a folder left by a killed run may be older than the store."""
    global DEAD, CHANGED
    if not stub.is_dir():
        return
    try:
        name = (stub / ".account").read_text(encoding="utf-8").strip()
        base = (stub / ".base").read_text(encoding="utf-8").strip()
    except OSError:
        name = base = ""
    file = STORE / name
    if not name or pathlib.Path(name).name != name or not file.is_file() or fingerprint(file, True) != base:
        shutil.rmtree(stub, ignore_errors=True)
        return
    account = read_account(file)
    hint = login_hint(account.label)
    credentials = load_or_none(stub / ".credentials.json")
    login = dig(credentials, "claudeAiOauth")
    if alt(login, None) is None:
        print(f"{account.label}: not refreshed, claude left no login")
    elif alt(dig(login, "accessToken"), "") == "" or alt(dig(login, "refreshToken"), "") == "":
        # claude empties the tokens when the server refuses the refresh. Only a new sign-in helps.
        mark_signed_out(file)
        print(f"{account.label}: the login was refused, sign in again: {hint}")
        DEAD = True
    elif not stub_moved(stub):
        print(f"{account.label}: not refreshed this time: {first_line(stub / '.out')}")
    else:
        oauth = dig(load_or_none(stub / ".claude.json"), "oauthAccount")
        data = load(file)
        data["login"] = pick_login(credentials)
        if isinstance(oauth, dict) and oauth.get("accountUuid") == dig(data, "oauthAccount", "accountUuid"):
            data["oauthAccount"] = oauth
        save(file, data)
        CHANGED = True
        left = number(dig(data, "login", "claudeAiOauth", "expiresAt")) - now_ms()
        print(f"{account.label}: refreshed, access token good for {hours(left)}")
    shutil.rmtree(stub, ignore_errors=True)


def refresh_account(file, force):
    """Refreshes FILE in a folder of its own."""
    global DEAD, STUB
    account = read_account(file)
    hint = login_hint(account.label)
    if is_dead(account.data):
        print(f"{account.label}: signed out, sign in again: {hint}")
        notify_once(f"dead:{file.name}", f"Claude account {account.label} is signed out", f"Sign in again: {hint}")
        DEAD = True
        return
    now = now_ms()
    ends = number(dig(account.data, "login", "claudeAiOauth", "refreshTokenExpiresAt"))
    if 0 < ends < now:
        print(f"{account.label}: the sign-in ended on {account.ends}, sign in again: {hint}")
        DEAD = True
        return
    expires = number(dig(account.data, "login", "claudeAiOauth", "expiresAt"))
    if not force and expires - now > REFRESH_AHEAD_MS:
        print(f"{account.label}: access token good for {hours(expires - now)}, nothing to do")
        return
    STUB = pathlib.Path(tempfile.mkdtemp(prefix=".refresh.", dir=STORE))
    write_private(STUB / ".account", f"{file.name}\n")
    write_private(STUB / ".base", f"{fingerprint(file, True)}\n")
    # An access token in the past makes claude refresh it first thing.
    login = pick_login(dig(account.data, "login") or {})
    login["claudeAiOauth"] = dict(dig(login, "claudeAiOauth") or {}, expiresAt=now - 60000)
    write_private(STUB / ".credentials.json", dumps(login))
    write_private(STUB / ".claude.json", dumps({"oauthAccount": dig(account.data, "oauthAccount"),
                                                "hasCompletedOnboarding": True}))
    # claude auth status refreshes an expired login without a model request. The cheapest model is the fallback,
    # for a version where it no longer does.
    stub_claude(STUB, CLAUDE_SECONDS, "auth", "status")
    if not stub_moved(STUB):
        stub_claude(STUB, CLAUDE_SECONDS, "-p", "--model", "haiku", "--tools", "", "--strict-mcp-config",
                    "--mcp-config", '{"mcpServers":{}}', "--setting-sources", "local", "--no-session-persistence",
                    "Reply with exactly: OK")
    finish_stub(STUB)
    STUB = None


def renew_live(quiet=False):
    """The live login renews itself in the sessions that run on it, and the refresh leaves it to them. Where none runs
    on it, as on a machine where only Claude Desktop runs, which keeps a sign-in of its own, its access token runs out
    after about 8 hours, and what its account has left can't be read anymore: automatic switching would stay on it
    whatever it has left. So before automatic switching or the list reads, claude plugin list renews a live login with
    less than RENEW_AHEAD_MS left, as a session that starts does, under the locks Claude Code takes itself, and the
    renewed login goes to its account. Claude Code empties the tokens of a login the server refused: its account is
    marked signed out, as the refresh marks one, so a switch never puts it back. QUIET doesn't say a login was renewed.

    claude auth status renews a login only in a run that does the migrations of Claude Code: on a new profile, as the
    folder of a refresh is, or on one whose migrationVersion another version wrote. Anywhere else it leaves a login that
    ran out as it is, and exits 0. Of the commands that renew it there with no request to a model, plugin list waits
    longest for a slow sign-in server, 8 seconds. mcp list and doctor end after 2 with the renewal under way, which uses
    up the login, and so does -p with a slash command in 2.1.332 (2.1.332 and 2.1.358, on the PC on 2026-12-31)."""
    file = live_file()
    if file is None or active_file() != file:
        return
    expires = number(dig(load_or_none(CREDENTIALS), "claudeAiOauth", "expiresAt"))
    if expires <= 0 or expires - now_ms() > RENEW_AHEAD_MS:
        return
    # One that can't be written back, as a container binds the login of its host read-only, would be used up for all.
    if os.access(CREDENTIALS, os.W_OK):
        live_claude(CLAUDE_SECONDS, "plugin", "list")
    login = dig(load_or_none(CREDENTIALS), "claudeAiOauth")
    # A login that is gone, one a later claude keeps elsewhere say, was refused by nobody.
    if not isinstance(login, dict):
        return
    account = read_account(file)
    if alt(dig(login, "accessToken"), "") == "" or alt(dig(login, "refreshToken"), "") == "":
        mark_signed_out(file)
        print(f"{account.label}: the login was refused, sign in again: {login_hint(account.label)}")
        return
    left = number(login.get("expiresAt")) - now_ms()
    if left > RENEW_AHEAD_MS:
        save_live()
        if not quiet:
            print(f"{account.label}: refreshed, access token good for {hours(left)}")
    elif left <= READABLE_MS:
        print(f"{account.label}: its login wasn't renewed this time, what it has left can't be read until it is")


def days_to(ms):
    """When the time MS comes, in days of the calendar here: today, tomorrow or in N days."""
    days = (datetime.date.fromtimestamp(number(ms) // 1000) - datetime.date.today()).days
    return {0: "today", 1: "tomorrow"}.get(days, f"in {days} days")


def signin_reminder(file, ahead):
    """What to do about the sign-in of FILE when it's over or ends within AHEAD ms, None otherwise."""
    account = read_account(file)
    ends = number(dig(account.data, "login", "claudeAiOauth", "refreshTokenExpiresAt"))
    now = now_ms()
    hint = login_hint(account.label)
    if is_dead(account.data):
        return f"{account.label} is signed out. Sign in again: {hint}"
    if ends <= 0 or ends - now >= ahead:
        return None
    if ends <= now:
        return f"The sign-in of {account.label} ended on {account.ends}. Sign in again: {hint}"
    return f"The sign-in of {account.label} ends on {account.ends}, {days_to(ends)}. Sign in again before then: {hint}"


def remind_unkept_key():
    if live_key()[0] == 2:
        warn("~/.claude/settings.json holds a gateway key several accounts keep, which can't be told apart. Delete the "
             "one you don't use: claude-switch delete NAME")


def remind_signins():
    """Only a new sign-in moves the date a sign-in ends, so that date is reminded of ahead of time."""
    for file in accounts():
        text = signin_reminder(file, REMIND_AHEAD_MS)
        if text:
            warn(text)


def check_deadline(file):
    """The same on the desktop, closer to the date. A refused login is announced by its refresh."""
    if is_dead(load(file)):
        return
    text = signin_reminder(file, WARN_AHEAD_MS)
    if text:
        print(text)
        notify_once(f"ends:{file.name}", f"Claude sign-in of {read_account(file).label}", text)


def recover_refreshes():
    """A refresh killed once claude rotated a login leaves the new one in its folder, and the store's copy is used
    up. Every command brings it back first, a switch included."""
    for stub in sorted(STORE.glob(".refresh.*")):
        if stub.is_dir():
            finish_stub(stub)


def tidy_signins():
    """Sign-in folders that outlived their sign-in, a killed or abandoned login: a finished one newer than the stored
    login of its account is kept, the rest goes. One younger than an hour may still be running."""
    for folder in sorted(STORE.glob(".signin.*")):
        if not folder.is_dir():
            continue
        age = time.time() - folder.stat().st_mtime
        if age <= 3600:
            continue
        credentials = load_or_none(folder / ".credentials.json")
        file = account_file(folder / ".claude.json") if signed_in(credentials) else None
        if file is not None:
            ends = number(dig(credentials, "claudeAiOauth", "refreshTokenExpiresAt"))
            stored = number(dig(load_or_none(file), "login", "claudeAiOauth", "refreshTokenExpiresAt"))
            if ends > stored:
                store_account(folder / ".credentials.json", folder / ".claude.json", file)
                if file == (live_file() or ended_file()):
                    lock_live()
                    apply_account(file)
                    release_locks()
                print(f"{read_account(file).label}: kept the sign-in an interrupted login left behind")
            shutil.rmtree(folder, ignore_errors=True)
        elif age > 86400:
            shutil.rmtree(folder, ignore_errors=True)


def cmd_refresh(arguments):
    """Refreshes the login of every account that is not live, and announces the sign-ins that end soon."""
    first = arguments[0] if arguments else ""
    if first not in ("", "--force") or len(arguments) > 1:
        fail("usage", "Usage: claude-switch refresh [--force]")
    lock_store()
    recover_refreshes()
    tidy_signins()
    unlock_store()
    for file in accounts():
        # A gateway key has no login to refresh.
        if is_key(file):
            continue
        lock_store()
        # The live login belongs to the running sessions, its stored copy is older than theirs.
        if file != live_file():
            refresh_account(file, first == "--force")
        check_deadline(file)
        unlock_store()
    # Another program learns which accounts are signed out from list, and from a note here: the refresh itself went as
    # it could.
    if JSON:
        if DEAD:
            warn("An account is signed out: claude-switch login start --renew NAME signs it in again.")
        return 0
    return 1 if DEAD else 0


def auto_on():
    return AUTO_FLAG.exists()


def chosen_by_hand(file):
    """A switch typed by hand turns automatic switching off in the group of the account chosen, and says so: the machine
    stays there, also once that account runs out, until automatic switching is on again, which goes at once to the first
    account with room (Lucas, 2026-12-16). The hook and the watch go as with claude-switch auto off, unless the other
    group rotates."""
    global CHANGED
    use_group(group_of(file))
    if not auto_on():
        return
    AUTO_FLAG.unlink(missing_ok=True)
    HOLD.unlink(missing_ok=True)
    CHANGED = True
    if not any_auto():
        if hook_in_settings():
            set_auto_hook(False)
        watch_enable(False)
    print(f"Automatic switching{in_group()} is off now, since you chose {read_account(file).label} yourself: "
          "claude-switch auto on turns it on again.")


def held_file():
    """The account a switch typed by hand holds, while automatic switching is on and the 5-hour limit doesn't count: one
    made before a switch by hand turned automatic switching off, which stays until its account runs out. None when none
    does or it's gone."""
    if not auto_on() or FIVE_HOUR_FLAG.exists():
        return None
    try:
        name = HOLD.read_text(encoding="utf-8").splitlines()[0].strip()
    except (OSError, IndexError):
        return None
    file = STORE / name
    return file if name and pathlib.Path(name).name == name and file.is_file() else None


def let_go():
    """Lets go of the account a switch typed by hand holds, and puts the machine on the best account with room."""
    held = held_file()
    if held is None:
        return
    HOLD.unlink(missing_ok=True)
    print(f"{read_account(held).label} no longer holds the machine: automatic switching takes over again.")
    route_and_say(apply=True)


def notify(title, body):
    """A desktop notification of an automatic switch."""
    show_notification(title, body)


def shell_word(text):
    """TEXT as bash's printf %q writes it, which the shell that runs a hook reads back as one word."""
    if not text:
        return "''"
    return "".join(char if re.fullmatch(r"[\w@%+=:,./-]", char, re.ASCII) else "\\" + char for char in text)


def hook_handler():
    """The StopFailure hook of this claude-switch, as auto on writes it. Claude Code runs it in the background when a
    turn ends on a limit, and its exit 2 wakes the session. Elsewhere it's a command line for the shell. On Windows
    Python runs hook.py, which runs this script, with no shell between: the hooks reference says a .cmd can't be started
    that way, and a command line goes to Git Bash or PowerShell, whichever is there. pyw.exe, the launcher the tasks of
    install.ps1 use, opens no console window. Without hook.py it runs this script itself: Python exits 2 for a file that
    isn't there, which would wake the session at each limit, for nothing."""
    if not WINDOWS:
        return {"type": "command", "command": f"{shell_word(str(SELF))} hook", "asyncRewake": True, "timeout": 120}
    script = HOOK_HELPER if HOOK_HELPER.is_file() else SELF
    return {"type": "command", **windowless(script, "hook"), "asyncRewake": True, "timeout": 120}


def windowless(script, *arguments):
    """Windows: the program and the arguments of a hook that runs SCRIPT with ARGUMENTS in Python, no console window
    with it."""
    launcher = shutil.which("pyw.exe")
    if launcher:
        return {"command": launcher, "args": ["-3", "-I", str(script), *arguments]}
    python = pathlib.Path(sys.executable).with_name("pythonw.exe")
    return {"command": str(python) if python.is_file() else sys.executable, "args": ["-I", str(script), *arguments]}


def waiter_entry():
    """The hook entry of the waiter, as set_auto_hook writes it at the start of each session and at the end of each
    turn, in the background and waking the session when it exits 2. None when the waiter isn't installed."""
    if not WAKE_HELPER.is_file():
        return None
    run = windowless(WAKE_HELPER) if WINDOWS else {"command": shell_word(str(WAKE_HELPER))}
    return {"hooks": [{"type": "command", **run, "asyncRewake": True, "timeout": WAKE_TIMEOUT}]}


def own_hook(entry):
    """True for a StopFailure entry that runs claude-switch hook, whatever path it was installed at: a command line that
    ends in hook, or a program whose arguments do, with claude-switch in the program or its arguments."""
    hooks = entry.get("hooks") if isinstance(entry, dict) else None
    for hook in hooks if isinstance(hooks, list) else []:
        command = hook.get("command") if isinstance(hook, dict) else None
        arguments = hook.get("args") if isinstance(hook, dict) else None
        if isinstance(command, str) and command.endswith(" hook") and "claude-switch" in command:
            return True
        if isinstance(arguments, list) and arguments[-1:] == ["hook"] \
                and any(isinstance(part, str) and "claude-switch" in part for part in [command, *arguments]):
            return True
    return False


def own_wake(entry):
    """True for a hook entry that runs claude-switch's waiter, whatever path it was installed at: share/wake.sh as a
    command line, or wake.py as the last argument of a program."""
    hooks = entry.get("hooks") if isinstance(entry, dict) else None
    for hook in hooks if isinstance(hooks, list) else []:
        command, arguments = dig(hook, "command"), dig(hook, "args")
        if isinstance(command, str) and command.endswith("claude-switch/wake.sh"):
            return True
        if isinstance(arguments, list) and arguments and isinstance(arguments[-1], str) \
                and re.search(r"claude-switch[\\/]wake\.py$", arguments[-1]):
            return True
    return False


# The events that run the waiter: the start of each session and the end of each turn.
WAKE_EVENTS = ("SessionStart", "Stop")


def hook_entries(settings, event):
    """The hook entries of EVENT in SETTINGS, [] when there are none."""
    entries = dig(settings, "hooks", event)
    return entries if isinstance(entries, list) else []


def hook_in_settings():
    """True when settings.json holds a StopFailure hook of claude-switch."""
    return any(own_hook(entry) for entry in hook_entries(settings_data(), "StopFailure"))


def hook_current():
    """True when the hooks are the ones of this claude-switch, as set_auto_hook writes them: its StopFailure hook, and
    the waiter's once at the start of each session and once at the end of each turn, where it's installed. The wait of a
    request too, whatever value of the user's it has."""
    settings, wanted, waiter = settings_data(), hook_handler(), waiter_entry()

    def ours(entry):
        hooks = entry.get("hooks") if isinstance(entry, dict) else None
        return isinstance(hooks, list) and len(hooks) == 1 and isinstance(hooks[0], dict) \
            and entry.get("matcher") == HOOK_MATCHER and hooks[0].get("asyncRewake") is True \
            and hooks[0].get("command") == wanted["command"] and hooks[0].get("args") == wanted.get("args")

    return any(ours(entry) for entry in hook_entries(settings, "StopFailure")) \
        and alt(settings_env().get(LIMIT_WAIT), "") != "" \
        and all([entry for entry in hook_entries(settings, event) if own_wake(entry)]
                == ([] if waiter is None else [waiter]) for event in WAKE_EVENTS)


def wake_in_settings():
    """True when settings.json holds the hooks of the waiter, or the waiter isn't installed."""
    settings = settings_data()
    return not WAKE_HELPER.is_file() or all(any(own_wake(entry) for entry in hook_entries(settings, event))
                                            for event in WAKE_EVENTS)


def set_auto_hook(on):
    """Adds the hooks of claude-switch to settings.json, or takes them out. Claude Code runs the StopFailure hook in the
    background when a turn ends on a limit, and its exit 2 wakes the session. It runs the waiter in the background at
    the start of each session and at the end of each turn, where it waits for /after-switch. Other hooks stay. A request
    doesn't wait out a limit then, see LIMIT_WAIT, but where the user said how long."""
    settings = settings_to_change()
    hooks = alt(dig(settings, "hooks"), {}) if isinstance(settings, dict) else None
    env = alt(dig(settings, "env"), {}) if isinstance(settings, dict) else None
    if not isinstance(hooks, dict) or not isinstance(env, dict):
        die("~/.claude/settings.json can't be read as JSON, nothing changed.")
    waiter = waiter_entry() if on else None
    for event, own, entry in (("StopFailure", own_hook, {"matcher": HOOK_MATCHER, "hooks": [hook_handler()]}
                               if on else None), *((event, own_wake, waiter) for event in WAKE_EVENTS)):
        # A value of an event that is no list is the user's to mend.
        if not isinstance(hooks.get(event, []), list):
            continue
        entries = [kept for kept in hooks.get(event, []) if not own(kept)] + ([] if entry is None else [entry])
        if entries:
            hooks[event] = entries
        else:
            hooks.pop(event, None)
    if on and alt(env.get(LIMIT_WAIT), "") == "":
        env[LIMIT_WAIT] = LIMIT_WAIT_MS
    elif not on and env.get(LIMIT_WAIT) == LIMIT_WAIT_MS:
        del env[LIMIT_WAIT]
    for key, value in (("hooks", hooks), ("env", env)):
        if value:
            settings[key] = value
        else:
            settings.pop(key, None)
    write_settings(settings)


def refresh_hooks():
    """Brings the hooks an older claude-switch wrote up to date, the waiter's with them, while its StopFailure hook is
    there: taken out with it by hand, they stay out. A settings.json this user can't write, or that isn't JSON,
    stays."""
    if hook_in_settings() and not hook_current() and settings_free():
        with contextlib.suppress(SystemExit):
            set_auto_hook(True)


def auto_order():
    """The order the kinds of account rank in, as words: ultra key max by default."""
    with contextlib.suppress(OSError, IndexError):
        order = ORDER_FILE.read_text(encoding="utf-8").splitlines()[0].split()
        if order:
            return order
    return list(DEFAULT_ORDER)


def order_text():
    """The same, as a person reads it."""
    words = {"ultra": "Ultra subscriptions", "key": "API and gateway keys", "max": "Max and the other plans"}
    return ", then ".join(words[kind] for kind in auto_order() if kind in words)


def set_auto_order(kinds):
    """Puts KINDS first, in that order, and the kinds left out after them in the default order."""
    order = []
    for kind in kinds:
        kind = kind.lower()
        kind = "key" if kind == "api" else kind
        if kind not in DEFAULT_ORDER:
            die(f"{kind} is not a kind of account: ultra, max or key.")
        if kind in order:
            die(f"{kind} is twice in the order.")
        order.append(kind)
    order += [kind for kind in DEFAULT_ORDER if kind not in order]
    make_store()
    make_group_dir()
    write_text(ORDER_FILE, " ".join(order) + "\n")


def window_flag():
    """--five-hour for usage.py while the 5-hour limit counts, nothing otherwise."""
    return ["--five-hour"] if FIVE_HOUR_FLAG.exists() else []


def saved_names(saved=None):
    """The lines of an order of your own, the group's or the one in SAVED, that name an account kept here, in its order.
    A name with a / in it, or on Windows a \\ or a drive, names none. UTF-8, and a last line without its newline, as an
    editor may leave it, counts too."""
    try:
        lines = pathlib.Path(saved or ACCOUNT_ORDER).read_text(encoding="utf-8-sig").splitlines()
    except (OSError, ValueError):
        return []
    return [name for name in lines
            if name.endswith(".json") and "/" not in name and pathlib.Path(name).name == name
            and (STORE / name).is_file()]


def own_order(saved=None):
    """True while an order of your own, the group's or the one in SAVED, names an account kept here."""
    return bool(saved_names(saved))


def ordered_accounts():
    """The account files of the group in the order automatic switching takes the first with room from, which list and
    the prompt show: the accounts an order of your own names first, then as usage.py ranks them. Without usage.py, the
    others follow in the order of their files."""
    files = list(GROUP_FILES)
    if files and helper_command(USAGE_HELPER) is not None:
        active = active_file()
        output = usage_helper("order", *(["--active", active] if active is not None else []), "--order",
                              ",".join(auto_order()), "--saved", ACCOUNT_ORDER, *files)[1]
        ordered = [pathlib.Path(line) for line in output.splitlines() if line]
        if len(ordered) == len(files):
            return ordered
    ordered = []
    for name in saved_names():
        if STORE / name not in ordered and STORE / name in files:
            ordered.append(STORE / name)
    return ordered + [file for file in files if file not in ordered]


def save_order(files):
    """Keeps the accounts FILES as an order of your own, by the names of their files."""
    make_store()
    make_group_dir()
    write_text(ACCOUNT_ORDER, "".join(f"{pathlib.Path(file).name}\n" for file in files))


def comes_last(file):
    """An account somebody adds goes to the end of the order of its group. The accounts there keep the order rotation
    takes them in at this moment, and that order is the group's own from then on, so the machine moves to the new one
    only once none before it has room. It goes behind the fallbacks added last too, which the order names then.
    Nothing to order where the kinds were chosen, which rank the new one too, nor for a fallback added now. The group
    and the accounts of the caller stay as they were."""
    global GROUP_FILES
    before, files = GROUP, GROUP_FILES
    group = group_of(file)
    use_group(group)
    try:
        # A name left behind by an account removed before would give the new one its old place.
        forget_in_group(group, file.name)
        if dig(load_or_none(file), "last") is True or (ORDER_FILE.is_file() and not own_order()):
            return
        GROUP_FILES = [other for other in GROUP_FILES if other != file]
        if not GROUP_FILES:
            return
        save_order(ordered_accounts() + [file])
    finally:
        group_settings(before)
        GROUP_FILES = files


def ranking_words(file, new):
    """What automatic switching does with the account FILE of the group, just added with NEW or signed in again: it puts
    a new one after the others where it is behind all of them. Where the kinds alone rank, its place hangs on what it
    has left, which is not read yet."""
    if new and (not ORDER_FILE.is_file() or own_order()):
        ordered = ordered_accounts()
        if len(ordered) > 1 and ordered[-1] == file:
            return "puts it after the others"
    return "ranks it with the others"


def order_names(files):
    """The accounts FILES as a person reads them: work, then personal, then team-gw."""
    return ", then ".join(read_account(file).label for file in files)


def order_settings():
    """What an order of your own and the order of the kinds of the group hold, to tell whether a command changed
    them."""
    texts = []
    for path in (ACCOUNT_ORDER, ORDER_FILE):
        try:
            texts.append(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            texts.append(None)
    return texts


def cmd_order(arguments):
    """Prints the order automatic switching takes the accounts of the group in, or puts the accounts NAME... first, in
    that order, the others after them in the order they had, and keeps that as an order of your own. With --by-kind,
    goes back to the order by kind, the kinds KIND... first.
    [--group GROUP] [NAME...] | [--group GROUP] --by-kind [KIND...]"""
    global ANSWER, CHANGED
    usage_text = "Usage: claude-switch order [--group GROUP] [NAME...] or --by-kind [KIND...]"
    names, by_kind = [], False
    while arguments:
        if arguments[0] == "--group":
            if len(arguments) < 2:
                fail("usage", usage_text)
            require_group(arguments[1])
            use_group(arguments[1])
            arguments = arguments[2:]
        elif arguments[0] == "--by-kind":
            by_kind = True
            arguments = arguments[1:]
        elif arguments[0].startswith("-"):
            fail("usage", usage_text)
        else:
            names.append(arguments[0])
            arguments = arguments[1:]
    before = order_settings()
    if by_kind:
        if len(names) > 3:
            fail("usage", "Usage: claude-switch order --by-kind [KIND...], a KIND is ultra, max or key.")
        # Without a kind too it is a choice, kept so that the next account added doesn't fix the order again.
        if names or not ORDER_FILE.is_file():
            set_auto_order(names)
        ACCOUNT_ORDER.unlink(missing_ok=True)
        CHANGED = CHANGED or order_settings() != before
        ordered = ordered_accounts()
        print(f"Automatic switching{in_group()} ranks the accounts by kind, in this order: {order_text()}.")
    else:
        ordered = ordered_accounts()
        if not ordered:
            print(f"There is no account{in_group()} yet. Add one with: claude-switch login")
        elif not names:
            if own_order():
                print(f"Automatic switching takes the first account with room in your order: {order_names(ordered)}.")
            else:
                print("Automatic switching takes the first account with room in this order, by kind: "
                      f"{order_names(ordered)}.")
        else:
            new = []
            for name in names:
                file = require_account(name.strip())
                if group_of(file) != GROUP:
                    fail("invalid", f"{name} is not an account of the group {GROUP}.")
                if file in new:
                    fail("invalid", f"{name} is twice in the order.")
                new.append(file)
            new += [file for file in ordered if file not in new]
            save_order(new)
            CHANGED = CHANGED or order_settings() != before
            ordered = new
            print(f"Automatic switching takes the first account with room in your order now: {order_names(new)}.")
    if JSON:
        ANSWER = {"group": group_state(GROUP), "accounts": ids_of(ordered)}
    if CHANGED and GROUP == ACTIVE_GROUP and auto_on() and not route(apply=True):
        say_no_room()


def five_hour_setting(arguments):
    """Turns the 5-hour limit on or off for automatic switching in the group, or says how it stands. [on|off]"""
    global CHANGED
    if len(arguments) > 1:
        fail("usage", "Usage: claude-switch auto 5-hour [on|off]")
    setting = arguments[0] if arguments else ""
    if setting == "":
        if FIVE_HOUR_FLAG.exists():
            print("The 5-hour limit counts: an account that used up its 5 hours waits until they reset.")
        else:
            print("Only the weekly limit counts. Count the 5-hour limit too with: claude-switch auto 5-hour on")
        return
    if setting == "on":
        make_store()
        make_group_dir()
        CHANGED = CHANGED or not FIVE_HOUR_FLAG.exists()
        write_text(FIVE_HOUR_FLAG, "")
        print("The 5-hour limit counts now: an account that used up its 5 hours waits until they reset.")
    elif setting == "off":
        CHANGED = CHANGED or FIVE_HOUR_FLAG.exists()
        FIVE_HOUR_FLAG.unlink(missing_ok=True)
        print("Only the weekly limit counts now.")
    else:
        fail("usage", "Usage: claude-switch auto 5-hour [on|off]")
    if not auto_on():
        print(f"Automatic switching{in_group()} is off: claude-switch auto on turns it on.")
    elif GROUP == ACTIVE_GROUP and not route():
        say_no_room()


def watch_enable(on):
    """Starts or stops the watch, True when that went: its systemd timer, or on Windows the scheduled task install.ps1
    registers."""
    if DRY:
        return True
    if WINDOWS:
        command = [shutil.which("schtasks") or "schtasks", "/Change", "/TN", WATCH_TASK,
                   "/ENABLE" if on else "/DISABLE"]
    else:
        command = ["systemctl", "--user", "enable" if on else "disable", "--now", WATCH_TIMER]
    try:
        return subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              creationflags=NO_WINDOW, timeout=60).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def cmd_auto(arguments):
    """Turns automatic switching on or off in the group, says how it stands, sets the order of the kinds, or the 5-hour
    limit. With --json it answers where the group stands. [--group GROUP] [on|off|order [KIND...]|5-hour [on|off]]"""
    global ANSWER
    usage_text = "Usage: claude-switch auto [--group GROUP] [on|off|order [KIND...]|5-hour [on|off]]"
    rest = []
    while arguments:
        if arguments[0] == "--group":
            if len(arguments) < 2:
                fail("usage", usage_text)
            require_group(arguments[1])
            use_group(arguments[1])
            arguments = arguments[2:]
        elif arguments[0] == "--now":
            # auto on moves the machine at once anyway: --now lets a program call every switch alike.
            arguments = arguments[1:]
        else:
            rest.append(arguments[0])
            arguments = arguments[1:]
    arguments = rest
    first = arguments[0] if arguments else ""
    if first not in ("order", "5-hour", "5h") and len(arguments) > 1:
        fail("usage", usage_text)
    try:
        auto_step(first, arguments)
    finally:
        if JSON:
            ANSWER = {"group": group_state(GROUP)}


def auto_step(first, arguments):
    """What cmd_auto does with its arguments once it knows its group."""
    global CHANGED
    if first == "":
        auto_status()
    elif first == "order":
        kinds = arguments[1:]
        if len(kinds) > 3:
            die("Usage: claude-switch auto order [KIND...], a KIND is ultra, max or key.")
        if not kinds and own_order():
            print(f"Automatic switching takes the first account with room in your order: "
                  f"{order_names(ordered_accounts())}.")
            return
        if not kinds:
            print(f"Automatic switching ranks the accounts in this order: {order_text()}.")
            return
        set_auto_order(kinds)
        if own_order():
            print(f"Automatic switching ranks the accounts by kind again, in this order now: {order_text()}.")
        else:
            print(f"Automatic switching ranks the accounts in this order now: {order_text()}.")
        # The kinds take the place of an order of your own.
        ACCOUNT_ORDER.unlink(missing_ok=True)
        if auto_on() and not route(apply=True):
            say_no_room()
    elif first in ("5-hour", "5h"):
        five_hour_setting(arguments[1:])
    elif first == "on":
        if helper_command(USAGE_HELPER) is None:
            die(f"usage.py is not in ~/.local/share/claude-switch, run {'install.ps1' if WINDOWS else 'install.sh'} "
                "first.")
        make_store()
        make_group_dir()
        CHANGED = CHANGED or not AUTO_FLAG.exists()
        if not hook_current():
            set_auto_hook(True)
        if not DRY:
            usage_helper("remote", "bind")
        write_text(AUTO_FLAG, "")
        HOLD.unlink(missing_ok=True)
        if not watch_enable(True):
            if WINDOWS:
                warn(f"The task {WATCH_TASK} didn't start, so only a limit a session meets switches. install.ps1 "
                     f"registers it, then: schtasks /Change /TN {WATCH_TASK} /ENABLE")
            else:
                warn(f"{WATCH_TIMER} didn't start, so only a limit a session meets switches. Start it with: "
                     f"systemctl --user enable --now {WATCH_TIMER}")
        print(f"Automatic switching is on{in_group()}: the machine goes to the best account with room, every 5 minutes "
              "while a session is open and as soon as a session meets a limit.")
        # Only the group the machine is on rotates, at once, keeping each session's model (R11').
        if GROUP == ACTIVE_GROUP:
            route_and_say(apply=True)
    elif first == "off":
        CHANGED = CHANGED or AUTO_FLAG.exists()
        AUTO_FLAG.unlink(missing_ok=True)
        HOLD.unlink(missing_ok=True)
        # The hook and the watch stay while another group rotates.
        if not any_auto():
            if hook_in_settings():
                set_auto_hook(False)
            watch_enable(False)
        print(f"Automatic switching{in_group()} is off.")
    else:
        fail("usage", "Usage: claude-switch auto [on|off|order [KIND...]|5-hour [on|off]]")


def usage_helper(*arguments):
    """What usage.py says to ARGUMENTS, as (status, output), 127 when it is not installed. Its errors go nowhere."""
    command = helper_command(USAGE_HELPER)
    if command is None:
        return 127, ""
    try:
        result = subprocess.run(command + [str(argument) for argument in arguments], stdin=subprocess.DEVNULL,
                                capture_output=True, creationflags=NO_WINDOW, timeout=300)
    except (OSError, subprocess.TimeoutExpired):
        return 127, ""
    return result.returncode, result.stdout.decode("utf-8", "replace")


def best_of(files, hold=None, active=None):
    """The account of FILES the machine should be on, the one HOLD names while it has room, None when none has
    room: the first with room in an order of your own, else ACTIVE, the account the machine is on, goes before the
    others of its kind while it has room. With the 5-hour limit counted, an account whose 5 hours are used up has
    none."""
    status, output = usage_helper("best", *(["--hold", hold] if hold is not None else []),
                                  *(["--active", active] if active is not None else []), "--order",
                                  ",".join(auto_order()), "--saved", ACCOUNT_ORDER, *window_flag(), *files)
    lines = output.splitlines()
    return pathlib.Path(lines[0]) if status == 0 and lines else None


def auto_status():
    if not auto_on():
        print("Automatic switching is off. Turn it on with: claude-switch auto on")
        return
    print("Automatic switching is on: the machine goes to the best account with room, every 5 minutes while a session "
          "is open and as soon as a session meets a limit.")
    if own_order():
        print(f"It takes the first account with room in your order: {order_names(ordered_accounts())}.")
    else:
        print(f"It ranks the accounts in this order: {order_text()}.")
    if FIVE_HOUR_FLAG.exists():
        print("The 5-hour limit counts too: an account that used up its 5 hours waits until they reset.")
    else:
        print("Only the weekly limit counts: claude-switch auto 5-hour on counts the 5-hour limit too.")
    if not hook_in_settings():
        warn("~/.claude/settings.json lost the hook that moves a session on: claude-switch auto on puts it back.")
    if not wake_in_settings():
        warn("~/.claude/settings.json lost the hooks that hand /after-switch to each session: claude-switch auto on "
             "puts them back.")
    held = held_file()
    if held is not None:
        print(f"{read_account(held).label} was chosen by hand, it stays until it runs out.")
    renew_live()
    files = list(GROUP_FILES)
    usage_helper("read", "--timeout", "5", *window_flag(), *files)
    active = active_file()
    best = best_of(files, active=active) if files else None
    if best is not None:
        print(f"The best account with room now is {read_account(best).label}.")
        waiting = remote_holds(best, active) if best != active else None
        if waiting:
            print(f"It waits to go there while Remote Control is on in {waiting}, where a switch would take it for "
                  "good.")
    else:
        say_no_room()


def nothing_left():
    """Once a day at most: every account is out."""
    status, first = usage_helper("first", *window_flag(), *GROUP_FILES)
    first = first.strip() if status == 0 else ""
    notify_once("nothing", "No Claude account has room", f"The first to have room again: {first}." if first else "")


def desktop_busy(best, active):
    """The Code sessions of Claude Desktop in the middle of a turn, which a move from ACTIVE to BEST would cut when it
    restarts Desktop: only when BEST is a claude.ai account, which Desktop follows, and while ACTIVE still has room, so
    the move can wait. A hook's move, from an account that met its limit, never waits. None when there are none."""
    if active is None or is_key(best) or helper_command(USAGE_HELPER) is None or best == live_file():
        return None
    if usage_helper("why", *window_flag(), active)[0] == 0:
        return None
    status, output = usage_helper("busy")
    names = [name for name in output.splitlines() if name]
    return ", ".join(names) if status == 0 and names else None


def remote_holds(best, active):
    """The sessions a move from ACTIVE to BEST would take Remote Control from for good, the ones nothing can reach:
    outside tmux without the claude-switch-remote service, and on Windows those of Claude Desktop or of a terminal
    whose console can't be read. Every one when BEST is a long-lived token, where Remote Control can't run at all. Only
    when BEST is another claude.ai account or a long-lived token and ACTIVE still has room, so the move isn't needed,
    and only while the 5-hour limit doesn't count. None when there are none."""
    if active is None or helper_command(USAGE_HELPER) is None:
        return None
    every = is_token(best)
    if not every and (is_key(best) or best == live_file()):
        return None
    # With the 5-hour limit counted, the machine goes back to an account once its 5 hours are back, even when Remote
    # Control goes with it from those sessions.
    if FIVE_HOUR_FLAG.exists():
        return None
    if usage_helper("why", *window_flag(), active)[0] == 0:
        return None
    status, output = usage_helper("remote", "held", *(["--all"] if every else []))
    names = [name for name in output.splitlines() if name]
    return ", ".join(names) if status == 0 and names else None


def trim_log():
    """The log of automatic switching keeps its last 2000 lines once it passes 1 MB. Only before a run opens it: a run
    that writes to it would go on writing to the file the trim replaces."""
    with contextlib.suppress(OSError):
        if AUTO_LOG.stat().st_size > 1048576:
            lines = AUTO_LOG.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
            write_text(AUTO_LOG, "".join(lines[-2000:]))


@contextlib.contextmanager
def to_log():
    """What claude-switch and its helpers say goes to ~/.claude-accounts/.auto.log meanwhile, as all a hook says but its
    last sentence does."""
    global LOGGING
    if LOGGING is not None:
        yield
        return
    make_store()
    saved = sys.stdout, sys.stderr
    for stream in saved:
        with contextlib.suppress(Exception):
            stream.flush()
    with open(AUTO_LOG, "a", encoding="utf-8", errors="replace", buffering=1) as log:
        sys.stdout = sys.stderr = LOGGING = log
        try:
            yield
        finally:
            LOGGING = None
            sys.stdout, sys.stderr = saved


def route(apply=False):
    """Puts the machine on the best account that has room, the first in its order whatever models it serves, when the
    active one isn't that account, and says so. ROUTED_TO and ROUTED_WHY tell where it went and why, ROUTED_HELD the
    sessions it stays for. A move writes the default of the account it goes to, as a switch by hand does, and each
    running session keeps its model (dev-ai's model sets, R8', R9'; Lucas, 2026-12-17). Where the machine stays nothing
    changes, but with APPLY on an account held by hand, which takes its model. False when no account has room (R13')."""
    global AUTO, DESKTOP_KEPT, ROUTED_TO, ROUTED_WHY, ROUTED_HELD, ROUTED_BUSY
    ROUTED_TO = ROUTED_WHY = ROUTED_HELD = ROUTED_BUSY = ""
    DESKTOP_KEPT = False
    # A group without an account has nothing to go to, and nothing to say about it.
    files = list(GROUP_FILES)
    if not files:
        return False
    renew_live()
    active = active_file()
    # Younger than the 5 minutes between two runs of the task, so each run reads.
    usage_helper("read", "--max-age", "240", "--timeout", "10", *window_flag(), *files)
    drop_wrong_backups()
    hold = held_file()
    if FIVE_HOUR_FLAG.exists():
        # A hold from before the 5-hour limit counted goes, so it doesn't come back if the limit stops counting.
        HOLD.unlink(missing_ok=True)
    best = best_of(files, hold, active)
    if best is None:
        nothing_left()
        return False
    # A hold ends with its account's room. One on a backup goes to the account it backs up once that one can take
    # requests again, see usage.py best: the choice of that subscription by hand stays.
    if hold is not None and best != hold:
        if backs_up(hold, best):
            write_text(HOLD, f"{best.name}\n")
        else:
            HOLD.unlink(missing_ok=True)
    if best == active:
        # The model of an account chosen by hand where the machine stays; rotation changes nothing there (R11', R12').
        if apply and best == hold:
            apply_models(best)
        return True
    # A Code session of Claude Desktop in the middle of a turn would be cut by the restart: the better account waits
    # until it's done, the 5-hour return too, which a turn delays by minutes.
    ROUTED_BUSY = desktop_busy(best, active) or ""
    if ROUTED_BUSY:
        notify_once("desktop-busy", f"It stays on {read_account(active).label} for now",
                    f"{ROUTED_BUSY} is working in Claude Desktop, which a switch to {read_account(best).label} would "
                    "restart. It moves on once the turn ends.")
        return True
    # Remote Control where nothing can bring it back goes for good with the account: the better account waits for
    # those sessions.
    ROUTED_HELD = remote_holds(best, active) or ""
    if ROUTED_HELD:
        staying, going = read_account(active).label, read_account(best).label
        notify_once("remote-held", f"It stays on {staying}",
                    f"Remote Control is on in {ROUTED_HELD}, where claude-switch can't bring it back after a switch to "
                    f"{going}. It moves on once they end, or once {staying} runs out.")
        return True
    ROUTED_TO = read_account(best).label
    if active is None:
        ROUTED_WHY = "no account was active"
    else:
        status, why = usage_helper("why", *window_flag(), active)
        if status == 0 and why.strip():
            ROUTED_WHY = f"{read_account(active).label} {why.strip()}"
        else:
            ROUTED_WHY = f"{ROUTED_TO} is the best account with room"
    AUTO = True
    try:
        with to_log():
            switch_to(best)
    finally:
        AUTO = False
    print(f"Switched to {ROUTED_TO}: {ROUTED_WHY}.")
    kept = ""
    if DESKTOP_KEPT and DESKTOP_LEFT.exists():
        kept = " Claude Desktop follows within 5 minutes, once none of its sessions is working."
    elif DESKTOP_KEPT:
        kept = (f" Claude Desktop stays on its account: close it and run claude-switch {quote(ROUTED_TO)} to bring it "
                "along.")
    notify(f"Switched to {ROUTED_TO}", f"{ROUTED_WHY}.{kept}")
    return True


def say_no_room():
    """What a route that failed says: no account has room."""
    print("No account has room now.")


def route_and_say(apply=False):
    """route(), and what came of it when the machine stays."""
    if not route(apply):
        say_no_room()
    elif not ROUTED_TO and active_file() is not None:
        active = active_file()
        if ROUTED_BUSY:
            print(f"It stays on {read_account(active).label} while {ROUTED_BUSY} works in Claude Desktop, which a "
                  "switch would restart.")
        elif ROUTED_HELD:
            print(f"It stays on {read_account(active).label} while Remote Control is on in {ROUTED_HELD}, where a "
                  "switch would take it for good.")
        elif held_file() == active:
            print(f"It stays on {read_account(active).label}, chosen by hand, until it runs out.")
        else:
            print(f"It stays on {read_account(active).label}, the best account with room.")


def cmd_watch(arguments):
    """The task runs this every 5 minutes. Without automatic switching or an open session it never gets here, and its
    options are checked before the store is held. Another run may have moved the machine to a group where it's off
    while this one waited for the store."""
    if not auto_on():
        return
    trim_log()
    refresh_hooks()
    learn_models()
    route()
    if not ROUTED_TO:
        desktop_catches_up()
        go_on_again()


def desktop_catches_up():
    """Brings Claude Desktop along after an automatic switch that left it behind, one a limit in a Code session of
    Desktop made above all: the hook runs inside Desktop, which closing it would end, and where only Desktop runs every
    limit is met there. The watch runs outside. It waits while a Code session of Desktop is in the middle of a turn, and
    tries once for each such switch, so a Desktop that can't follow isn't restarted every 5 minutes. A key or a
    long-lived token in use leaves Desktop where it is."""
    global AUTO, DESKTOP_KEPT
    active = active_file()
    if DRY or not DESKTOP_LEFT.exists() or active is None or is_key(active) or usage_helper("busy")[0] == 0:
        return
    label = read_account(active).label
    DESKTOP_KEPT = False
    AUTO = True
    try:
        with to_log():
            moved = desktop_switch(active, label)
    finally:
        AUTO = False
        DESKTOP_LEFT.unlink(missing_ok=True)
    if DESKTOP_KEPT:
        print(f"Claude Desktop stays on its account, not {label}.")
        notify(f"Claude Desktop is not on {label}",
               f"Close it and run claude-switch {quote(label)} to bring it along.")
    elif moved:
        print(f"Claude Desktop follows to {label}.")
        notify(f"Claude Desktop follows to {label}", "It stayed behind at the last switch.")


def go_on_again():
    """The sessions a limit stopped go on once the account the machine stays on has room again, as after a switch: see
    usage.py remote again."""
    active = active_file()
    if active is not None and not DRY and usage_helper("remote", "again", f"--account={active}")[0] == 0:
        remote_follow()


def learn_models():
    """What each tier of Claude Code resolves to on Anthropic's own accounts, from what its running sessions asked for
    since the last switch, while the machine is on such an account: see usage.py learn."""
    active = active_file()
    if active is not None and not is_gateway(active):
        usage_helper("learn", "--since", str(switched_at()))


def switched_at():
    """From when the sessions ask the account of the last switch, in milliseconds, 0 when nothing says."""
    try:
        return int(SWITCHED.read_text(encoding="utf-8").strip() or 0)
    except (OSError, ValueError):
        return 0


def may_wake(session):
    """A session is woken 3 times in 10 minutes at most, so one every account refuses doesn't loop."""
    if not session:
        return True
    since = now_ms() - 600000
    return sum(1 for moment in woken_at(session) if moment > since) < 3


def woken_at(session):
    """When the session was woken, in milliseconds, the last time last."""
    try:
        return [int(moment) for moment in (WOKEN / session).read_text(encoding="utf-8").split() if moment.isdigit()]
    except (OSError, ValueError):
        return []


def note_wake(session):
    if not session:
        return
    WOKEN.mkdir(parents=True, exist_ok=True)
    for old in WOKEN.iterdir():
        with contextlib.suppress(OSError):
            if old.is_file() and time.time() - old.stat().st_mtime > 86400:
                old.unlink()
    with open(WOKEN / session, "a", encoding="utf-8") as handle:
        handle.write(f"{now_ms()}\n")


def iso_ms(value):
    """The time an ISO 8601 date names, in milliseconds, None when it names none."""
    if not isinstance(value, str) or not value.strip():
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


def tail_lines(path, count):
    """The last COUNT lines of PATH, read from its end."""
    with open(path, "rb") as handle:
        handle.seek(0, os.SEEK_END)
        handle.seek(max(0, handle.tell() - 262144))
        return handle.read().decode("utf-8", "replace").splitlines()[-count:]


def asked_at(transcript):
    """When the request of the session that failed went out, in milliseconds, on the account of that moment, one the
    machine may have left while it was under way: the entry before the API error its transcript ends on, when that one
    is from the last minute. None where the transcript doesn't say."""
    entries = []
    with contextlib.suppress(OSError):
        for line in tail_lines(transcript, 50) if transcript else []:
            with contextlib.suppress(ValueError):
                entry = json.loads(line)
                if isinstance(entry, dict) and entry.get("isSidechain") is not True \
                        and isinstance(entry.get("timestamp"), str) \
                        and entry.get("type") in ("api-request", "user", "assistant"):
                    entries.append(entry)
    failed = next((at for at in reversed(range(len(entries))) if entries[at].get("isApiErrorMessage") is True), None)
    when = iso_ms(entries[failed]["timestamp"]) if failed is not None else None
    if when is None or when <= STARTED - 60000:
        return None
    return (iso_ms(entries[failed - 1]["timestamp"]) if failed > 0 else None) or when


def named_key(text):
    """The last 4 characters of the key a gateway's error names, as LiteLLM writes it: sk-...wxyz. None when it names
    none."""
    match = NAMED_KEY.search(text)
    return match.group(1) if match else None


def token_ends_with(file, tail):
    """True when the token of the key account FILE ends with TAIL. A claude.ai account has none."""
    token = key_token(key_set(dig(load_or_none(file), "env")))
    return isinstance(token, str) and token != "" and token.endswith(tail)


def cmd_hook(arguments):
    """Claude Code runs this when a turn ends on an API error, in the background, with the error on stdin. When the
    active account met a limit, the machine moves to the best account with room, and exit 2 wakes the session with a
    sentence on stderr for Claude, which sends its request again. claude-switch says the rest in
    ~/.claude-accounts/.auto.log, since Claude reads the hook's stderr."""
    raw = sys.stdin.buffer.read(1048576) if sys.stdin is not None else b""
    if not auto_on():
        return 0
    try:
        data = json.loads(raw.decode("utf-8-sig", "replace"))
    except ValueError:
        data = {}
    data = data if isinstance(data, dict) else {}
    error = data.get("error") if isinstance(data.get("error"), str) else ""
    text = " ".join(value for value in (data.get("last_assistant_message"), data.get("error_details"))
                    if isinstance(value, str))
    if error in ("rate_limit", "billing_error", "authentication_failed", "oauth_org_not_allowed", "account_on_hold"):
        reason = error
    elif error == "unknown":
        # A gateway's budget comes back as an unknown error, only its words tell it.
        if not BUDGET_WORDS.search(text.lower()):
            return 0
        reason = "budget"
    else:
        return 0
    session = re.sub(r"[^A-Za-z0-9-]", "", data.get("session_id") if isinstance(data.get("session_id"), str) else "")
    if not may_wake(session):
        return 0
    active = active_file()
    if active is None:
        return 0
    asked = asked_at(data.get("transcript_path") if isinstance(data.get("transcript_path"), str) else "")
    named = named_key(text)
    if switched_at() > (STARTED - 1500 if asked is None else asked):
        # The machine moved after the request went out, by another session's hook or by hand: the limit is the one of
        # the account it left.
        message = f"claude-switch has moved this machine to {read_account(active).label} since the request went out."
    elif named is not None and not token_ends_with(active, named):
        # The gateway names the key it refused, and that isn't the active one: the request went out before the session
        # took in a switch. The key it names is refused, never the active account.
        for file in accounts():
            if file != active and is_key(file) and token_ends_with(file, named):
                usage_helper("refuse", file, reason, text)
        message = ("The request went out with a key this machine had left: claude-switch has it on "
                   f"{read_account(active).label}.")
    elif reason == "authentication_failed" and is_key(active) and "not logged in" in text.lower():
        # Not logged in: the session found no credential, so the key never went out. An API key Claude Code hasn't
        # approved does that, and a session can write ~/.claude.json over the approval. It is approved again, not
        # refused.
        approve_api_key(active)
        message = f"claude-switch let Claude Code use the key {read_account(active).label}."
    else:
        # A sign-in that ended is signed out already, for longer than any refusal.
        transcript = data.get("transcript_path") if isinstance(data.get("transcript_path"), str) else ""
        if not is_dead(load_or_none(active)) \
                and usage_helper("refuse", f"--transcript={transcript}", active, reason, text)[0] != 0:
            return 0
        learn_models()
        # Nothing has room: the watch wakes the session once an account has.
        if not route() or not ROUTED_TO:
            return 0
        message = f"claude-switch moved this machine to {ROUTED_TO}: {ROUTED_WHY}."
    # A session of Claude Desktop goes on with the login of Desktop, which only a restart of Desktop changes, and that
    # restart would end the session: woken, it would only meet the limit again.
    helper = helper_command(DESKTOP_HELPER)
    if helper is not None and run(helper + ["inside"]) == 0:
        print("The session runs in Claude Desktop, which keeps its account until it restarts: it is not woken.")
        return 0
    # The requests of its subagents fail together with its own, and each runs this hook: the session was woken since
    # they went out, and one turn is enough for them all.
    if session and asked is not None and max(woken_at(session)[-1:], default=0) > asked:
        return 0
    # Woken before, it would meet the limit of the account left again, which would pass for one of the account the
    # machine is on.
    wait_taken_in()
    note_wake(session)
    # In a terminal Claude Code opens a menu at a limit that resets more than 24 hours later, and the words wait behind
    # it. Claude Code can hold the turn the words start, too. A switch of this run remembered the session with the
    # others.
    if not ROUTED_TO and usage_helper("remote", "woken", f"--session={session}")[0] == 0:
        remote_follow()
    # Nobody reads the words of a session that ended with its turn, see hook_apart.
    with contextlib.suppress(OSError):
        print(f"{message} The request that failed can go out again now: carry on with the task where it stopped.",
              file=HOOK_ERR or sys.stderr, flush=True)
    return 2


def process_tools():
    """usage.py as a module, for what it tells of a process: next to this file, where the install puts both, else where
    it's installed. None when it's in neither place."""
    global PROCESS_TOOLS
    if PROCESS_TOOLS is None:
        path = next((path for path in (SELF.with_name("usage.py"), USAGE_HELPER) if path.is_file()), None)
        if path is None:
            return None
        spec = importlib.util.spec_from_file_location("usage", path)
        PROCESS_TOOLS = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(PROCESS_TOOLS)
    return PROCESS_TOOLS


def ends_with_its_turn():
    """True in the hook of a session that can end with its turn: a run of claude -p, or one a program of the Agent SDK
    gives its messages. One that goes on is a session a person attends in its terminal, or one a program shows a person
    as it's written, from messages it streams in, as Yep Anywhere does: wake.py tells them the same way. Not on Windows,
    where hook.py saw to it before this run."""
    if WINDOWS or os.environ.get("CLAUDE_CODE_SESSION_ATTENDED") != "0" \
            or os.environ.get("CLAUDE_CODE_ENTRYPOINT") == "claude-desktop":
        return False
    given, tools = os.environ.get("CLAUDE_PID") or "", process_tools()
    arguments = tools.arguments_of(int(given)) if tools is not None and given.isascii() and given.isdigit() else []
    if not arguments:
        return False
    streamed = "--input-format=stream-json" in arguments \
        or ("--input-format", "stream-json") in zip(arguments, arguments[1:])
    return not (streamed and "--include-partial-messages" in arguments)


def hook_apart():
    """As a session that ends with its turn ends on the error of it, Claude Code kills the hook it has just started,
    with the processes below it (2.1.358): the machine stayed on the account at its limit, one run after the other. So
    the work is done in a session of its own, before anything else, by a process whose parent is gone, as setsid -f has
    it, and what Claude Code started only waits for the words, for a session that goes on all the same. The exit status
    of the hook, None when it couldn't start. hook.py does this on Windows."""
    os.environ["CLAUDE_SWITCH_ALONE"] = "yes"
    worker = apart(["setsid", "-f", sys.executable, "-I", str(SELF), "hook"], stdin=sys.stdin, stdout=subprocess.PIPE)
    if worker is None:
        return None
    words = worker.stdout.read().decode("utf-8", "replace").strip()
    if not words:
        return 0
    print(words, file=sys.stderr, flush=True)
    return 2


def start_hook_log():
    """Claude reads what the hook says: everything but its last sentence goes to the log. In a run hook_apart started,
    that sentence goes to the standard output, for the hook that waits for it."""
    global HOOK_ERR, LOGGING
    make_store()
    trim_log()
    HOOK_ERR = sys.stdout if os.environ.get("CLAUDE_SWITCH_ALONE") else sys.stderr
    LOGGING = open(AUTO_LOG, "a", encoding="utf-8", errors="replace", buffering=1)
    sys.stdout = sys.stderr = LOGGING


def read_left():
    """Brings the readings of the accounts of the group up to date and fills LEFT_OF with what each has left."""
    LEFT_OF.clear()
    files = list(GROUP_FILES)
    if helper_command(USAGE_HELPER) is None or not files:
        return
    usage_helper("read", "--timeout", "5", *window_flag(), *files)
    # The list and its prompt say a link taken away themselves, with their notes.
    drop_wrong_backups(quiet=True)
    for line in usage_helper("left", *window_flag(), *files)[1].splitlines():
        file, tab, text = line.partition("\t")
        if tab:
            LEFT_OF[pathlib.Path(file)] = text


def cmd_list():
    renew_live(quiet=True)
    live = active_file()
    read_left()
    rows = [("ACCOUNT", "EMAIL", "PLAN", "UNTIL", "LEFT", " ")]
    for file in ordered_accounts():
        account = read_account(file)
        # A long-lived token kept as a backup names the account it backs up in place of its kind.
        backed = backed_label(file) if account.plan == "token" else None
        rows.append((account.label, f"backup of {backed}" if backed is not None else account.email, account.plan,
                     account.ends, LEFT_OF.get(file) or "-", "*" if file == live else " "))
    # A name, an email or a plan longer than its column widens it, so every row stays in line.
    widths = [max(least, *(len(row[column]) for row in rows)) for column, least in enumerate((28, 36, 6))]
    for label, email, plan, ends, left, marker in rows:
        print(f"{marker} {label:<{widths[0]}} {email:<{widths[1]}} {plan:<{widths[2]}} {ends:<11} {left}")
    # The accounts of the other group, which the list doesn't show.
    for group in existing_groups():
        count = len(group_files(group))
        if group != ACTIVE_GROUP and count:
            print(f"The group {group} keeps {count} accounts too: claude-switch group use {group} goes there.")
    note_dropped_backups()
    say_unreadable()
    remind_unkept_key()
    if live is not None:
        remind_overrides(live)
    remind_signins()


def say_unreadable():
    """Once, after the table of list or of the prompt: why an Anthropic API key has nothing in LEFT."""
    if "not readable" in LEFT_OF.values():
        print("The credit an Anthropic API key has left is not readable: the Billing page of the Claude Console shows "
              "it.")


def prompt_rename(file):
    """Asks the new name of the account FILE, Enter to keep the one it has."""
    try:
        new = input(f"New name for {read_account(file).label} (Enter to keep it): ")
    except EOFError:
        return
    if not new.strip():
        return
    try:
        lock_store()
        rename_account(file, new)
    except SystemExit as error:
        if error.code == 143:
            raise
    finally:
        unlock_store()


def prompt_delete(file):
    """Asks whether to delete the account FILE, no by default. A refusal ends the deletion, not the prompt."""
    try:
        answer = input(f"Delete {read_account(file).label}? [y/N] ")
    except EOFError:
        return
    if answer.strip() not in ("y", "Y", "yes", "Yes", "YES"):
        return
    try:
        lock_store()
        delete_account(file)
    except SystemExit as error:
        if error.code == 143:
            raise
    finally:
        unlock_store()


def prompt_signin(file, switch=False):
    """Signs the account FILE in again, or gives the key FILE a new token, as a claude-switch of its own, so a refusal
    ends that run and not the prompt. With SWITCH, the account was chosen to switch to: the machine goes to it once it's
    signed in, as nothing holds a renewed login otherwise."""
    label = read_account(file).label
    if is_key(file):
        command = ["key", "renew", label]
    else:
        if switch:
            try:
                answer = input(f"{label} is signed out. Sign in again now? [Y/n] ")
            except EOFError:
                return
            if answer.strip() not in ("", "y", "Y", "yes", "Yes", "YES"):
                return
        command = ["login", label] + (["--switch"] if switch else [])
    run([sys.executable, "-I", str(pathlib.Path(__file__).resolve()), *command])


def ask_login(files, title, question, zero=False):
    """Asks for one of the claude.ai accounts among FILES, those of the list, after TITLE, by the number it shows each
    with, with QUESTION. Answers the status and the file picked: 0 and the file, None for Enter, or none for 0 when ZERO
    is set; 1 when the answer is no number it showed, which it says, or none came; 2, asking nothing, when FILES hold no
    claude.ai account."""
    logins = [file for file in files if not is_key(file)]
    if not logins:
        return 2, None
    print(f"\n{title}")
    for number, file in enumerate(logins, 1):
        print(f"   {number}) {read_account(file).label}")
    print()
    try:
        answer = input(question).strip()
    except EOFError:
        return 1, None
    if not answer:
        return 0, None
    if zero and answer == "0":
        return 0, "none"
    if re.fullmatch(r"[0-9]+", answer) and 1 <= int(answer) <= len(logins):
        return 0, logins[int(answer) - 1]
    print("Type a number of the list.")
    return 1, None


def prompt_backup(file, files):
    """Asks which claude.ai account among FILES the long-lived token FILE is the backup of, 0 for none, Enter to keep it
    as it is, and keeps that as claude-switch backup does, as a claude-switch of its own."""
    token = read_account(file).label
    status, picked = ask_login(files, f"The claude.ai account {token} backs up, the one of its subscription:",
                               "Its number (Enter to keep it as it is, 0 for none): ", zero=True)
    ident = alt(dig(load_or_none(file), "id"), "")
    if status == 2:
        print(f"There is no claude.ai account here for {token} to back up.")
    elif status == 0 and picked == "none":
        run([sys.executable, "-I", str(pathlib.Path(__file__).resolve()), "backup", ident, "--none"])
    elif status == 0 and picked is not None:
        run([sys.executable, "-I", str(pathlib.Path(__file__).resolve()), "backup", ident, "--of",
             alt(dig(load_or_none(picked), "id"), "")])


def prompt_add(files=()):
    """Asks whether the new account is a subscription or a key, and whether the machine goes to it once it's in, then
    signs it in or keeps the key. Each runs as a claude-switch of its own, so a refusal ends that run and not the
    prompt. A long-lived token can be kept as the backup of a claude.ai account among FILES, those of the list, at
    once."""
    print("\n   s) A subscription, signed in with the browser\n   k) An API key or a gateway key\n"
          "   t) A long-lived token of a subscription, from claude setup-token\n")
    try:
        kind = input("Which kind of account? ")
        if kind in ("s", "S"):
            command = ["login"]
        elif kind in ("t", "T"):
            name = input("Name of the token: ").strip()
            if not name:
                return
            problem = name_problem(name)
            if problem is not None:
                print(problem)
                return
            command = ["key", "add", name, "--token"]
            status, picked = ask_login(files, "The claude.ai account it backs up, the one of its subscription, whose "
                                       "place it takes while that one can't sign in:", "Its number (Enter for none): ")
            if status == 1:
                return
            if picked is not None:
                command += ["--backup-of", alt(dig(load_or_none(picked), "id"), "")]
        elif kind in ("k", "K"):
            name = input("Name of the key: ").strip()
            if not name:
                return
            problem = name_problem(name)
            if problem is not None:
                print(problem)
                return
            url = input("Gateway URL (Enter for the Anthropic API): ").strip()
            if url and not re.match(r"https?://", url, re.IGNORECASE):
                print("A gateway URL starts with https:// or http://.")
                return
            command = ["key", "add", name] + (["--base-url", url] if url else ["--api-key"])
        else:
            if kind:
                print("Type s, k or t.")
            return
        if input("Switch to it once it's added? [y/N] ").strip() in ("y", "Y", "yes", "Yes", "YES"):
            command.append("--switch")
    except EOFError:
        return
    run([sys.executable, "-I", str(pathlib.Path(__file__).resolve()), *command])


def terminal_size():
    """The width and the height of the terminal, 80 by 24 when it doesn't say. On Windows the window of the console."""
    size = None
    for stream in (sys.stdout, sys.stdin):
        with contextlib.suppress(AttributeError, OSError, ValueError):
            size = os.get_terminal_size(stream.fileno())
            break
    width, height = (size.columns, size.lines) if size else (0, 0)
    return (width if width >= 20 else 80), (height if height >= 5 else 24)


def windows_console():
    """Windows: the functions of kernel32 the prompt reads the keys of the console and sets its modes with, once."""
    global CONSOLE
    if CONSOLE is None:
        import ctypes
        from ctypes import wintypes

        class Key(ctypes.Structure):
            _fields_ = (("bKeyDown", wintypes.BOOL), ("wRepeatCount", wintypes.WORD),
                        ("wVirtualKeyCode", wintypes.WORD), ("wVirtualScanCode", wintypes.WORD),
                        ("UnicodeChar", wintypes.WCHAR), ("dwControlKeyState", wintypes.DWORD))

        class Event(ctypes.Union):
            # A key event is as large as the largest event of the union, a mouse event.
            _fields_ = (("KeyEvent", Key),)

        class Record(ctypes.Structure):
            _fields_ = (("EventType", wintypes.WORD), ("Event", Event))

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetStdHandle.restype = wintypes.HANDLE
        kernel.GetStdHandle.argtypes = (wintypes.DWORD,)
        kernel.GetConsoleMode.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        kernel.SetConsoleMode.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        kernel.ReadConsoleInputW.argtypes = (wintypes.HANDLE, ctypes.POINTER(Record), wintypes.DWORD,
                                             ctypes.POINTER(wintypes.DWORD))
        CONSOLE = types.SimpleNamespace(kernel=kernel, ctypes=ctypes, wintypes=wintypes, Record=Record)
    return CONSOLE


def console_handle(output):
    """Windows: the handle of the console of the standard output, or of the standard input."""
    # STD_OUTPUT_HANDLE and STD_INPUT_HANDLE, -11 and -10 as a DWORD.
    return windows_console().kernel.GetStdHandle(0xFFFFFFF5 if output else 0xFFFFFFF6)


def console_mode(handle):
    """Windows: the mode of the console HANDLE, None when it isn't one."""
    console = windows_console()
    mode = console.wintypes.DWORD()
    return mode.value if console.kernel.GetConsoleMode(handle, console.ctypes.byref(mode)) else None


def console_escapes():
    """Windows: turns on the virtual terminal processing of the console of the standard output, so the escape sequences
    of the prompt draw rather than show, and keeps the mode it had for the exit. False when it can't, in a console
    before Windows 10 for one."""
    handle = console_handle(True)
    mode = console_mode(handle)
    # ENABLE_VIRTUAL_TERMINAL_PROCESSING.
    if mode is None or (not mode & 0x0004 and not windows_console().kernel.SetConsoleMode(handle, mode | 0x0004)):
        return False
    if not mode & 0x0004:
        CONSOLE_MODES.append((handle, mode))
    return True


def restore_console():
    """Windows: the modes of the console as they were before the prompt changed them."""
    while CONSOLE_MODES:
        handle, mode = CONSOLE_MODES.pop()
        with contextlib.suppress(Exception):
            windows_console().kernel.SetConsoleMode(handle, mode)


@contextlib.contextmanager
def keys_mode():
    """The terminal hands over each key as it's pressed and doesn't show it, as bash's read -rsn1 has it. The console of
    Windows does that for the keys the prompt reads whatever its mode, see console_key."""
    if WINDOWS:
        yield
        return
    try:
        saved = termios.tcgetattr(0)
    except (termios.error, OSError):
        saved = None
    if saved is not None:
        raw = list(saved)
        raw[3] &= ~(termios.ICANON | termios.ECHO)
        raw[6] = list(raw[6])
        raw[6][termios.VMIN], raw[6][termios.VTIME] = 1, 0
        termios.tcsetattr(0, termios.TCSANOW, raw)
    try:
        yield
    finally:
        if saved is not None:
            termios.tcsetattr(0, termios.TCSANOW, saved)


def terminal_char(timeout=None):
    """A character from the terminal, "" at the end of its input, None when none comes within TIMEOUT seconds."""
    if timeout is not None and not select.select([0], [], [], timeout)[0]:
        return None
    decoder = codecs.getincrementaldecoder("utf-8")("replace")
    while True:
        byte = os.read(0, 1)
        char = decoder.decode(byte, final=not byte)
        if char or not byte:
            return char


# What the keys of the console are as a terminal sends them: the arrows, Home and End.
CONSOLE_KEYS = {0x26: "A", 0x28: "B", 0x27: "C", 0x25: "D", 0x24: "H", 0x23: "F"}


def whole_sequence(key, following):
    """KEY, a lone Esc, with what FOLLOWING gives after it until the sequence of a key is whole. FOLLOWING gives the
    next character, or nothing once none comes within a moment, so a lone Esc is one that nothing follows."""
    while True:
        rest = following()
        if not rest:
            return key
        key += rest
        # Under way: Alt sends Esc first, and a sequence ends with a letter or a ~.
        if key in ("\x1b\x1b", "\x1b[", "\x1b\x1b[", "\x1bO", "\x1b\x1bO"):
            continue
        if key.startswith(("\x1b[", "\x1b\x1b[")):
            if re.fullmatch(r"[A-Za-z~]", key[-1]):
                return key
            continue
        return key


def console_key(timeout=None):
    """Windows: the next key pressed in the console, as the sequence a terminal sends for it, so the prompt reads the
    keys of both alike: Up as \\x1b[A and with Shift, Alt or Ctrl as \\x1b[1;2A, \\x1b[1;3A or \\x1b[1;5A, Enter as \\r.
    A console a program left with ENABLE_VIRTUAL_TERMINAL_INPUT on hands each key over as such a sequence already, a
    character at a time with no virtual key, which is put back together as on Linux. None when no key comes within
    TIMEOUT seconds, or when the console can't be read, at the end of its input. Ctrl+C is no key: the console makes it
    a stop, which comes between two waits."""
    key, sent = console_event(timeout)
    if key != "\x1b" or not sent:
        return key
    return whole_sequence(key, lambda: console_event(0.05)[0])


def console_event(timeout=None):
    """Windows: the key of the next key event the console has, and whether it came as a character of a sequence, with
    no virtual key. None when no key comes within TIMEOUT seconds, or when the console can't be read."""
    console = windows_console()
    handle = console_handle(False)
    deadline = None if timeout is None else time.monotonic() + timeout
    record = console.Record()
    count = console.wintypes.DWORD()
    while True:
        wait = 100 if deadline is None else max(0, min(100, int((deadline - time.monotonic()) * 1000)))
        found = console.kernel.WaitForSingleObject(handle, wait)
        if found not in (0, 0x102):
            return None, False
        if found == 0x102:
            if deadline is not None and time.monotonic() >= deadline:
                return None, False
            continue
        if not console.kernel.ReadConsoleInputW(handle, console.ctypes.byref(record), 1, console.ctypes.byref(count)):
            return None, False
        # KEY_EVENT, pressed: the other events and a key let go type nothing.
        if count.value != 1 or record.EventType != 1 or not record.Event.KeyEvent.bKeyDown:
            continue
        key = record.Event.KeyEvent
        state = key.dwControlKeyState
        # SHIFT_PRESSED, LEFT_ALT_PRESSED or RIGHT_ALT_PRESSED, LEFT_CTRL_PRESSED or RIGHT_CTRL_PRESSED.
        shift, alt, ctrl = bool(state & 0x0010), bool(state & 0x0003), bool(state & 0x000C)
        if key.wVirtualKeyCode in CONSOLE_KEYS:
            modifiers = 1 + shift + 2 * alt + 4 * ctrl
            final = CONSOLE_KEYS[key.wVirtualKeyCode]
            return (f"\x1b[{final}" if modifiers == 1 else f"\x1b[1;{modifiers}{final}"), False
        char = key.UnicodeChar
        if not char or char == "\0":
            # Shift, Ctrl or Alt alone, or a key that types nothing.
            continue
        if char == "\x03":
            # Ctrl+C as a key, in a console a program left without processed input: a stop all the same.
            sys.exit(143)
        # Alt with a key comes after Esc, as a terminal sends it. AltGr, Ctrl and Alt at once, types its character.
        return (f"\x1b{char}" if alt and not ctrl and char.isprintable() else char), not key.wVirtualKeyCode


def read_key(menu):
    """A key: a character, or the whole escape sequence of a key such as an arrow, which the terminal sends in one go,
    so a lone Esc is one that nothing follows. A key put back in MENU.pending comes first. None at the end of the
    input."""
    with keys_mode():
        key = menu.pending.pop(0) if menu.pending else console_key() if WINDOWS else terminal_char()
        if not key:
            return None
        if WINDOWS or key != "\x1b":
            return key
        return whole_sequence(key, lambda: terminal_char(0.05))


def menu_rows(menu):
    """Fills MENU.rows with the line of each account of MENU.files, without its number, in columns as wide as their
    longest value: the name, the email or the URL of a key, the plan, until when its sign-in lasts, what it has left,
    and whether it's the active one, chosen by hand while automatic switching is on. MENU.held is that account, which
    the prompt offers to let go of."""
    held = held_file()
    menu.held = held
    cells = []
    for file in menu.files:
        account = read_account(file)
        # A long-lived token is valid until a day, which a token kept by an older claude-switch doesn't have.
        if account.plan == "key" or (account.plan == "token" and account.ends == "-"):
            until = ""
        elif account.plan == "token":
            until = f"until {account.ends}"
        elif account.ends == "signed out" or signin_over(file):
            until = "signed out"
        else:
            until = f"until {account.ends}"
        if file != menu.live:
            mark = ""
        elif file == held:
            mark = "active, chosen by hand"
        else:
            mark = "active"
        backed = backed_label(file) if account.plan == "token" else None
        if backed is not None:
            second = f"backup of {backed}"
        else:
            second = "" if account.label == account.email else account.email
        cells.append([account.label, second, account.plan, until, LEFT_OF.get(file) or "-", mark])
    widths = [max((len(row[column]) for row in cells), default=0) for column in range(6)]
    # A terminal narrower than the rows: the email or URL is cut, then left out, then until when the sign-in lasts, then
    # the plan, so the name, what is left and the active mark stay. What still doesn't fit is cut when it's drawn.
    width = terminal_size()[0]
    # Each row starts with its mark and its number, " > 12) ", and the last column stays off the last one of the screen.
    room = width - 6 - len(str(len(menu.files)))
    while True:
        total = sum(column + 2 for column in widths if column) - 2
        if total <= room:
            break
        if widths[1] > 0:
            widths[1] -= total - room
            if widths[1] < 8:
                widths[1] = 0
        elif widths[3] > 0:
            widths[3] = 0
        elif widths[2] > 0:
            widths[2] = 0
        else:
            break
    menu.rows = []
    for row in cells:
        line = ""
        for text, column in zip(row, widths):
            if not column:
                continue
            if len(text) > column:
                text = f"{text[:column - 3]}..."
            line += f"{text:<{column}}  "
        menu.rows.append(line.rstrip())


def menu_refresh(menu):
    """Reads the accounts again, as each listing of the prompt does, and prints the title and what to know about them.
    The account chosen stays chosen, else the active one, else the first. MENU.chosen is that account, or auto or
    5-hour for a checkbox."""
    lock_store()
    save_live()
    save_live_key()
    keep_unkept_key()
    keep_live_token()
    renew_live(quiet=True)
    unlock_store()
    # An account added, deleted or kept since, by a command of the prompt or another run, and the group the machine went
    # to.
    use_group(ACTIVE_GROUP)
    menu.live = active_file()
    read_left()
    menu.files = ordered_accounts()
    menu_rows(menu)
    count = len(menu.files)
    if menu.chosen == "auto":
        menu.selected = count
    elif menu.chosen == "5-hour":
        menu.selected = count + 1
    else:
        menu.selected = 0
        for index, file in enumerate(menu.files):
            if file == menu.live:
                menu.selected = index
        for index, file in enumerate(menu.files):
            if file == menu.chosen:
                menu.selected = index
    # Above the block, which redraws in place: what follows it would be drawn over.
    print("\nClaude Code accounts")
    note_dropped_backups(prompt=True)
    say_unreadable()
    remind_unkept_key()
    if menu.live is not None:
        remind_overrides(menu.live)
    remind_signins()
    print()
    menu.drawn = 0


def menu_draw(menu):
    """Draws the block of the prompt: the accounts, the checkboxes and the keys, with the item MENU.selected marked,
    over the block drawn before when there is one. Each line is cut to the width of the terminal, so none wraps and the
    block keeps its height. Without a terminal that takes escape sequences, a new block goes below the last one."""
    count = len(menu.files)
    width, height = terminal_size()
    auto = "[x]" if auto_on() else "[ ]"
    five = "[x]" if FIVE_HOUR_FLAG.exists() else "[ ]"
    lines = [f" {'>' if index == menu.selected else ' '} {index + 1:>{len(str(count))}}) {row}"
             for index, row in enumerate(menu.rows)]
    if not count:
        lines.append("   No account yet: a adds one.")
    lines += ["",
              f" {'>' if menu.selected == count else ' '} {auto} Switch automatically to the first account with room",
              f"     {'>' if menu.selected == count + 1 else ' '} {five} Switch at the 5-hour limit too"]
    if menu.held is not None:
        lines.append(f"     {'>' if menu.selected == count + 2 else ' '} Let go of "
                     f"{read_account(menu.held).label}, chosen by hand")
    lines.append("")
    if menu.selected < count:
        file = menu.files[menu.selected]
        again = "l: new key" if is_key(file) else "l: sign in again"
        enter = "Enter: sign in again" if signin_over(file) else "Enter: switch to it"
        lines.append(f"   {enter}    Up/Down: choose    Shift+Up/Down or +/-: move it")
        if is_token(file):
            # b says which claude.ai account a long-lived token backs up: one line more, so each stays in 80 columns.
            lines += [f"   a: add an account    {again}    r: rename it    b: backs up",
                      "   d: delete it    q: quit"]
        else:
            lines.append(f"   a: add an account    {again}    r: rename it    d: delete it    q: quit")
    elif menu.selected == count + 2:
        lines += ["   Enter: switch automatically again    Up/Down: choose", "   a: add an account    q: quit"]
    else:
        lines += ["   Enter or Space: turn it on or off    Up/Down: choose", "   a: add an account    q: quit"]
    mine = menu.selected if count else menu.selected + 1
    if menu.selected >= count:
        mine += 1
    if not menu.fancy:
        print("\n".join(lines))
        return
    drawn = []
    # Over the block before, unless it went past the top of the screen.
    if 0 < menu.drawn == len(lines) and menu.drawn < height:
        drawn.append(f"\x1b[{menu.drawn}A")
    drawn.append("\x1b[?25l\x1b[?7l")
    for index, line in enumerate(lines):
        if len(line) >= width:
            line = line[:width - 1]
        drawn.append(f"\r\x1b[K\x1b[7m{line}\x1b[27m\n" if index == mine else f"\r\x1b[K{line}\n")
    drawn.append("\x1b[?7h")
    sys.stdout.write("".join(drawn))
    sys.stdout.flush()
    menu.drawn = len(lines)


def menu_leave(menu):
    """Leaves the block as it's drawn, with the cursor below it, shown again, for what follows to print as lines."""
    if menu.fancy:
        sys.stdout.write("\x1b[?25h")
        sys.stdout.flush()


def menu_number(menu, key):
    """A number typed goes to that row. With 10 accounts or more, a second digit right after it makes a number of two,
    and any other key is put back."""
    number, count = int(key), len(menu.files)
    if count >= 10 and number * 10 <= count:
        with keys_mode():
            following = console_key(1) if WINDOWS else terminal_char(1)
        if following:
            if len(following) == 1 and following in "0123456789" and number * 10 + int(following) <= count:
                number = number * 10 + int(following)
            else:
                menu.pending.append(following)
    if number <= count:
        menu.selected = number - 1


def menu_move(menu, step):
    """Moves the account chosen one place up, STEP -1, or down, 1, and keeps the order the list shows now as an order of
    your own. Automatic switching goes by it when the prompt ends, not at each move."""
    other = menu.selected + step
    if not menu.selected < len(menu.files) or not 0 <= other < len(menu.files):
        return
    files, rows = menu.files, menu.rows
    files[menu.selected], files[other] = files[other], files[menu.selected]
    rows[menu.selected], rows[other] = rows[other], rows[menu.selected]
    menu.selected = other
    try:
        lock_store()
        save_order(files)
    except SystemExit as error:
        if error.code == 143:
            raise
    except OSError as error:
        warn(str(error))
    finally:
        unlock_store()
    menu.moved = True


def cmd_prompt():
    """The prompt: the accounts in the order automatic switching takes them, and a checkbox for it and one for the
    5-hour limit. Up and Down choose, and so does a number. Enter switches to the account chosen, which ends the prompt,
    or turns a checkbox on or off, as Space does. Shift, Alt or Ctrl with Up or Down, or + and -, move the account in
    the order. a adds an account, r renames the one chosen, l signs it in again, b on a long-lived token says which
    claude.ai account it backs up, and d deletes it. q, Esc or Ctrl+D end it. While a switch by hand holds an account,
    Enter on the line under the checkboxes lets go of it. On Windows the keys come from the console and its virtual
    terminal processing draws the block, where TERM is seldom set."""
    global MENU_SHOWN
    menu = types.SimpleNamespace(files=[], rows=[], live=None, selected=0, chosen="", drawn=0, moved=False,
                                 fancy=False, pending=[], held=None)
    if WINDOWS:
        menu.fancy = os.environ.get("TERM") != "dumb" and console_escapes()
    else:
        menu.fancy = (os.environ.get("TERM") or "dumb") != "dumb"
    MENU_SHOWN = MENU_SHOWN or menu.fancy
    refresh = True
    while True:
        if refresh:
            menu_refresh(menu)
            refresh = False
        menu_draw(menu)
        key = read_key(menu)
        if key is None:
            menu_leave(menu)
            print()
            break
        count = len(menu.files)
        if key in ("\x1b[A", "\x1bOA", "k"):
            menu.selected = max(0, menu.selected - 1)
        elif key in ("\x1b[B", "\x1bOB", "j"):
            if menu.selected < count + (1 if menu.held is None else 2):
                menu.selected += 1
        elif key in ("\x1b[H", "\x1bOH", "\x1b[1~"):
            menu.selected = 0
        elif key in ("\x1b[F", "\x1bOF", "\x1b[4~"):
            menu.selected = count + (1 if menu.held is None else 2)
        elif len(key) == 1 and key in "123456789":
            menu_number(menu, key)
        elif key in ("\x1b[1;2A", "\x1b[1;3A", "\x1b[1;5A", "\x1b\x1b[A", "\x1b[a", "+"):
            menu_move(menu, -1)
        elif key in ("\x1b[1;2B", "\x1b[1;3B", "\x1b[1;5B", "\x1b\x1b[B", "\x1b[b", "-"):
            menu_move(menu, 1)
        elif key in ("\r", "\n", " "):
            if menu.selected < count:
                # Space switches nothing: it's too easy to hit.
                if key == " ":
                    continue
                menu_leave(menu)
                if signin_over(menu.files[menu.selected]):
                    # A switch to a login that is no more leaves Claude Code signed out: it signs in again first.
                    menu.chosen = menu.files[menu.selected]
                    prompt_signin(menu.chosen, switch=True)
                    refresh = True
                    continue
                lock_store()
                switch_to(menu.files[menu.selected])
                chosen_by_hand(menu.files[menu.selected])
                return
            if menu.selected == count + 2:
                # Space lets go of nothing either: the machine could switch.
                if key == " ":
                    continue
                menu_leave(menu)
                menu.chosen = ""
                lock_store()
                let_go()
                unlock_store()
                refresh = True
                continue
            menu_leave(menu)
            if menu.selected == count:
                menu.chosen = "auto"
                run([sys.executable, "-I", str(SELF), "auto", "off" if auto_on() else "on"])
            else:
                menu.chosen = "5-hour"
                run([sys.executable, "-I", str(SELF), "auto", "5-hour", "off" if FIVE_HOUR_FLAG.exists() else "on"])
            refresh = True
        elif key in ("a", "A"):
            menu_leave(menu)
            if menu.selected < count:
                menu.chosen = menu.files[menu.selected]
            prompt_add(menu.files)
            refresh = True
        elif key in ("b", "B"):
            if menu.selected >= count or not is_token(menu.files[menu.selected]):
                continue
            menu_leave(menu)
            menu.chosen = menu.files[menu.selected]
            prompt_backup(menu.chosen, menu.files)
            refresh = True
        elif key in ("r", "R"):
            if menu.selected >= count:
                continue
            menu_leave(menu)
            menu.chosen = menu.files[menu.selected]
            prompt_rename(menu.chosen)
            refresh = True
        elif key in ("l", "L"):
            if menu.selected >= count:
                continue
            menu_leave(menu)
            menu.chosen = menu.files[menu.selected]
            prompt_signin(menu.chosen)
            refresh = True
        elif key in ("d", "D"):
            if menu.selected >= count and count:
                continue
            menu_leave(menu)
            if not count:
                print("There is no account to delete.")
            else:
                prompt_delete(menu.files[menu.selected])
            refresh = True
        elif key in ("q", "Q", "\x1b", "\x04"):
            menu_leave(menu)
            break
    # Automatic switching goes by the order once it's set, not at each move, each of which could restart Desktop.
    if menu.moved and auto_on():
        lock_store()
        print(f"Automatic switching takes the first account with room in your order now: "
              f"{order_names(ordered_accounts())}.")
        route_and_say(apply=True)


# The protocol other programs drive claude-switch with, see docs/protocol.md. Each command answers with --json.


def kind_of_account(file):
    """The kind of the account FILE in the answers: claude-ai, long-lived-token, api-key or gateway-key."""
    try:
        found = json.loads(usage_helper("accounts", file)[1] or "[]")
        return found[0]["kind"] if isinstance(found, list) and found and isinstance(found[0], dict) else "claude-ai"
    except (ValueError, KeyError):
        return "claude-ai"


def same_file(path, other):
    """True when PATH, a path as usage.py names it, is the account file OTHER."""
    return path is not None and other is not None and pathlib.Path(path) == pathlib.Path(other)


def entries_of(files):
    """What list --json says of the account files FILES of the group, in that order, which is the group's: what usage.py
    reads of each from the readings kept, and whether the machine is on it or a switch by hand holds it."""
    if not files or helper_command(USAGE_HELPER) is None:
        return []
    active = active_file()
    held = held_file()
    own = own_models()["model"]
    try:
        found = json.loads(usage_helper("accounts", *window_flag(), "--own", own if isinstance(own, str) else "",
                                        *files)[1] or "[]")
    except ValueError:
        found = []
    entries = []
    for index, entry in enumerate(found if isinstance(found, list) else []):
        file = entry.pop("file", None)
        entry.update(position=index + 1, active=same_file(file, active), held=same_file(file, held),
                     removable=not same_file(file, active), renamable=True)
        entries.append(entry)
    return entries


def entry_of(file):
    """The entry of list --json of the account FILE, in its group."""
    use_group(group_of(file))
    ident = dig(load_or_none(file), "id")
    return next((entry for entry in entries_of(ordered_accounts()) if entry.get("id") == ident), None)


def installed_version():
    """The commit install.ps1 or install.sh installed from, -dirty when that checkout had changes, unknown when nothing
    says."""
    try:
        version = VERSION_FILE.read_text(encoding="utf-8-sig").splitlines()[0].strip()
    except (OSError, IndexError, ValueError):
        version = ""
    return version or "unknown"


def cmd_protocol(arguments):
    """The versions of the protocol, what claude-switch is and does, the kinds of its accounts and the ways to add one.
    It answers where claude isn't installed, and while another run holds the store."""
    global ANSWER
    if arguments:
        fail("usage", "Usage: claude-switch protocol")
    version = installed_version()
    print(f"claude-switch {version} speaks version {PROTOCOL} of the protocol.")

    def secret(text, start="", example=""):
        return {"id": "secret", "label": text, "type": "secret", **({"prefix": start, "placeholder": example}
                                                                      if start else {})}

    ANSWER = {
        "versions": [PROTOCOL], "tool": {"name": "claude-switch", "version": version, "harness": "claude"},
        "capabilities": ["groups", "copies", "login", "add", "renew", "usage", "auto", "five-hour", "order", "rename",
                         "refresh", "last", "watch-open", "backup", "set", "owns-models", "session-models", "auto-now",
                         "dry-run", "own-values", "account-models"],
        "groups": list(GROUP_NAMES),
        "kinds": [{"id": "claude-ai", "label": "Claude subscription"},
                  {"id": "long-lived-token", "label": "Long-lived token"},
                  {"id": "api-key", "label": "Anthropic API key"}, {"id": "gateway-key", "label": "Gateway key"}],
        "methods": [
            {"id": "claude-ai", "kind": "claude-ai", "label": "Claude subscription",
             "hint": "Sign in on claude.ai: a link to open, then the code it shows", "flow": "code", "groups": ["own"],
             "fields": []},
            {"id": "long-lived-token", "kind": "long-lived-token", "label": "Long-lived token",
             "hint": "The token claude setup-token prints, good for a year", "flow": "secret", "groups": ["own"],
             "fields": [secret("Token", TOKEN_PREFIX, f"sk-ant-oat01-{ELLIPSIS}")]},
            {"id": "api-key", "kind": "api-key", "label": "Anthropic API key", "hint": "Billed by use",
             "flow": "secret", "groups": ["own"],
             "fields": [secret("API key", API_KEY_PREFIX, f"sk-ant-{ELLIPSIS}")]},
            {"id": "gateway-key", "kind": "gateway-key", "label": "Gateway key",
             "hint": "An LLM gateway such as LiteLLM", "flow": "secret", "groups": ["own", "proxy"],
             "fields": [secret("Key"), {"id": "base_url", "label": "Gateway URL", "type": "url"},
                        {"id": "auth", "label": "Sent as", "type": "choice", "choices": ["bearer", "x-api-key"],
                         "optional": True},
                        {"id": "custom_headers", "label": "Headers", "type": "text", "optional": True}]
                       + [{"id": name.removeprefix("ANTHROPIC_").lower(), "label": name, "type": "text",
                           "optional": True} for name in MODEL_ENV]
                       + [{"id": "models", "label": "Models it serves", "type": "json", "optional": True},
                          {"id": "model_picker", "label": "Rows of the /model picker", "type": "json",
                           "optional": True}]}]}


def cmd_list_json(arguments):
    """The accounts of the group the machine is on, or of GROUP, or of every group, with what they have left as the
    readings kept say, and the groups. --refresh reads them again first, those whose reading is older than the switch's
    own rule. [--group GROUP | --all-groups] [--refresh]"""
    global ANSWER
    usage_text = "Usage: claude-switch list --json [--group GROUP | --all-groups] [--refresh]"
    groups, refresh = [], False
    while arguments:
        if arguments[0] == "--group":
            if len(arguments) < 2:
                fail("usage", usage_text)
            require_group(arguments[1])
            groups = [arguments[1]]
            arguments = arguments[2:]
        elif arguments[0] == "--all-groups":
            groups = existing_groups()
            arguments = arguments[1:]
        elif arguments[0] == "--refresh":
            refresh = True
            arguments = arguments[1:]
        else:
            fail("usage", usage_text)
    groups = groups or [ACTIVE_GROUP]
    if helper_command(USAGE_HELPER) is None:
        die(f"usage.py is not in ~/.local/share/claude-switch, run {'install.ps1' if WINDOWS else 'install.sh'} first.")
    entries = []
    if refresh:
        renew_live(quiet=True)
    for group in groups:
        use_group(group)
        if refresh and GROUP_FILES:
            usage_helper("read", "--timeout", "10", *window_flag(), *GROUP_FILES)
            drop_wrong_backups()
        entries += entries_of(ordered_accounts())
    states = [group_state(group) for group in existing_groups()]
    active = active_file()
    use_group(ACTIVE_GROUP)
    held = held_file()
    ANSWER = {"group": groups[0], "read_at": int(time.time()), "groups": states,
              "active": alt(dig(load_or_none(active), "id"), None) if active is not None else None,
              "held": alt(dig(load_or_none(held), "id"), None) if held is not None else None, "accounts": entries}
    print(f"{len(entries)} accounts.")


def cmd_use(arguments):
    """Switches the machine to the account NAME, a name, an email or an id, in its group, which becomes the group the
    machine is on. NAME"""
    global ANSWER
    if len(arguments) != 1:
        fail("usage", "Usage: claude-switch use NAME")
    file = require_account(arguments[0])
    switch_to(file)
    use_group(group_of(file))
    chosen_by_hand(file)
    remind_signins()
    if JSON:
        ANSWER = {"account": entry_of(file)}


# What a key's models must be, and its model_picker.
MODELS_TEXT = 'models is a JSON array of the names of the models the key serves, such as ["openai/gpt-6.2-sol"].'
PICKER_TEXT = ('model_picker is the value of modelPicker in settings.json, a JSON object whose options are rows with a '
               'model, such as {"options": [{"model": "openai/gpt-6.2-sol", "label": "GPT-6.2 Sol"}]}.')


def json_models(text):
    """The names of the models TEXT gives as a JSON array of names, each once. Anything else is refused."""
    with contextlib.suppress(ValueError):
        names = json.loads(text)
        if isinstance(names, list) and all(isinstance(name, str) and name.strip() for name in names):
            return sorted({name.strip() for name in names})
    return fail("invalid", MODELS_TEXT)


def json_picker(text):
    """The value of modelPicker in settings.json TEXT is: an object whose options are rows with a model of their own,
    its replaceBuiltInOptions true or false. Anything else is refused."""
    with contextlib.suppress(ValueError):
        picker = json.loads(text)
        rows = dig(picker, "options")
        if isinstance(rows, list) and all(isinstance(dig(row, "model"), str) and row["model"] for row in rows) \
                and isinstance(alt(picker.get("replaceBuiltInOptions"), False), bool):
            return picker
    return fail("invalid", PICKER_TEXT)


def model_variable(field):
    """The variable of the env the field FIELD of a key names, a model name: default_model is ANTHROPIC_DEFAULT_MODEL.
    None for any other field."""
    name = field.upper()
    name = name if name == "CLAUDE_CODE_AUTO_MODE_MODEL" else f"ANTHROPIC_{name}"
    return name if name in MODEL_ENV else None


def field_of(pair):
    """The field and the value of PAIR, the ID=VALUE of --field."""
    field, equals, value = pair.partition("=")
    if not equals:
        fail("usage", "--field takes ID=VALUE.")
    return field, value


def cmd_add(arguments):
    """Keeps the credential the standard input gives, one line, as the account NAME, of the kind METHOD says, in GROUP.
    The fields of the method go as --field ID=VALUE. With --last it ranks after the other accounts of GROUP, a fallback
    another program adds, until an order names it. With --backup-of a long-lived token is the backup of that
    claude.ai account, see cmd_backup. --method METHOD --name NAME [--group GROUP] [--field ID=VALUE]... [--switch]
    [--last] [--backup-of ACCOUNT]"""
    global ANSWER, CHANGED, ERROR_ACCOUNT
    usage_text = ("Usage: claude-switch add --method METHOD --name NAME [--group GROUP] [--field ID=VALUE]... "
                  "[--switch] [--last] [--backup-of ACCOUNT]")
    method = name = backup_of = ""
    group = ACTIVE_GROUP
    switch = last = False
    base, auth, headers, extra, models, picker = "", "bearer", "", {}, None, None
    while arguments:
        option = arguments[0]
        if option in ("--switch", "--last"):
            switch, last = (True, last) if option == "--switch" else (switch, True)
            arguments = arguments[1:]
            continue
        if option not in ("--method", "--name", "--group", "--field", "--backup-of") or len(arguments) < 2:
            fail("usage", usage_text)
        value = arguments[1]
        if option == "--backup-of":
            backup_of = value
        elif option == "--method":
            method = value
        elif option == "--name":
            name = value.strip()
        elif option == "--group":
            group = value
        else:
            field, setting = field_of(value)
            if field == "secret":
                fail("usage", "The secret comes on the standard input, never on the command line.")
            elif field == "base_url":
                base = setting
            elif field == "auth":
                auth = setting
            elif field == "custom_headers":
                headers = setting
            elif field == "models":
                models = json_models(setting) if setting else None
            elif field == "model_picker":
                picker = json_picker(setting) if setting else None
            else:
                var = model_variable(field)
                if var is None:
                    fail("invalid", f"{field} is not a field of a key: base_url, auth, custom_headers, models, "
                         "model_picker or a model name.")
                extra[var] = setting
        arguments = arguments[2:]
    if not method or not name:
        fail("usage", usage_text)
    require_group(group)
    if method == "claude-ai":
        fail("usage", "A claude.ai account signs in: claude-switch login start --method claude-ai")
    elif method in ("long-lived-token", "api-key"):
        if group != "own":
            fail("invalid", f"The group {group} keeps gateway keys only.")
        if base or headers or extra or auth != "bearer" or models is not None or picker is not None:
            fail("invalid", f"A {method} takes no field but its secret.")
    elif method == "gateway-key":
        if not re.match(r"https?://.", base, re.IGNORECASE):
            fail("invalid", "A gateway key needs its URL, which starts with https:// or http://: --field base_url=URL")
        if auth not in ("bearer", "x-api-key"):
            fail("invalid", "auth is bearer or x-api-key.")
    else:
        fail("not-found", f"There is no method {method}: claude-ai, long-lived-token, api-key or gateway-key.")
    backed, backed_account = "", None
    if backup_of:
        if method != "long-lived-token":
            fail("invalid", "Only a long-lived token backs up a claude.ai account.")
        backed_account = require_account(backup_of)
        if is_key(backed_account):
            fail("invalid", f"{backup_of} is no claude.ai account: a long-lived token backs up the sign-in of its "
                 "subscription.")
        backed = alt(dig(load(backed_account), "id"), "")
    problem = name_problem(name)
    if problem is not None:
        refuse_name(problem)
    file = key_file(name)
    if file.exists():
        fail("exists", f"Another account is kept as {file.name}, choose another name.")
    if sys.stdin is None or sys.stdin.isatty():
        fail("usage", "add reads the secret on its standard input, one line: claude-switch key add asks for it.")
    secret = sys.stdin.buffer.readline().decode("utf-8-sig", errors="replace").strip()
    if not secret:
        fail("invalid", "No secret on the standard input, nothing changed.")
    if method == "long-lived-token" and not secret.startswith(TOKEN_PREFIX):
        fail("invalid", f"A long-lived token starts with {TOKEN_PREFIX}.")
    if method == "api-key" and not secret.startswith(API_KEY_PREFIX):
        fail("invalid", f"An Anthropic API key starts with {API_KEY_PREFIX}.")
    if method == "api-key" and secret.startswith(TOKEN_PREFIX):
        fail("invalid", "That is a long-lived token, not an API key: add it as a long-lived token.")
    if method == "api-key" and secret.startswith(ADMIN_KEY_PREFIX):
        fail("invalid", "That is an Admin API key, which can't call Claude: create a key on the API keys page of the "
                        "Claude Console.")
    if method == "gateway-key" and secret.startswith(TOKEN_PREFIX):
        fail("invalid", "That is a long-lived token: --method long-lived-token")
    # The same credential twice in a group could never be told apart: the one that keeps it is named, to be used. The
    # other group keeps the same key as an account of its own.
    for other in accounts():
        data = load_or_none(other)
        if dig(data, "kind") == "key" and group_of(other) == group \
                and key_credential(key_set(dig(data, "env"))) == secret:
            ERROR_ACCOUNT = alt(dig(data, "id"), "")
            fail("exists", f"The same key is kept already as {read_account(other).label}, in the group {group}, "
                 "nothing changed.")
    if method == "long-lived-token":
        env = {"CLAUDE_CODE_OAUTH_TOKEN": secret}
    elif method == "api-key":
        env = {"ANTHROPIC_API_KEY": secret}
    else:
        env = {("ANTHROPIC_API_KEY" if auth == "x-api-key" else "ANTHROPIC_AUTH_TOKEN"): secret,
               "ANTHROPIC_BASE_URL": base, **({"ANTHROPIC_CUSTOM_HEADERS": headers} if headers else {}), **extra}
    make_store()
    save(file, token_dated({"kind": "key", "name": name, "id": new_id(), **({} if group == "own" else {"group": group}),
                            **({"last": True, "added_at": now_ms()} if last else {}),
                            **({"backup_of": backed} if backed else {}),
                            **({} if models is None else {"models": models}),
                            **({} if picker is None else {"model_picker": picker}), "env": env}))
    CHANGED = True
    if backed_account is not None:
        check_backup_owner(file, backed_account, drop=True)
    use_group(group)
    if group != "own":
        make_group_dir()
    comes_last(file)
    dialog_off()
    label = read_account(file).label
    if switch:
        print(f"Kept {label}.")
        switch_to(file)
        use_group(group)
        if auto_on():
            HOLD.unlink(missing_ok=True)
            print("Automatic switching is on: at its next check it goes to the best account with room, which may be "
                  "another one.")
    elif auto_on() and group == ACTIVE_GROUP:
        print(f"Kept {label}. Automatic switching {ranking_words(file, True)}:")
        route_and_say(apply=True)
    else:
        print(f"Kept {label}.")
    if JSON:
        ANSWER = {"account": entry_of(file)}


def cmd_renew(arguments):
    """Gives the key or the long-lived token NAME the new secret the standard input gives, its other entries kept.
    NAME"""
    global ANSWER
    if len(arguments) != 1:
        fail("usage", "Usage: claude-switch renew NAME, the new secret on the standard input")
    if JSON and sys.stdin is not None and sys.stdin.isatty():
        fail("usage", "renew reads the new secret on its standard input, not a terminal.")
    file = require_account(arguments[0])
    if not is_key(file):
        fail("invalid", f"{arguments[0]} is a claude.ai account: claude-switch login start --renew {arguments[0]} "
             "signs it in again.")
    key_renew(arguments[0])
    if JSON:
        ANSWER = {"account": entry_of(file)}


# What a dry run doesn't copy of the store: the locks, which Windows lets nobody else read while they're held, the logs,
# what other runs are at, and the saved sessions of Chrome and Desktop.
NOT_COPIED = (".dry-run.*", ".refresh.*", ".signin.*", ".desktop", ".web", ".chrome*", ".flows", ".wake", ".woken",
              "*lock", "*.log", "*.log.old", "*.tmp")


def cmd_dry_run(arguments):
    """What use, auto on, order or set would do, without doing it: a program asks before an act that moves running
    sessions to another model (dev-ai's model sets, Lucas's Q6). The command runs on a copy of the store and of Claude
    Code's files, in a home of its own in the store that goes once it answered. There nothing reaches claude.ai in
    Chrome, Claude Desktop, the sessions, the scheduled task, a notification, claude or the Anthropic API, see DRY. The
    answer is the act's, nothing changed, with would: the account the machine would be on, the model new sessions would
    start on, None for Claude Code's default, and each running session with the model it would move to, as usage.py
    remote would has them. A refusal is the act's own."""
    global ANSWER, DRY_HOME, ERROR_ACCOUNT
    for left in STORE.glob(".dry-run.*"):
        with contextlib.suppress(OSError):
            if time.time() - left.stat().st_mtime > 600:
                shutil.rmtree(left, ignore_errors=True)
    try:
        DRY_HOME = pathlib.Path(tempfile.mkdtemp(prefix=".dry-run.", dir=STORE))
        home = DRY_HOME / "home"
        (home / ".claude").mkdir(parents=True)
        (home / ".local" / "share").mkdir(parents=True)
        shutil.copytree(STORE, home / STORE.name, ignore=shutil.ignore_patterns(*NOT_COPIED))
        shutil.copytree(SHARE, home / SHARE.relative_to(HOME),
                        ignore=shutil.ignore_patterns("chrome-extension", "__pycache__"))
        for path in (CREDENTIALS, CONFIG, SETTINGS):
            if path.is_file():
                shutil.copyfile(path, home / path.relative_to(HOME))
    except (OSError, shutil.Error):
        fail("internal", "The accounts could not be copied for a dry run.")
    unlock_store()
    env = {key: value for key, value in os.environ.items() if key.upper() != "CLAUDE_CONFIG_DIR"}
    env.update(HOME=str(home), USERPROFILE=str(home), CLAUDE_SWITCH_DRY="1",
               CLAUDE_SWITCH_ANTHROPIC_URL="http://127.0.0.1:9")
    try:
        done = subprocess.run([sys.executable, "-I", str(SELF), *arguments, "--json"], env=env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              creationflags=NO_WINDOW)
        answer = json.loads(done.stdout.decode("utf-8", "replace") or "null")
    except (OSError, ValueError):
        done, answer = None, None
    if done is None or done.returncode != 0 or dig(answer, "ok") is not True:
        ERROR_ACCOUNT = alt(dig(answer, "error", "account"), "")
        fail(alt(dig(answer, "error", "code"), "internal"),
             alt(dig(answer, "error", "message"), "The dry run stopped before it answered."))
    dry = answer.get("dry") or {}
    file = dry.get("file")
    try:
        sessions = json.loads(usage_helper("remote", "would", *([f"--account={file}"] if file else []))[1] or "[]")
    except ValueError:
        sessions = []
    NOTES.extend(answer.get("notes") or [])
    ANSWER = {key: value for key, value in answer.items()
              if key not in ("protocol", "ok", "changed", "message", "notes", "dry")}
    ANSWER["would"] = {"account": dry.get("account"), "model": dry.get("model"),
                       "sessions": sessions if isinstance(sessions, list) else []}


def cmd_set(arguments):
    """Changes what the gateway key NAME holds besides its secret, each --field ID=VALUE, an empty VALUE taking it away:
    a model name, as add takes them, models, the names of the models it serves, or model_picker, its rows of the /model
    picker. The key in use has them in settings.json at once. With automatic switching on in the group the machine is
    on, the machine first goes where rotation goes; then, on the key changed, its default model goes in settings.json
    when that one changed, rotation on or off (dev-ai's model sets, D3), see settle_models. NAME --field ID=VALUE..."""
    global ANSWER, CHANGED
    usage_text = "Usage: claude-switch set NAME --field ID=VALUE..."
    if len(arguments) < 3:
        fail("usage", usage_text)
    file = require_account(arguments[0])
    pairs = arguments[1:]
    if len(pairs) % 2 or any(option != "--field" for option in pairs[::2]):
        fail("usage", usage_text)
    account = read_account(file)
    before = account.data
    new = json.loads(json.dumps(before))
    removed = []

    def put(place, key, value):
        if value == "":
            place.pop(key, None)
        else:
            place[key] = value

    def default_of(data):
        return alt(dig(data, "env", "ANTHROPIC_DEFAULT_MODEL"), alt(data.get("default_model"), ""))

    for pair in pairs[1::2]:
        field, value = field_of(pair)
        if not is_gateway(file):
            # Any other account has a default model of its own, the one a session opened there starts with.
            if field != "default_model":
                fail("invalid", f"{account.label} is no gateway key: set changes its default_model alone.")
            # One of the models it offers: an alias of /model or a claude- model of Anthropic's, never a gateway's. The
            # refusal is dev-ai's own words, which its page shows as they are.
            aliases = ("", "default", "best", "opusplan", "opus", "fable", "sonnet", "haiku")
            if value.removesuffix("[1m]") not in aliases \
                    and not re.fullmatch(r"claude-[A-Za-z0-9._-]{0,193}(\[1m\])?", value):
                fail("invalid", f"{account.label} has no model {value}.")
            put(new, "default_model", value)
        elif field == "secret":
            fail("usage",
                 "The secret comes on the standard input, never on the command line: claude-switch renew NAME.")
        elif field in ("base_url", "auth", "custom_headers"):
            fail("invalid", f"set changes the models of a key, not its {field}: add the key again for another one.")
        elif field == "models":
            put(new, "models", json_models(value) if value else "")
        elif field == "model_picker":
            put(new, "model_picker", json_picker(value) if value else "")
        else:
            var = model_variable(field)
            if var is None:
                fail("invalid", f"{field} is not a field set changes: models, model_picker or a model name.")
            put(new["env"], var, value)
            if value == "":
                removed.append(var)
    if new == before:
        print(f"{account.label} holds that already.")
    else:
        save(file, new)
        CHANGED = True
        print(f"Changed {account.label}.")
        # The key in use has its new entries in settings.json at once, and those taken away go.
        if live_key()[1] == file:
            set_key_env(file, emptied_too=removed)
    settle_models(file, default_of(new) != default_of(before))
    if JSON:
        ANSWER = {"account": entry_of(file)}


def settle_models(file, model):
    """The model that applies now goes in settings.json, after a change of the models of the key FILE: with automatic
    switching on in the group the machine is on, the machine moves first where it must. Then, with the machine on FILE,
    its rows of /model, and its default model when that one changed, MODEL, rather than its other names, by hand or by
    rotation alike (dev-ai, 2026-12-16: D3). Another key keeps its default for a switch to it (D4)."""
    use_group(ACTIVE_GROUP)
    if auto_on():
        route(apply=True)
    if active_file() == file:
        apply_models(file, keep_model=not model)


def cmd_own(arguments):
    """Your own model and rows of /model, as a program that wrote its own in settings.json gives them, each --field
    model=NAME or model_picker=JSON, an empty value for none: they take the place of yours kept aside, else they count
    as yours from now on, unless settings.json holds another value than now by then, a /model of yours. settings.json
    stays as it is: the next switch writes them there or keeps them aside. With --dry-run nothing is kept.
    --field ID=VALUE..."""
    global ANSWER, CHANGED
    if len(arguments) < 2 or len(arguments) % 2 or any(option != "--field" for option in arguments[::2]):
        fail("usage", "Usage: claude-switch own --field ID=VALUE...")
    given = {}
    for pair in arguments[1::2]:
        field, value = field_of(pair)
        if field == "model":
            if value and not re.fullmatch(r"[!-~\u00a1-\U0010ffff]{1,200}", value):
                fail("invalid", "model is the name of one model, as settings.json takes it.")
            given["model"] = value or None
        elif field == "model_picker":
            given["modelPicker"] = json_picker(value) if value else None
        else:
            fail("invalid", f"own takes model and model_picker, not {field}.")
    now = settings_models()
    if MODEL_ASIDE.is_file():
        path, old = MODEL_ASIDE, own_models()
        new = held = {**old, **given}
    else:
        path, old = OWN_VALUES, load_or_none(OWN_VALUES)
        old = old if isinstance(old, dict) else {}
        new = {**old, **{key: {"value": value, "seen": now[key]} for key, value in given.items()}}
        held = given_models(new, now)
    if new != old:
        CHANGED = True
        if not DRY_RUN:
            make_store()
            save(path, new)
        print("claude-switch keeps these as your own.")
    else:
        print("claude-switch keeps these as your own already.")
    if JSON:
        ANSWER = {"own": {"model": held["model"], "model_picker": held["modelPicker"]}}


def cmd_group(arguments):
    """The groups, or GROUP made the one the machine is on, or the account NAME moved to GROUP.
    [use GROUP | move NAME GROUP]"""
    global ANSWER
    first = arguments[0] if arguments else ""
    if first == "" and not arguments:
        states = []
        for group in existing_groups():
            states.append(group_state(group))
            where = ", the machine is on it" if group == ACTIVE_GROUP else ""
            print(f"{group}{where}: {len(group_files(group))} accounts.")
        if JSON:
            ANSWER = {"active": ACTIVE_GROUP, "groups": states}
    elif first == "use":
        if len(arguments) != 2:
            fail("usage", "Usage: claude-switch group use GROUP")
        group_use(arguments[1])
    elif first == "move":
        if len(arguments) != 3:
            fail("usage", "Usage: claude-switch group move NAME GROUP")
        group_move(arguments[1], arguments[2])
    else:
        fail("usage", "Usage: claude-switch group [use GROUP | move NAME GROUP]")


def group_use(group):
    """Puts the machine on an account of GROUP: with automatic switching on there, the best with room; else the one it
    was on when it left the group, else the first of the group's order. An empty group is refused: the machine would
    stay on an account of the other group, whose entries the next switch would save."""
    global ANSWER
    require_group(group)
    use_group(group)
    if not GROUP_FILES:
        fail("empty", f"The group {group} has no account, nothing changed. Add one to it first.")
    active = active_file()
    if ACTIVE_GROUP == group and active is not None and group_of(active) == group:
        print(f"The machine is on {read_account(active).label}, of the group {group}, already.")
    else:
        target = None
        if auto_on() and helper_command(USAGE_HELPER) is not None:
            # With rotation on in GROUP, its first account with room (dev-ai's model sets, R8').
            usage_helper("read", "--max-age", "240", "--timeout", "10", *window_flag(), *GROUP_FILES)
            target = best_of(GROUP_FILES)
        if target is None:
            with contextlib.suppress(OSError, IndexError, ValueError):
                last = (GROUP_DIR / LAST).read_text(encoding="utf-8").splitlines()[0].strip()
                if last and pathlib.Path(last).name == last and (STORE / last).is_file() \
                        and group_of(STORE / last) == group:
                    target = STORE / last
        if target is None:
            target = ordered_accounts()[0]
        switch_to(target)
        use_group(group)
    active = active_file()
    if JSON:
        ANSWER = {"group": group_state(group), "account": entry_of(active) if active is not None else None}


def group_move(who, group):
    """Moves the account WHO to GROUP, with its readings: only a gateway key goes to proxy, which keeps of it only the
    entries proxy owns. A group keeps a key once: one that keeps the same key already refuses it. Nothing in
    settings.json changes, even for the account the machine is on: group use does that. The group the machine is on
    keeps that key again then, since the key in use is always one of its accounts."""
    global ANSWER, CHANGED, ERROR_ACCOUNT
    file = require_account(who)
    require_group(group)
    current = group_of(file)
    label = read_account(file).label
    if current == group:
        print(f"{label} is in the group {group} already.")
    else:
        if group != "own" and kind_of_account(file) != "gateway-key":
            fail("invalid", f"{label} is not a gateway key: only the group own keeps it.")
        data = load(file)
        credential = key_credential(key_set(dig(data, "env")))
        for other in accounts():
            found = load_or_none(other)
            if other != file and dig(found, "kind") == "key" and group_of(other) == group \
                    and key_credential(key_set(dig(found, "env"))) == credential:
                ERROR_ACCOUNT = alt(dig(found, "id"), "")
                fail("exists", f"The group {group} keeps the same key already, as {read_account(other).label}, nothing "
                     "changed.")
        active = active_file()
        if group == "own":
            data.pop("group", None)
        else:
            data["group"] = group
        if isinstance(data.get("env"), dict):
            data["env"] = owned_set(data["env"], owned_env(group))
        save(file, data)
        forget_in_group(current, file.name)
        use_group(group)
        make_group_dir()
        comes_last(file)
        CHANGED = True
        print(f"Moved {label} to the group {group}.")
        if file == active:
            keep_unkept_key(quiet=True)
            if KEPT is not None:
                warn(f"The machine is on that key in the group {ACTIVE_GROUP}, which keeps it as "
                     f"{read_account(KEPT).label} too: claude-switch group use {group} puts the machine on the group "
                     f"{group}.")
    if JSON:
        ANSWER = {"account": entry_of(file)}


# The sign-ins login start leads. Each is a file in FLOWS: where it stands, which login state reads, with the code
# login input gives beside it until the sign-in typed it.

FINAL_STATES = ("done", "failed", "cancelled", "expired")


def flow_file(flow):
    return FLOWS / f"{flow}.json"


def flow_data(flow):
    """What the file of the sign-in FLOW holds, None when it's gone. On Windows a file another process is renaming into
    place can't be opened for a moment, so it tries again."""
    for _ in range(40):
        data = load_or_none(flow_file(flow))
        if isinstance(data, dict) or not flow_file(flow).exists():
            return data if isinstance(data, dict) else None
        time.sleep(0.05)
    return None


def flow_set(flow, **fields):
    """Writes FIELDS into the sign-in FLOW, unless it ended already: a cancel wins over what was about to be said."""
    data = flow_data(flow)
    if not isinstance(data, dict) or data.get("state") in FINAL_STATES:
        return
    data.update(fields)
    write_text(flow_file(flow), json.dumps(data))


def flow_answer(flow):
    """The sign-in FLOW as answers give it."""
    data = flow_data(flow) or {}
    return {"flow": {key: data.get(key) for key in ("id", "method", "state", "url", "code", "expires_at", "words",
                                                     "account")}}


def process_started(pid):
    """When the process PID started, as the system says it, None when no process runs with that pid: see usage.py's
    started_at."""
    tools = process_tools()
    if tools is None or not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return None
    return tools.started_at(pid)


def flow_running(flow):
    """True while the worker of the sign-in FLOW runs: the process its file names, started when it says, which on Linux
    is a login worker of that sign-in too."""
    data = flow_data(flow) or {}
    pid = data.get("pid")
    started = process_started(pid)
    if started is None or (data.get("pid_start") is not None and started != data.get("pid_start")):
        return False
    if WINDOWS:
        return True
    try:
        return f"login worker {flow}" in pathlib.Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(
            "utf-8", "replace")
    except OSError:
        return False


def tidy_flows():
    """Ends the sign-ins whose worker is gone or that outlived their time, and forgets those that ended an hour ago."""
    now = time.time()
    for file in sorted(FLOWS.glob("*.json")):
        data = load_or_none(file)
        if not isinstance(data, dict):
            continue
        flow = file.stem
        if data.get("state") in FINAL_STATES:
            with contextlib.suppress(OSError):
                if now - file.stat().st_mtime > 3600:
                    file.unlink(missing_ok=True)
                    (FLOWS / f"{flow}.code").unlink(missing_ok=True)
        elif not flow_running(flow) and now - number(data.get("started_at")) > 30:
            flow_set(flow, state="failed", words="The sign-in stopped.")
            (FLOWS / f"{flow}.code").unlink(missing_ok=True)


def running_flow():
    """The sign-in under way, None when there is none."""
    for file in sorted(FLOWS.glob("*.json")):
        state = dig(load_or_none(file), "state")
        if state is not None and state not in FINAL_STATES:
            return file.stem
    return None


def require_flow(flow):
    """Refuses a sign-in this doesn't have."""
    if not re.fullmatch(r"[0-9a-f]{16}", flow) or not flow_file(flow).is_file():
        fail("not-found", f"There is no sign-in {flow}.")


def start_worker(flow):
    """Starts the worker of the sign-in FLOW out of this run, which answers at once: a process of its own, with no
    console on Windows, out of the job of the caller when that job lets it go, so it outlives the call. True when it
    started."""
    return apart([sys.executable, "-I", str(SELF), "login", "worker", flow]) is not None


def cmd_login_start(arguments):
    """Starts a sign-in of a new claude.ai account, or of the account ID again, and answers at once: a worker of its own
    leads Claude Code's own sign-in, in a folder of its own beside the store, so the login in use is never touched.
    --method claude-ai [--name NAME] [--group own] [--switch] | --renew ID"""
    global ANSWER, CHANGED
    usage_text = ("Usage: claude-switch login start --method claude-ai [--name NAME] [--group own] [--switch] or "
                  "--renew NAME")
    method = name = renew = email = ""
    group = "own"
    switch = False
    while arguments:
        if arguments[0] == "--switch":
            switch = True
            arguments = arguments[1:]
            continue
        if arguments[0] not in ("--method", "--name", "--group", "--renew") or len(arguments) < 2:
            fail("usage", usage_text)
        option, value = arguments[:2]
        if option == "--method":
            method = value
        elif option == "--name":
            name = value.strip()
        elif option == "--group":
            group = value
        else:
            renew = value
        arguments = arguments[2:]
    if renew and not method:
        method = "claude-ai"
    if not method:
        fail("usage", usage_text)
    if method != "claude-ai":
        fail("not-found", f"There is no sign-in for {method}: claude-ai is the one.")
    require_group(group)
    if group != "own":
        fail("invalid", "A claude.ai account goes in the group own only.")
    if renew:
        wanted = require_account(renew)
        if is_key(wanted):
            fail("invalid", f"{renew} is a {key_noun(wanted)}: claude-switch renew gives it a new one.")
        email = alt(dig(load(wanted), "oauthAccount", "emailAddress"), "")
        renew = alt(dig(load(wanted), "id"), "")
    if name:
        problem = name_problem(name)
        if problem is not None:
            refuse_name(problem)
    if helper_command(SIGNIN_HELPER) is None:
        die("signin.py is not in ~/.local/share/claude-switch, run "
            f"{'install.ps1' if WINDOWS else 'install.sh'} first.")
    FLOWS.mkdir(parents=True, exist_ok=True)
    if not WINDOWS:
        FLOWS.chmod(0o700)
    tidy_flows()
    running = running_flow()
    if running is not None:
        fail("in-progress", f"A sign-in is under way already: claude-switch login cancel {running} ends it.")
    flow = os.urandom(8).hex()
    now = int(time.time())
    write_text(flow_file(flow), json.dumps({
        "id": flow, "method": "claude-ai", "state": "starting", "url": None, "code": None,
        "expires_at": now + SIGNIN_TIMEOUT, "words": "Starting the sign-in.", "account": None, "started_at": now,
        "name": name, "switch": switch, "renew": renew, "email": email, "pid": None}))
    CHANGED = True
    if not start_worker(flow):
        fail("internal", "The sign-in could not start.")
    # Answered once Claude Code shows its link, or once the sign-in ended first.
    for _ in range(150):
        if dig(flow_data(flow), "state") != "starting":
            break
        time.sleep(0.1)
    data = flow_data(flow) or {}
    if data.get("state") == "enter-code":
        print(f"Open {data.get('url')}, sign in, and give the code it shows to: claude-switch login input {flow}")
    ANSWER = flow_answer(flow)


def cmd_login_state(arguments):
    """Where the sign-in FLOW stands. FLOW"""
    global ANSWER
    if len(arguments) != 1:
        fail("usage", "Usage: claude-switch login state FLOW")
    require_flow(arguments[0])
    tidy_flows()
    print(f"The sign-in {arguments[0]} is {dig(flow_data(arguments[0]), 'state')}.")
    ANSWER = flow_answer(arguments[0])


def cmd_login_input(arguments):
    """Gives the sign-in FLOW the code its page showed, which the standard input gives, one line. The code goes in a
    file only this user can read, which the sign-in takes away as it types it. FLOW"""
    global ANSWER, CHANGED
    if len(arguments) != 1:
        fail("usage", "Usage: claude-switch login input FLOW, the code on the standard input")
    flow = arguments[0]
    require_flow(flow)
    state = dig(flow_data(flow), "state")
    if state != "enter-code":
        fail("invalid", f"The sign-in {flow} waits for no code: it is {state}.")
    code = ""
    try:
        if sys.stdin is not None and sys.stdin.isatty():
            if JSON:
                fail("usage", "login input reads the code on its standard input, not a terminal.")
            code = input("Code: ")
        elif sys.stdin is not None:
            code = sys.stdin.buffer.readline().decode("utf-8-sig", errors="replace")
    except EOFError:
        pass
    code = code.strip()
    if not code:
        fail("invalid", "No code given, nothing changed.")
    aside = FLOWS / f"{flow}.code.tmp"
    write_private(aside, f"{code}\n")
    replace(aside, FLOWS / f"{flow}.code")
    CHANGED = True
    # Claude Code tries the code at once: the answer says how it went when it says so within half a minute.
    for _ in range(300):
        if dig(flow_data(flow), "state") not in ("enter-code", "working"):
            break
        time.sleep(0.1)
    print(f"The sign-in {flow} is {dig(flow_data(flow), 'state')}.")
    ANSWER = flow_answer(flow)


def end_worker(pid):
    """Ends the worker PID and what it runs: its process group on Linux, its process tree on Windows."""
    if WINDOWS:
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=30,
                           creationflags=NO_WINDOW)
        return
    try:
        os.killpg(pid, signal.SIGTERM)
    except OSError:
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGTERM)


def cmd_login_cancel(arguments):
    """Ends the sign-in FLOW. On Windows, where no signal ends a process with its cleanup, the worker sees the sign-in
    cancelled and ends Claude Code and itself, and one that didn't within 10 seconds is ended with its tree. FLOW"""
    global ANSWER, CHANGED
    if len(arguments) != 1:
        fail("usage", "Usage: claude-switch login cancel FLOW")
    flow = arguments[0]
    require_flow(flow)
    if dig(flow_data(flow), "state") not in FINAL_STATES:
        pid = dig(flow_data(flow), "pid")
        flow_set(flow, state="cancelled", words="The sign-in was cancelled.")
        if flow_running(flow):
            if WINDOWS:
                deadline = time.monotonic() + 10
                while flow_running(flow) and time.monotonic() < deadline:
                    time.sleep(0.2)
                if flow_running(flow):
                    end_worker(pid)
            else:
                end_worker(pid)
        (FLOWS / f"{flow}.code").unlink(missing_ok=True)
        CHANGED = True
    print(f"The sign-in {flow} is {dig(flow_data(flow), 'state')}.")
    ANSWER = flow_answer(flow)


def cmd_login_worker(flow):
    """The worker of the sign-in FLOW, which login start runs apart: signin.py leads Claude Code's own sign-in on a
    pseudo console, or a pseudo-terminal elsewhere, with a browser that opens nothing, and the account it signs in is
    kept as login keeps it, then switched to or ranked when asked."""
    global SIGNIN, WEB_AWAY, AUTO
    file = flow_file(flow)
    if not file.is_file():
        return 1
    flow_set(flow, pid=os.getpid(), pid_start=process_started(os.getpid()))
    data = load_or_none(file) or {}
    email, renew, name = (alt(data.get(key), "") for key in ("email", "renew", "name"))
    switch = data.get("switch") is True
    make_store()
    SIGNIN = pathlib.Path(tempfile.mkdtemp(prefix=".signin.", dir=STORE))
    wanted = find_account(renew) if renew else []
    if len(wanted) == 1:
        # The sign-in page uses the claude.ai session of the browser, so that session goes first, and comes back.
        WEB_AWAY = True
        web_switch(wanted[0])
    # Claude Code opens the link with $BROWSER when it's set, else rundll32 url,OpenURL on Windows (read in the 2.1.302
    # binary), and a Linux one without a display shows it only: true opens nothing, as on Linux.
    env = dict(claude_env(), CLAUDE_CONFIG_DIR=str(SIGNIN), DISABLE_AUTOUPDATER="1", BROWSER="true")
    for name_of_display in ("DISPLAY", "WAYLAND_DISPLAY"):
        env.pop(name_of_display, None)
    command = helper_command(SIGNIN_HELPER) + [str(file), str(FLOWS / f"{flow}.code"), str(data.get("expires_at")),
                                                "--", claude(), "auth", "login", *(["--email", email] if email else [])]
    try:
        status = subprocess.run(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, creationflags=NO_WINDOW).returncode
    except OSError:
        status = 127
        flow_set(flow, state="failed", words="The sign-in could not start Claude Code.")
    (FLOWS / f"{flow}.code").unlink(missing_ok=True)
    # signin.py said why it ended otherwise.
    if status != 0:
        return 0
    account = account_file(SIGNIN / ".claude.json") if signed_in(load_or_none(SIGNIN / ".credentials.json")) else None
    if account is None:
        flow_set(flow, state="failed", words="The sign-in ended, but it left no Claude login.")
        return 0
    lock_store()
    known = account.is_file()
    store_account(SIGNIN / ".credentials.json", SIGNIN / ".claude.json", account)
    forget_refusal(account)
    if not known and name and name_problem(name, account) is None:
        set_name(account, name)
    if not known:
        comes_last(account)
    label = read_account(account).label
    words = f"{label} was already here, its login is renewed." if known else f"Kept {label}."
    if WEB_AWAY:
        web_back()
    elif not known and not switch:
        web_restore()
    if known and account == (live_file() or ended_file()):
        lock_live()
        apply_account(account)
        release_locks()
    # As login: back from the backup in use, the switch asked for, else the ranking of automatic switching. Desktop
    # restarts without a question.
    AUTO = True
    try:
        token = backup_in_use(account)
        if token is not None:
            backup = read_account(token).label
            try:
                back_from_backup(account, token)
                words += f" The machine leaves {backup}, its backup, for it."
            except SystemExit:
                words += f" The switch to it failed: claude-switch use {alt(dig(load_or_none(account), 'id'), '')}"
        elif switch:
            try:
                switch_to(account)
            except SystemExit:
                words += f" The switch to it failed: claude-switch use {alt(dig(load_or_none(account), 'id'), '')}"
        else:
            use_group("own")
            if auto_on() and ACTIVE_GROUP == "own":
                with contextlib.suppress(SystemExit):
                    route()
    finally:
        AUTO = False
    flow_set(flow, state="done", account=alt(dig(load_or_none(account), "id"), ""), words=words)
    return 0


def main(arguments):
    global ACTIVE_GROUP, ANSWER, DRY_RUN
    if arguments == ["hook"] and not os.environ.get("CLAUDE_SWITCH_ALONE") and ends_with_its_turn():
        status = hook_apart()
        if status is not None:
            return status
    # Among the arguments, as --json: what use, auto on, order, set or own would do, see cmd_dry_run.
    DRY_RUN = "--dry-run" in arguments
    arguments = [argument for argument in arguments if argument != "--dry-run"]
    first = arguments[0] if arguments else ""
    if first in ("help", "-h", "--help"):
        print(USAGE, end="")
        return 0
    if first.startswith("-"):
        if JSON:
            fail("usage", f"claude-switch has no option {first}.")
        print(USAGE, end="", file=sys.stderr)
        return 2
    # Its settings alone: the accounts are read under the lock, below.
    ACTIVE_GROUP = read_active_group()
    group_settings(ACTIVE_GROUP)
    if first == "protocol":
        cmd_protocol(arguments[1:])
        return 0
    if not shutil.which("claude"):
        fail("not-installed", "claude is not in the PATH.")
    if DRY_RUN:
        if not JSON:
            fail("usage", "--dry-run answers with --json.")
        if not (first in ("use", "set", "own") and len(arguments) > 1 or arguments[:2] == ["auto", "on"]
                or first == "order"):
            fail("usage", "--dry-run goes with use, auto on, order, set and own.")
    if first == "watch":
        # The task runs this every 5 minutes: nothing to do without automatic switching. With --open the caller says a
        # session is open that this user can't see: one another user runs for it. With none open, only the hooks of
        # claude-switch come up to date, so the sessions that start next have their waiter. A Claude Desktop left behind
        # counts as one: a restart ended its sessions.
        if arguments[1:] not in ([], ["--open"]):
            fail("usage", "Usage: claude-switch watch [--open]")
        if not auto_on() or helper_command(USAGE_HELPER) is None:
            return 0
        if arguments[1:] != ["--open"] and not DESKTOP_LEFT.exists() and usage_helper("sessions")[0] != 0:
            if hook_in_settings() and not hook_current():
                lock_store()
                refresh_hooks()
            return 0
    elif first == "hook":
        start_hook_log()
    elif first == "remote":
        # It waits for the sessions for minutes, so it doesn't lock the store.
        return cmd_remote(arguments[1:])
    elif first == "login" and arguments[1:2] in (["state"], ["input"], ["cancel"]):
        # A sign-in under way is read, given its code or ended without the store: a switch can hold it for a minute.
        {"state": cmd_login_state, "input": cmd_login_input, "cancel": cmd_login_cancel}[arguments[1]](arguments[2:])
        return 0
    elif first == "login" and arguments[1:2] == ["worker"]:
        if len(arguments) != 3:
            fail("usage", "Usage: claude-switch login worker FLOW")
        return cmd_login_worker(arguments[2])
    lock_store()
    if credential_manager():
        if first != "list":
            fail("unsupported", f"{CREDMAN} Nothing changed.")
        warn(CREDMAN)
        use_group(ACTIVE_GROUP)
        if JSON:
            cmd_list_json(arguments[1:])
        else:
            cmd_list()
        return 0
    # What a switch killed on the way left aside, behind the symbolic links, or beside them before. No other run writes
    # there while the store is locked.
    for path in {f"{file}.switch" for path in (CREDENTIALS, CONFIG, SETTINGS) for file in (path, real_path(path))}:
        with contextlib.suppress(OSError):
            os.remove(path)
    recover_refreshes()
    repair_live()
    save_live()
    note_ended()
    save_live_key()
    save_live_model()
    ensure_store()
    # key import keeps the key settings.json holds under the name it's given.
    if arguments[:2] != ["key", "import"]:
        keep_unkept_key()
    keep_live_token()
    # An account kept just now counts.
    use_group(ACTIVE_GROUP)
    # own keeps nothing with --dry-run by itself: it never writes settings.json.
    if DRY_RUN and first != "own":
        cmd_dry_run(arguments)
        return 0
    status = run_command(first, arguments)
    # A command that changed the model new sessions start on has the running sessions follow it, as a switch between
    # claude.ai logins has them follow at once.
    if MODEL_CHANGED and not MODEL_FOLLOWED:
        model_follow(MODEL_BEFORE)
    # In the run on the copy a dry run makes, the account the machine is on now and the model new sessions start on.
    if DRY and JSON:
        file = active_file()
        ANSWER = {**(ANSWER or {}), "dry": {
            "file": None if file is None else str(file),
            "account": None if file is None else alt(dig(load_or_none(file), "id"), None),
            "model": settings_models()["model"]}}
    return status


def run_command(first, arguments):
    """Runs the command FIRST of ARGUMENTS on the store, which this run holds. The exit status."""
    global ANSWER
    if first == "":
        if JSON:
            fail("usage", "Usage: claude-switch COMMAND --json, see claude-switch help")
        if terminal():
            unlock_store()
            cmd_prompt()
        else:
            cmd_list()
    elif first == "list":
        if JSON:
            cmd_list_json(arguments[1:])
        else:
            if len(arguments) != 1:
                fail("usage", "Usage: claude-switch list")
            cmd_list()
    elif first == "login":
        if arguments[1:2] == ["start"]:
            cmd_login_start(arguments[2:])
        else:
            if JSON:
                fail("usage", "With --json a sign-in goes through login start, state, input and cancel.")
            unlock_store()
            cmd_login(arguments[1:])
    elif first == "refresh":
        unlock_store()
        return cmd_refresh(arguments[1:])
    elif first == "key":
        cmd_key(arguments[1:])
    elif first == "rename":
        if len(arguments) != 3:
            fail("usage", "Usage: claude-switch rename NAME NEW_NAME")
        file = require_account(arguments[1])
        rename_account(file, arguments[2])
        if JSON:
            ANSWER = {"account": entry_of(file)}
    elif first == "delete":
        if len(arguments) != 2:
            fail("usage", "Usage: claude-switch delete NAME")
        file = require_account(arguments[1])
        ident = alt(dig(load_or_none(file), "id"), "")
        delete_account(file)
        if JSON:
            ANSWER = {"account": ident}
    elif first == "backup":
        cmd_backup(arguments[1:])
    elif first == "order":
        cmd_order(arguments[1:])
    elif first == "auto":
        cmd_auto(arguments[1:])
    elif first == "watch":
        cmd_watch(arguments[1:])
    elif first == "hook":
        return cmd_hook(arguments[1:])
    elif first == "use":
        cmd_use(arguments[1:])
    elif first == "add":
        cmd_add(arguments[1:])
    elif first == "renew":
        cmd_renew(arguments[1:])
    elif first == "set":
        cmd_set(arguments[1:])
    elif first == "own":
        cmd_own(arguments[1:])
    elif first == "group":
        cmd_group(arguments[1:])
    else:
        if len(arguments) != 1:
            fail("usage", "Usage: claude-switch NAME")
        file = require_account(first)
        switch_to(file)
        use_group(group_of(file))
        chosen_by_hand(file)
        remind_signins()
        if JSON:
            ANSWER = {"account": entry_of(file)}
    return 0


def cleanup():
    """Shows the cursor the prompt hid, keeps a login already rotated, frees the locks, drops what a cut run left, and
    puts claude.ai in Chrome back on the live account when a sign-in took it away."""
    global STUB, SIGNIN, DRY_HOME
    if MENU_SHOWN:
        with contextlib.suppress(Exception):
            sys.stdout.write("\x1b[?25h\x1b[?7h")
            sys.stdout.flush()
    # The escape sequences above still drew: the console goes back to the mode it had after them.
    restore_console()
    if STUB is not None:
        with contextlib.suppress(Exception):
            finish_stub(STUB)
        STUB = None
    release_locks()
    if SIGNIN is not None:
        shutil.rmtree(SIGNIN, ignore_errors=True)
        SIGNIN = None
    # Another run may be writing its own under the same names, so only what this one was writing.
    for path in WRITING:
        with contextlib.suppress(OSError):
            os.remove(path)
    WRITING.clear()
    if WEB_AWAY:
        with contextlib.suppress(Exception):
            web_back()
    if DRY_HOME is not None:
        shutil.rmtree(DRY_HOME, ignore_errors=True)
        DRY_HOME = None
    unlock_store()


def setup_output():
    """Line by line, so these messages and those of the helpers come in order. A run without a console, the task
    started through pyw.exe, writes to ~/.claude-accounts/.task.log instead."""
    if sys.stdout is None or sys.stderr is None:
        make_store()
        log = STORE / ".task.log"
        with contextlib.suppress(OSError):
            if log.stat().st_size > 1_000_000:
                replace(log, STORE / ".task.log.old")
        sys.stdout = sys.stderr = open(log, "a", encoding="utf-8")
        print(f"--- {datetime.datetime.now():%d/%m/%Y %H:%M:%S} {' '.join(sys.argv[1:])}")
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(line_buffering=True, errors="replace")


def json_start(arguments):
    """--json, anywhere among ARGUMENTS, asks for the answer of the protocol: from then on what claude-switch and its
    helpers say to people goes to the file WORDS, which the answer carries as its message, and the answer alone goes to
    the standard output, kept as ANSWER_FD, which no helper inherits. ARGUMENTS without --json."""
    global JSON, JSON_DIR, WORDS, ANSWER_FD
    if "--json" not in arguments:
        return arguments
    JSON = True
    JSON_DIR = pathlib.Path(tempfile.mkdtemp(prefix="claude-switch."))
    sys.stdout.flush()
    ANSWER_FD = os.dup(1)
    WORDS = open(JSON_DIR / "words", "a", encoding="utf-8", errors="replace", buffering=1)
    # What a helper prints goes there too, as the standard output it inherits.
    with contextlib.suppress(OSError):
        os.dup2(WORDS.fileno(), 1)
    sys.stdout = WORDS
    return [argument for argument in arguments if argument != "--json"]


def json_finish(status):
    """The one JSON object a command with --json answers, on one line of the standard output it had: ANSWER in the
    envelope of the protocol when it ends well, the refusal it ended on otherwise, or a stop it didn't foresee, which
    exits 1 as any refusal. Its words for people go to the standard error. The exit status to end with."""
    with contextlib.suppress(Exception):
        WORDS.flush()
    try:
        words = (JSON_DIR / "words").read_text(encoding="utf-8", errors="replace").rstrip("\n")
    except OSError:
        words = ""
    if words:
        print(words, file=sys.stderr)
    line = None
    if status == 0:
        try:
            line = json.dumps({"protocol": PROTOCOL, "ok": True, "changed": bool(CHANGED), "message": words,
                               "notes": [note for note in NOTES if note], **(ANSWER or {})},
                              ensure_ascii=False, separators=(",", ":"))
        except (TypeError, ValueError):
            error, status = {"code": "internal", "message": "claude-switch could not write its answer."}, 1
    elif isinstance(ERROR, dict) and isinstance(ERROR.get("code"), str):
        error = ERROR
    else:
        error = {"code": "internal", "message": f"claude-switch stopped before it answered, exit status {status}."}
        # The protocol knows 1, 2 and 75: a stop it didn't foresee is a refusal it says no more of.
        status = 1
    if line is None:
        line = json.dumps({"protocol": PROTOCOL, "ok": False, "error": error}, ensure_ascii=False,
                          separators=(",", ":"))
    with contextlib.suppress(OSError):
        os.write(ANSWER_FD, (line + "\n").encode("utf-8"))
    with contextlib.suppress(Exception):
        WORDS.close()
    # The standard output still holds the file of the words, and Windows removes no file that is open.
    with contextlib.suppress(OSError):
        os.dup2(ANSWER_FD, 1)
    shutil.rmtree(JSON_DIR, ignore_errors=True)
    return status


if __name__ == "__main__":
    os.umask(0o077)
    setup_output()
    for stop_signal in STOPS:
        signal.signal(stop_signal, stop)
    status = 1
    try:
        try:
            given = json_start(sys.argv[1:])
        except OSError:
            print('{"protocol":1,"ok":false,"error":{"code":"internal","message":"No temporary folder."}}')
            sys.exit(1)
        status = main(given)
    except SystemExit as stopped:
        status = stopped.code if isinstance(stopped.code, int) else 0 if stopped.code is None else 1
    except (OSError, ValueError) as error:
        # Where a file can't be read or written, nothing changed: the live files are only ever renamed into place.
        print(f"claude-switch: {error}", file=sys.stderr)
        if JSON and ERROR is None:
            ERROR = {"code": "internal", "message": str(error)}
        status = 1
    finally:
        cleanup()
    if JSON:
        status = json_finish(status)
    sys.exit(status)
