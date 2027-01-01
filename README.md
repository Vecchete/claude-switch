# claude-switch

Switch the Claude account of a Linux machine with one command. Claude Code, claude.ai in Chrome and
Claude Desktop all move to the account you pick, and nothing else changes: the same `~/.claude`, the same
settings, rules, MCP servers, sessions and memory for every account.

```text
$ claude-switch personal
Switched to personal.
```

claude-switch is an independent project. It is not made or endorsed by Anthropic. It works on the files
where Claude Code, claude.ai and Claude Desktop keep their sign-in, so an update of one of them can break
it. [Compatibility](#compatibility) lists the versions it was tested with.

## Contents

- [Why](#why)
- [Features](#features)
- [Requirements](#requirements)
- [Install](#install)
- [Quick start](#quick-start)
- [Usage](#usage)
- [What a switch changes](#what-a-switch-changes)
- [Gateway keys](#gateway-keys)
- [Automatic switching](#automatic-switching)
- [Keeping the other accounts signed in](#keeping-the-other-accounts-signed-in)
- [Your data](#your-data)
- [Limitations](#limitations)
- [Compatibility](#compatibility)
- [Uninstall](#uninstall)
- [Documentation](#documentation)
- [Contributing](#contributing)
- [License](#license)

## Why

Claude Code keeps one login per configuration folder. With more than one Claude account, a work account
and a personal one for instance, there are two usual ways to change accounts, and both have a cost:

- `/logout` and `/login` every time. Each change asks for a sign-in, and `/logout` revokes the login of
  the account you leave.
- One `CLAUDE_CONFIG_DIR` per account. Each account then has its own settings, rules, MCP servers,
  sessions and memory, and the rules of `~/.claude` load twice.

claude-switch keeps every account signed in and swaps only the login. A switch never asks for a
sign-in, and everything else stays shared.

## Features

- One command switches Claude Code, claude.ai in Chrome and Claude Desktop, from any folder. Running
  Claude Code sessions move to the new account at their next request.
- The accounts that are not active stay signed in. A systemd user timer refreshes their logins in the
  background, and claude-switch reminds you a week before a sign-in ends.
- Keys of LLM gateways such as LiteLLM, Anthropic API keys, and the long-lived tokens `claude setup-token`
  prints are accounts too.
- `list` and the prompt show what each account has left: of its week for a subscription or a long-lived token,
  of its budget for a gateway key, with the temporary increase its gateway gives while it lasts. The credit of
  an Anthropic API key is not readable, and they say so.
- Automatic switching, once you turn it on: the machine stays on the first account with room in the order
  you added the accounts in, or the one you set, and a session that meets a limit moves to the next account and
 carries on by itself. It can count the 5-hour limit of Max and Pro too.
- A list of the accounts to drive with the arrow keys, where you switch, move an account up or down in that
  order, and turn automatic switching on or off. Also `list`, `rename`, `delete`, and Tab completion in bash.
- No token is ever printed or put on a command line. The logins stay in `~/.claude-accounts`, readable
  only by you.
- Another program can drive it: each command answers one JSON object with `--json`, a sign-in can be led from
  a web page, and a group of keys the program keeps stays apart from your accounts. See
  [docs/protocol.md](docs/protocol.md).

## Requirements

- Linux: Debian and Ubuntu, Ubuntu 22.04, 24.04 and 26.04 on WSL too. macOS is not supported, because Claude
  Code keeps its login in the Keychain there. A Windows port is in [windows/](windows/README.md), and it's still
  experimental.
- bash 4.3 or later with GNU coreutils, `jq` 1.6 or later, `flock` from util-linux, Python 3.8 or later, the
  certificates of `ca-certificates`, and Claude Code with `claude` in the `PATH`.
- A systemd user session, for the background refresh. Without one, in a dev container for instance, the rest
  works and `install.sh` says which timers don't run. WSL runs systemd once `systemd=true` is under `[boot]` in
  `/etc/wsl.conf`, after `wsl --shutdown` in Windows.
- Optional: `notify-send` for desktop notifications, bash-completion for Tab completion, `strace` for the
  [claude-switch-remote service](#remote-control-outside-tmux), Google Chrome or Chrome Beta for claude.ai,
  and Claude Desktop, the Linux beta from Anthropic.

`install.sh` installs the packages of these that are missing with apt-get, through sudo, which asks for your
password: `jq`, `util-linux`, `python3` and `ca-certificates`, then `libnotify-bin` and `bash-completion`, and
`strace` with the service. Elsewhere than on Debian and Ubuntu it says which to install.

## Install

```bash
git clone https://github.com/Vecchete/claude-switch.git
cd claude-switch
./install.sh
```

`install.sh` installs the packages that are missing, see [Requirements](#requirements), copies the files to
where they run from and enables the refresh timer, and the watch timer while
[automatic switching](#automatic-switching) is on. It needs root for the packages alone, and changes nothing
else:

| File | Installed to |
|---|---|
| `bin/claude-switch` | `~/.local/bin/claude-switch` |
| `share/chrome-host.py`, `share/desktop.py`, `share/usage.py`, `share/signin.py`, `share/chrome-extension/`, and the commit it was installed from, in `version` | `~/.local/share/claude-switch/` |
| `share/completion.bash` | `~/.local/share/bash-completion/completions/claude-switch` |
| `systemd/claude-switch-refresh.service` and `.timer`, `systemd/claude-switch-watch.service` and `.timer` | `~/.config/systemd/user/` |
| The manifest of the Chrome native messaging host | `NativeMessagingHosts/` in `~/.config/google-chrome` and `~/.config/google-chrome-beta`, when they exist |

`~/.local/bin` must be in your `PATH`. Debian and Ubuntu add it at login once the folder exists, so log
in again after the first install if your shell can't find `claude-switch`.

To update, pull and run `install.sh` again. It only copies what changed. `./install.sh --check` lists
what differs from the checkout and the packages that are missing, and changes nothing. A program that installs
the packages its own way runs `./install.sh --no-packages`, which never runs apt-get or sudo: when a package it
needs is missing, it prints `missing: PACKAGE` and installs nothing.

```bash
git pull
./install.sh
```

### claude.ai in Chrome

To have claude.ai in Chrome follow the switch, load the companion extension once:

1. Open `chrome://extensions` and turn on Developer mode.
2. Click Load unpacked and pick `~/.local/share/claude-switch/chrome-extension`. In the file picker,
   Ctrl+L lets you type the path.

`install.sh` writes the host manifest only for the Chrome folders that exist, so run it again after you
install Chrome. [docs/chrome.md](docs/chrome.md) says how the swap works.

### Claude Desktop

Nothing more to do. When Claude Desktop is installed, it follows the switch.

### Remote Control outside tmux

After a switch to another claude.ai account, claude-switch brings Remote Control back in the sessions that
run in tmux, and asks each of them for its last reply again, which the Claude app may miss. For those in
another terminal, over SSH or in the terminal of VS Code, install the claude-switch-remote service, which
runs as root to press the keys there, answers Claude Code's question about the account there with `strace`,
and types `/model` there after a switch that leaves a gateway key or changes the model by hand, as in tmux:

```bash
sudo ./install.sh --root
```

[docs/switch.md](docs/switch.md#the-claude-switch-remote-service) says what it does, and
[SECURITY.md](SECURITY.md) what it checks first.

## Quick start

1. Run `claude-switch list`. The first time any claude-switch command runs, it saves the account Claude
   Code is signed in to, and `list` shows it with a `*`.

2. Add your other accounts, one at a time:

   ```bash
   claude-switch login
   ```

   It opens the Claude sign-in page in your browser. Sign in with the other account, then give it a
   short name, or press Enter to keep its email as the name. When the browser offers an account that is
   already saved, change accounts on that page or open the link in a private window. In the prompt, `a`
   asks for the kind of account first: `s` signs in a subscription, and `k` keeps an API key or a gateway
   key. For a key it asks for a name and the URL of the gateway (Enter for the Anthropic API). Then it asks
   whether to switch to the new account once it's added, no by default, and signs it in or asks for the key.

3. Switch:

   ```bash
   claude-switch personal          # by name
   claude-switch you@example.com   # or by email
   claude-switch                   # or pick one in the list it opens
   ```

```text
$ claude-switch list
  ACCOUNT                      EMAIL                                PLAN   UNTIL       LEFT
* work                         you@company.example                  team   12/12/2026  49% until Fri 22:00
  personal                     you@example.com                      ultra  05/12/2026  none until Tue 09:00
  team-gw                      https://llm.company.example          key    -           $21.80 until 01/12
```

`UNTIL` is the day the sign-in of the account ends, or the day a long-lived token stops being valid, a year
after claude-switch kept it. For a token an older claude-switch kept, the year counts from the last change of its
file. `LEFT` is what the account has left: of its week, until the week resets, or of the budget of a gateway key,
a temporary increase of it included while it lasts. See [docs/auto.md](docs/auto.md#what-list-shows).

## Usage

| Command | What it does |
|---|---|
| `claude-switch` | Opens the list of the accounts, see [The list](#the-list): Enter switches to the one chosen, Shift+Up and Shift+Down move it in the order, `a` adds an account, a subscription, a key or a long-lived token, `r` renames it, `b` says which claude.ai account a long-lived token backs up, `d` deletes it, `q` quits. Two checkboxes turn automatic switching and its 5-hour limit on and off. A switch with Enter turns automatic switching off. |
| `claude-switch NAME` | Switches to the account `NAME`, a name or an email. |
| `claude-switch list` | Prints the accounts and what each has left. `*` marks the active one. |
| `claude-switch login [ACCOUNT] [--switch] [OPTIONS]` | Signs in an account and saves it, without switching unless with `--switch`. With `ACCOUNT`, renews the sign-in of that account. `OPTIONS` go to `claude auth login`. |
| `claude-switch order [NAME...]` | Puts the accounts `NAME...` first, in that order, the others after them, or prints the order. Automatic switching takes the first account with room in it. An account added later goes to its end. |
| `claude-switch order --by-kind [KIND...]` | Ranks the accounts by kind, those added later too, the kinds `KIND...` first. |
| `claude-switch backup NAME --of ACCOUNT` | Keeps the long-lived token `NAME` as the backup of the claude.ai account `ACCOUNT`, the same subscription: it comes right after it and takes its place while it can't sign in. `--none` in place of `--of ACCOUNT` ends that. A link taken away, the token made by another account, stays said in `list` until the token backs up an account again, or none. See [docs/auto.md](docs/auto.md#a-long-lived-token-as-a-backup). |
| `claude-switch rename NAME NEW_NAME` | Renames an account. |
| `claude-switch delete NAME` | Deletes an account: a gateway key as `key remove` does, a claude.ai account with its login saved here and its saved sessions of Chrome and Desktop. Not the account Claude Code is on. |
| `claude-switch key import NAME` | Saves the gateway key in `~/.claude/settings.json` as the account `NAME`. |
| `claude-switch key add NAME [--switch] [OPTIONS]` | Saves another gateway key, or a long-lived token of `claude setup-token`, and switches to it with `--switch`. Its token is asked on the terminal, where it shows as you type or paste it, or read from the standard input. `--backup-of ACCOUNT` keeps a long-lived token as the backup of that claude.ai account at once. |
| `claude-switch key renew NAME` | Gives a gateway key or a long-lived token a new token. |
| `claude-switch key remove NAME` | Forgets a gateway key or a long-lived token. |
| `claude-switch set NAME --field ID=VALUE...` | Changes what a gateway key holds besides its token: a model name, such as `default_model`, the model a session opened while it is in use starts with, `models`, the models it serves, or `model_picker`, its rows of the `/model` picker. On any other account, its `default_model` alone. A running session keeps its model through every switch, see [docs/auto.md](docs/auto.md#the-model-of-each-session). |
| `claude-switch refresh [--force]` | Refreshes the logins of the accounts that are not active. The timer runs it for you. |
| `claude-switch auto [on\|off]` | Turns automatic switching on or off, or says how it stands. |
| `claude-switch auto order [KIND...]` | Says which kind of account comes first, `ultra`, `max` or `key`, or prints the order. It takes the place of the order of the accounts, and ranks those added later too. |
| `claude-switch auto 5-hour [on\|off]` | Counts the 5-hour limit of Max, Pro and the other plans too, or only the week, or says which. |
| `claude-switch use NAME` | Switches to the account `NAME`, as `claude-switch NAME` does, by its id too. |
| `claude-switch group [use GROUP \| move NAME GROUP]` | Says the groups, puts the machine on an account of `GROUP`, or moves an account to `GROUP`: `own` holds your accounts, `proxy` gateway keys another program keeps. See [docs/protocol.md](docs/protocol.md#groups). |
| `claude-switch protocol` | Says the versions of the protocol other programs drive claude-switch with. |
| `claude-switch help` | Prints the help, as `-h` and `--help` do. |

Tab completes the commands and the account names and emails in bash, once bash-completion is installed.

### The list

`claude-switch` in a terminal opens the list of the accounts, in the order automatic switching takes them,
with the arrow keys to drive it:

```text
Claude Code accounts

   1) personal  you@example.com              ultra  until 05/12/2026  none until Tue 09:00
 > 2) work      you@company.example          team   until 12/12/2026  49% until Fri 22:00  active
   3) team-gw   https://llm.company.example  key                      $21.80 until 01/12

   [x] Switch automatically to the first account with room
       [ ] Switch at the 5-hour limit too

   Enter: switch to it    Up/Down: choose    Shift+Up/Down or +/-: move it
   a: add an account    r: rename it    d: delete it    q: quit
```

| Key | What it does |
|---|---|
| Up, Down, a number | Chooses an account or a checkbox. It opens on the active account. |
| Enter | Switches to the account chosen, as `claude-switch NAME` does, and ends. On a checkbox, turns it on or off, as Space does. |
| Shift+Up, Shift+Down | Moves the account chosen up or down in the order, kept at once. Alt or Ctrl with Up and Down, and `+` and `-`, do the same, for a terminal that doesn't send Shift with an arrow. |
| `a` | Adds an account: `s` signs in a subscription, `k` keeps an API key or a gateway key, `t` a long-lived token, and asks which claude.ai account the token backs up, Enter for none. |
| `r`, `d` | Renames the account chosen, or deletes it, no by default. |
| `b` | On a long-lived token, says which claude.ai account it backs up, by its number, `0` for none. Its row shows `backup of NAME` then. |
| `q`, Esc, Ctrl+D | Ends it. With automatic switching on, after a move, the machine goes to the first account with room in the new order then, not at each move. |

The first checkbox is `claude-switch auto on` and `off`, the second `claude-switch auto 5-hour on` and
`off`. A switch you make there turns automatic switching off, as `claude-switch NAME` does. While a switch
an earlier claude-switch held still holds its account, a line under them, `Let go of NAME, chosen by hand`,
gives the machine back to automatic switching with Enter. In a terminal narrower than a row, the email or
URL is cut first, then left out, then until when the sign-in lasts and the plan, so what is left and the
active mark stay.

> [!WARNING]
> Don't run `/logout` in Claude Code on an account you want to keep. It revokes the login on the
> server, and the copy claude-switch saved stops working with it. `/login` to renew the active account
> is fine, and so is `claude-switch login NAME`.

## What a switch changes

- **Claude Code**: the login in `~/.claude/.credentials.json` and the account in `~/.claude.json`. New
  sessions start on the new account, and running sessions move to it at their next request. Every move
  between the claude.ai accounts is approved in `~/.claude.json` with it, as `Continue, and don't ask again`
  does, so no running session stops to ask `This session belongs to another account`. When a session is to
  get Remote Control back, its one-time confirmation is accepted there too.
- **claude.ai in Chrome**: the claude.ai session cookies, swapped by the companion extension. The
  claude.ai tabs reload on the new account. See [docs/chrome.md](docs/chrome.md).
- **Claude Desktop**: its claude.ai session and the tokens of its Code tab. Desktop has to be closed for
  that, so when it's open, claude-switch asks whether to restart it, Yes by default, and an automatic
  switch restarts it without asking. The Code sessions it had open go over to the list of the new account.
  See [docs/desktop.md](docs/desktop.md).
- **A gateway key**: its entries in the `env` of `~/.claude/settings.json`. See [Gateway keys](#gateway-keys).
- **A long-lived token**: the login in `~/.claude/.credentials.json`, as for a claude.ai account, and no account
  in `~/.claude.json`. See [Gateway keys](#gateway-keys).

When `~/.claude.json` or the login in `~/.claude` is a symbolic link, to a file a dev container shares with
another user for instance, the switch writes the file the link stands for, with its mode, owner and group, and
the link stays.

Everything else stays as it is: settings, rules, MCP servers and their logins, projects, sessions,
memory, and the preferences of Chrome and Desktop. Each account keeps its own conversations on claude.ai.
[docs/switch.md](docs/switch.md) has the details.

## Gateway keys

When you reach Claude through an LLM gateway such as LiteLLM, its key, URL and model names sit in the
`env` of `~/.claude/settings.json`, and Claude Code takes that key before the claude.ai login.
claude-switch keeps such a key as one more account:

```bash
claude-switch key import work-gw              # save the key settings.json holds now
claude-switch key add team-gw --like work-gw  # another token for the same gateway and models
claude-switch key add console --api-key       # an Anthropic API key
claude-switch team-gw                         # switch to a key
claude-switch personal                        # back to a claude.ai account
```

A switch to a key puts its entries in `settings.json`, and a switch to a claude.ai account empties them
again. Running sessions follow both ways. On a claude.ai account, the `model` of `settings.json` that new
sessions start on follows too: a model of the gateway, `vertex_ai/claude-opus-5-5[1m]` for instance, becomes
the claude.ai one of its family, `opus[1m]`, by the first of `opus`, `fable`, `sonnet` and `haiku` its name
holds, and one whose name holds none goes, for the account's default. A running session on a model of the
gateway moves the same way at its empty prompt, where claude-switch types `/model` and the alias, in tmux and
through the claude-switch-remote service outside it. A switch to an Anthropic API key also
approves it for Claude Code, as **Use custom API key** in `/config` does, since an interactive session uses no
key it hasn't approved.
While a key is among the accounts, claude-switch also sets `CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG=1` in that
`env`, unless you set it, since Claude Code keeps no `don't ask again` for a session that moves to or from a
key. claude.ai in Chrome and Claude Desktop stay on their account. [docs/gateway-keys.md](docs/gateway-keys.md)
explains the rest.

A long-lived token, which `claude setup-token` prints for a machine without a browser, is kept the same way. A
switch to it puts it in `~/.claude/.credentials.json` as the login, so the sessions that read that file follow it, as
they follow a switch between claude.ai accounts:

```bash
claude-switch key add ci                      # paste the token, sk-ant-oat01-...
claude-switch ci                              # switch to it
```

It ranks as the plan it was made on, and what it has left is read from the headers the Anthropic API answers a
request for no output with. Remote Control doesn't run on it. See
[docs/gateway-keys.md](docs/gateway-keys.md#a-long-lived-token).

## Automatic switching

```bash
claude-switch auto on
```

From then on, the machine stays on the best account that has room left:

- The best is the first one with room in the order of the accounts. That is the order you added them in, until
  you move one in [the list](#the-list) or with `claude-switch order NAME...`. An account you add goes to the end,
  so adding an API key bills nothing while an account before it has room.
- The kinds rank only if you ask for them, with `claude-switch order --by-kind` or `auto order`: an Ultra
  subscription first, then a key, then Max and the other plans, which have a 5-hour limit. A long-lived token
  ranks as the plan it was made on. `claude-switch auto order max` puts Max first on this machine, for instance.
  Both take the place of your order and rank the accounts added later too. Within a kind, the account in use stays
  until it runs out, so one is used up before the next starts. Otherwise the allowance that resets first goes
  first.
- Several accounts kept by an earlier claude-switch with no order set go on ranking by kind that way. The next
  one you add fixes the order they have then and goes after them.
- A key another program adds as a fallback, with `add --last`, comes after the accounts kept then. What you add
  later goes behind it, and you move either one where you want it. A long-lived token kept as the backup of an
  account, with `claude-switch backup`, comes right after it, and takes its place while that account can't sign in.
- Only the week counts, unless `claude-switch auto 5-hour on`, or the second checkbox of the list, counts
  the 5-hour limit of Max, Pro and the other plans too: an account that used up its 5 hours has no room
  until they reset, so the machine moves to the next one, and comes back then.
- When a session meets a limit, a hook claude-switch adds to `~/.claude/settings.json` moves the machine to
  the next account and wakes the session, which sends its request again on the new account.
- Every 5 minutes while a Claude Code session is open, a timer checks the accounts and goes back to a better
  one once its limit resets, or once a limit reset, `Reset for free` in the Usage settings of Claude, gives
  it room before then.
- The sessions a limit stopped earlier carry on too: after a switch to any account, a long-lived token or a key
  included, and once the account in use has room again without one.
- A switch you type turns automatic switching off, and says so: the machine stays on the account you chose
  until `claude-switch auto on`, which goes at once to the first account with room.
- After you add an account, or sign one in again once it was signed out, the accounts are ranked at once. The
  machine goes to a new one only when none before it has room. Added with `--switch`, the machine goes to it right
  away, and the next check moves on when an account before it has room.
- An automatic switch between two claude.ai accounts restarts Claude Desktop without asking. After a limit a Code
  session of Desktop met, it's restarted within 5 minutes, once none of its sessions is in the middle of a turn.

`claude-switch auto off` takes the hook and the timer out again. [docs/auto.md](docs/auto.md) has the
details.

## Keeping the other accounts signed in

The access token of an account lasts about 8 hours, and an account that is not active has no session to
renew it. The `claude-switch-refresh` timer runs `claude-switch refresh` 2 and 15 minutes after boot,
then every 4 hours, and renews the logins close to expiring. It never touches the active account, which
belongs to the running sessions. Where none renewed that one, claude-switch does before it reads what the
account has left.

A sign-in lasts about 28 days, and only a new sign-in moves its end. From 7 days before, `list`, the
prompt and every switch say when it ends, with the command that renews it:

```text
claude-switch: The sign-in of work ends on 09/12/2026, in 7 days. Sign in again before then: claude-switch login work
```

From 3 days before, the refresh also shows a desktop notification. See [docs/refresh.md](docs/refresh.md).

## Your data

claude-switch keeps what it saves in `~/.claude-accounts`, a folder only you can read (mode 700, files
mode 600):

| Path | What it holds |
|---|---|
| `<email>_<organization>.json` | A claude.ai account: its name and its login |
| `key_<name>.json` | A gateway key or a long-lived token |
| `.web/<account>.json` | The claude.ai session cookies saved for Chrome |
| `.desktop/<account>.json` | The Claude Desktop sign-in, still encrypted by Desktop |
| `.usage/<account>.json` | What the account had left when it was last read |

The folder also holds small state files: the lock, the notifications already shown, the socket of the
Chrome host, a switch that waits for Chrome, and what automatic switching keeps, see
[docs/auto.md](docs/auto.md#files). The account files hold logins, so keep the folder out of backups you
share and out of any repository.

`claude` signs you in and renews the logins. claude-switch itself asks a server for what an account has
left: `https://api.anthropic.com/api/oauth/usage` with the login of that account, the headers of
`https://api.anthropic.com/v1/messages` for a request that asks for no output with a long-lived token, and the
`/key/info` of a gateway with that gateway's own key. After a switch, it gives a session of Remote Control
back the name of its Claude Code session, through `https://api.anthropic.com/v1/sessions/ID` with the login
of the account the machine moved to. The Chrome host only asks `https://claude.ai/api/account` which account a
session belongs to, with that session's own cookies. [SECURITY.md](SECURITY.md) has the details and says how to
report a problem.

## Limitations

- Only Google Chrome and Chrome Beta get the native host manifest. Chromium, Brave, Edge and Firefox
  don't follow the switch, and only one Chrome profile at a time does.
- The Claude in Chrome extension keeps a login of its own, which claude-switch can't switch.
- Claude Desktop must be closed for a switch, so an open Desktop is restarted unless you say no, and on
  an automatic switch without asking. The first Remote Control session of an account in Chrome or in
  Desktop asks for one sign-in.
- A switch to another claude.ai account takes Remote Control from the sessions. claude-switch brings it
  back in each, at its prompt or in the middle of a turn, in tmux, and outside tmux with the
  claude-switch-remote service, under the name you gave the session, and names the others. That name goes
  through an endpoint of claude.ai Anthropic doesn't document: when it changes, the sessions come back
  under a name Claude Code makes up. While one it can't reach has Remote Control on, automatic switching
  doesn't go to a better claude.ai account until the one in use runs out. A phone or another browser shows
  the sessions once it's signed in to the new account.
- Remote Control doesn't run on a long-lived token, so automatic switching doesn't go to a better one while a
  session has Remote Control on. The sessions that had it get it back at the next switch to a claude.ai
  account. Each reading of a long-lived token counts a few tokens of input against its subscription.
- After that switch, every running session it can reach gets `/after-switch`, which tells it the account
  changed: a session a usage limit stopped carries on with its work, another sends its last reply again. One
  turn in each, on the new account. After a switch to a long-lived token or a key only the sessions with work to
  carry on get it. With automatic switching on, a waiter Claude Code runs in each session
  takes it from inside, outside tmux, in an IDE and in Yep Anywhere too, and the key goes only where none
  waits. [docs/switch.md](docs/switch.md#the-last-reply-again) says how to change its words or turn it off.
- In a terminal without Remote Control, Claude Code opens a menu at a limit that resets more than 24 hours later, and
  nothing wakes the session until it closes. claude-switch closes it in tmux, and outside tmux with the
  claude-switch-remote service. Elsewhere a notification names the session, and Enter in it does.
- After a switch that leaves a gateway key, each running session it can reach on a model only the gateway
  serves gets `/model` and the claude.ai model of its family typed at its empty prompt, which also saves that
  model for new sessions, so claude-switch puts back the `model` of `settings.json` after it. A choice by hand
  that changes the model new sessions start on, a gateway key with a default model of its own for instance,
  moves each running session it can reach to that model the same way. A session with text left at its prompt,
  or outside tmux without the service, keeps its model, and a notification names it.
- What a subscription has left comes from an endpoint Anthropic doesn't document. When it changes, `list`
  shows `-` and automatic switching moves on only when a session meets a limit.
- Automatic switching wakes a session through a `StopFailure` hook with `asyncRewake`, checked with Claude
  Code 2.1.329. Its documentation says it ignores the exit status of that hook, so a later version could
  stop waking sessions.
- An update of Claude Code, claude.ai or Claude Desktop can change where the sign-in is kept. When Claude
  Code adds a login field claude-switch doesn't know, every switch says it doesn't move it.

## Compatibility

| Part | Tested with |
|---|---|
| Linux | Ubuntu 24.04 and 22.04 |
| Claude Code | 2.1.314, 2.1.326, 2.1.327, 2.1.329 and 2.1.330 |
| jq | 1.6 and 1.7 |
| Chrome | Chrome Beta 155 |
| Claude Desktop | 4.4212.0, the Linux beta from Anthropic's apt repository |
| Windows port | Windows 11 with Claude Code 2.1.302, 2.1.332 and 2.1.358, Chrome 156 and Claude Desktop 4.23118.0 |

A newer version may work as well. When it doesn't, please open an issue with the versions you run.

## Uninstall

From the checkout:

```bash
sudo ./install.sh --remove-root   # when the service of root is installed
./install.sh --remove
```

`--remove` turns automatic switching off and takes out the command, its files, its timers and the native
messaging host of Chrome. It also takes out what claude-switch wrote in `~/.claude`: its hooks and the longest wait at
a limit in `settings.json`, the `ctrl+x ctrl+q` and `ctrl+x ctrl+r` bindings in `keybindings.json`, and the skill
`after-switch`. What you changed there stays.

Then remove Claude account switch in `chrome://extensions`. Claude Code stays on the account it is on.
`~/.claude-accounts` still holds the logins of every account: delete it once you don't need them anymore.

## Documentation

- [How a switch works](docs/switch.md)
- [Gateway keys](docs/gateway-keys.md)
- [Automatic switching](docs/auto.md)
- [Keeping the other accounts signed in](docs/refresh.md)
- [claude.ai in Chrome](docs/chrome.md)
- [Claude Desktop](docs/desktop.md)
- [Troubleshooting](docs/troubleshooting.md)
- [The protocol other programs drive it with](docs/protocol.md)
- [Tests](docs/testing.md)
- [The Windows port](windows/README.md)

## Contributing

Bug reports and pull requests are welcome. [CONTRIBUTING.md](CONTRIBUTING.md) says how to run the tests,
which never touch your own accounts, and what a pull request needs. To report a security problem,
follow [SECURITY.md](SECURITY.md) instead of opening an issue.

## License

claude-switch is released under the [MIT License](LICENSE).
