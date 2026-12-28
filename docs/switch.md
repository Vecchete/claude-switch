# How a switch works

This page explains what `claude-switch NAME` does to Claude Code. claude.ai in Chrome and Claude Desktop
have pages of their own, [chrome.md](chrome.md) and [desktop.md](desktop.md), and so do gateway keys,
[gateway-keys.md](gateway-keys.md).

## One ~/.claude for every account

Claude Code keeps the login in `~/.claude/.credentials.json` and the account in `oauthAccount` of
`~/.claude.json`. A switch changes those two and nothing else, so the settings, rules, MCP servers,
sessions and memory are the same on every account.

A `CLAUDE_CONFIG_DIR` per account was the first version of this tool, and it was the wrong one. The
sessions of one account disappear from the other, every account needs its own settings and MCP servers,
and the rules load twice: once as user memory, and once on the walk up from the project to the home
folder.

## The store

Each claude.ai account is one file, `~/.claude-accounts/<email>_<organization>.json`, where
`<organization>` is the first 8 characters of the organization id. The files are mode 600 in a folder of
mode 700. Each one holds:

- `name`, the name you gave the account, or nothing to show its email instead
- `login`, the part of `.credentials.json` that belongs to the account
- `oauthAccount`, the account of `~/.claude.json`
- `dead`, the day a refresh was refused, once that happened

`login` holds what Claude Code's own logout deletes with the login, read in Claude Code 2.1.314:
`claudeAiOauth`, `designOauth`, `cloudSessionsOauth`, `organizationUuid`, `trustedDeviceToken`,
`trustedDeviceEnrolledAfterRefusalAtMs` and `enterpriseGateway`. The logins of MCP servers, `mcpOAuth`,
never move. When a later Claude Code adds another field to `.credentials.json`, every switch says so,
because it doesn't move it.

## A switch, step by step

1. Every command takes the store lock, a `flock` on `~/.claude-accounts/.lock`, so one switch, sign-in
   or refresh runs at a time.
2. It repairs what an interruption left. A login that a killed refresh already rotated goes back to its
   account, and a switch cut between its two renames is completed.
3. It saves the live login to its account. Refresh tokens rotate, so the stored copy would be outdated
   otherwise. A login that Claude Code emptied after a refused refresh is never saved over the stored one.
4. It takes the locks Claude Code takes itself with `mkdir`: `~/.claude/.oauth_refresh.lock`,
   `~/.claude.lock` and `~/.claude.json.lock`. Without them, a session in the middle of a write would
   bring the previous account back. A holder touches its lock every 5 seconds, so a lock older than 15
   seconds is taken as dead.
5. It writes both files aside, then renames them over the old ones, so a running session never reads
   half a file. TERM, INT and HUP wait until the second rename, so a stop never leaves the login of one
   account under the name of the other. A file that is a symbolic link, one a dotfiles manager keeps or
   one a dev container shares with another user, is written where the link points, with the mode, owner
   and group it had, and the link stays: a rename over the link would leave the shared file on the
   previous account.
6. It clears the caches Claude Code clears at its own logout, the model and usage caches of
   `~/.claude.json` for instance. Claude Code fetches them again.
7. In the same write, it approves every move between the claude.ai accounts of the store, both ways, in
   `approvedAccountMoves` of `~/.claude.json`, where Claude Code keeps the answer `Continue, and don't ask
   again`. Since 2.1.337, Claude Code stops the next message of a session that started on another account
   than the one the machine is on, turns its Remote Control off and asks `This session belongs to another
   account`, with `Exit Claude Code` chosen. A switch made here is the move you asked for, so no session asks:
   each goes on, on the new account. The approvals you gave yourself stay.
8. In the same write, when a session is to get Remote Control back, it accepts the one-time confirmation of
   Remote Control, `remoteDialogSeen` in `~/.claude.json`. Until that's accepted, `/remote-control` opens a
   dialog, `Enable Remote Control` or `Never mind`. Where Remote Control comes on by itself, with **Enable Remote
   Control for all sessions** in `/config`, nobody may ever have run `/remote-control`, and the key below would
   leave each session waiting in that dialog. When no session had Remote Control on, nothing is accepted.
9. claude.ai in Chrome and Claude Desktop follow.

A name or an email that matches several accounts is refused, for a switch, a sign-in and a rename. Name
the accounts in the prompt (`r`) and use the names.

## Running sessions

Running Claude Code sessions read the login again at their next request, so they move to the new
account without a restart. Remote Control is the exception. Each session registers with the account the
CLI is on, so Claude Code drops it within seconds of a switch to another claude.ai account, and only
`/remote-control` registers the session with the new account, carrying its conversation over.

claude-switch runs it again for you. Before the switch it notes the running sessions, and which have
Remote Control on. It binds `Ctrl+X Ctrl+Q` to `/remote-control` in `~/.claude/keybindings.json`, beside
your own bindings, and `Ctrl+X Ctrl+R` to [`/after-switch`](#the-last-reply-again). Claude Code reads that
file again by itself, in the sessions already open too. A key runs its command at the prompt and leaves
what you typed there as it is, and it does nothing in a dialog. After the switch, `claude-switch remote`
runs in the background and presses `Ctrl+X Ctrl+Q` in each session that had Remote Control, once Claude
Code dropped it there and turned it off. The session can be at its prompt, idle or with a command of its
own running in the background, a Monitor or a background Bash, which its record in `~/.claude/sessions`
shows as `shell`, or busy with a turn: `/remote-control` runs there at once, and the turn goes on. A
session that waits on you, at a permission prompt or a question, gets the key once you answered it,
however long it waited. Claude Code keeps Remote Control on for 10 seconds after it dropped it, and until
then `/remote-control` opens a dialog that says `Remote Control isn't connected.` instead, so the key goes
15 seconds after the drop:

- In tmux, it presses the key in the pane of the session, at its prompt. It never presses in a pane
  scrolled back in copy mode or in a pane that runs another program. When the key didn't take, it types
  `/remote-control` at an empty prompt instead, but never in a busy session: its Enter could land in a
  permission prompt the turn opens.
- Outside tmux, in another terminal, over SSH or in the terminal of VS Code, only root can press a key.
  The [claude-switch-remote service](#the-claude-switch-remote-service) does it, once you install it.

When the key didn't take, a dialog was open for instance, it tries again a little later, 3 times in all.
In tmux, when the key opened that dialog anyway, it closes it with Esc, as its `Continue` does, and tries
again 15 seconds later. A notification says when Remote Control is back, and under which account, once
every session is done with, so after you answered a session that waits on you. It names the sessions it
couldn't bring back, so you can run `/remote-control` in them yourself: one where the key never took, one
that couldn't take it for 15 minutes, the time it waited on you aside, a dialog of its own left open for
instance, and one nothing can reach, a session of Desktop or of an IDE, or one outside tmux without the
service.

Remote Control can't run on a [long-lived token](gateway-keys.md#a-long-lived-token). Claude Code leaves it on
for some hours after the switch to one, then drops it with `Claude.ai login expired`. So before that switch
claude-switch sets aside the sessions that have it on, and the next switch to a claude.ai account brings it back
in them as above, however long the machine stayed on the token. A session you turned it off in meanwhile gets it
back too. That is all a switch to a token leaves out: the sessions take in the token at their next request, each
keeps its model, and the ones a limit stopped [carry on](#the-last-reply-again).

A session keeps the name you gave it, with `--name` or `/rename`. After a switch, Claude Code takes a
conversation that came over from another claude.ai account for one of another sign-in, and names its
Remote Control itself: `Chat on` and the host name, or the prefix of `--remote-control-session-name-prefix`,
then words of its next message. So once Remote Control is back, claude-switch renames the session on
claude.ai, through the endpoint Claude Code renames a session with (`PATCH /v1/sessions/ID`), with the login
of the account the machine moved to, which goes to the Anthropic API alone. That endpoint isn't documented:
when it changes, the session keeps the name Claude Code gave it. A session you didn't name gets that one too.
claude-switch never types the name after `/remote-control`: since 2.1.347 Claude Code sends what follows it
to Claude, as a message.

A session can still show Claude Code's question `This session belongs to another account`: one left open by
a switch an older claude-switch made, or one a `/login` of yours brought. It holds the next message, turns
Remote Control off, and waits with `Exit Claude Code` chosen, where Esc exits too. When the question names
two accounts kept here, claude-switch answers it as you would, `Continue, and don't ask again for ...`, then
`Continue`, one key at a time, each on what the key before showed: `Ctrl+N` down to that row, as the list
wraps around to `Exit Claude Code`, Enter on it, `Ctrl+P` from `Go Back` to `Continue`, Enter there. Never
Esc. In tmux it reads the pane. Outside tmux the
[claude-switch-remote service](#the-claude-switch-remote-service) answers it, once each time the session
waits on a dialog of its own: `strace` reads what the session draws after each key, the first `Ctrl+N` shows
which dialog is open, and in another one `Ctrl+P` puts its choice back. Then the held message goes, and
Remote Control comes back as above. A question about an account not kept here, or about a key, waits on
you, and Remote Control comes back once you answered it.

When a binding of yours takes `Ctrl+X`, `Ctrl+Q` or `Ctrl+X Ctrl+Q`, claude-switch doesn't bind that key.
It then types `/remote-control` in tmux at the empty prompt of a session that waits there only, and
nothing reaches the sessions outside tmux. The same goes for `Ctrl+R` and `Ctrl+X Ctrl+R`, and without
its key `/after-switch` goes nowhere, not even through [the waiter](#the-waiter). A `keybindings.json`
Claude Code can't read stays as it is, with neither key.

While a session nothing can reach has Remote Control on, [automatic switching](auto.md) doesn't go to a
better claude.ai account as long as the account in use has room. It stays, says so in a notification once
a day and in `claude-switch auto`, and moves on once those sessions end or the account in use runs out. A
switch you type, one a limit forces, and one to a key still go.

A phone or another computer shows the sessions once it's signed in to the account the machine moved to:
claude.ai in Chrome here follows the switch, see [chrome.md](chrome.md), but the Claude app and other
browsers keep the account they're on.

### The last reply again

The Claude app can miss the last reply of a session once Remote Control is back, and a session a usage limit
stopped waits for that limit to reset, so after a switch to another claude.ai account claude-switch tells every
running session that the account changed. A few seconds after Remote Control is back, or right after the switch in a
session that didn't have it, it hands the session `/after-switch`: through [the waiter](#the-waiter) of claude-switch
when one waits there, else by `Ctrl+X Ctrl+R`, pressed the same way as the other key, as if you typed it.
`/after-switch` is a skill it writes in `~/.claude/skills/after-switch/SKILL.md`:

> claude-switch moved this machine to another Claude account, or its account takes requests again, so a usage limit
> you met doesn't stop you anymore. If Remote Control was on here, it may have reconnected under another account, so
> the Claude app may be missing your last reply.
>
> If a usage limit stopped your last turn with work still to do, whether it cut you off or you wrapped up early
> with a summary of what's left, carry on with that work now, from where it stopped, as if the limit had reset.
> Do the same if an error stopped it. If it ended with a reply and nothing was left to do, send that reply again
> in full, as it was, without running anything. If I interrupted you, don't carry on: just say where you
> stopped. If there is nothing to repeat yet, say so in one line.

At its 5-hour limit Claude Code lets a turn wrap up: Claude stops at a point it can, and ends the turn with what's
done and what's left. Claude Code goes on with the task by itself when the limit of that account resets, not when
the machine moves to another account. So a session that wrapped up carries on, on the account the machine moved to,
when `/after-switch` comes.

A switch to a long-lived token or a key, or one that only leaves a key, takes no reply from the Claude app, and each
`/after-switch` costs a turn. So there it goes only to the sessions with work to carry on:

- one whose last turn stopped on an error of the account it was on, however long ago: a usage limit, a spent budget, a
  credit too low, a refused sign-in or an account on hold,
- one whose last turn stopped on another error of the API since the switch,
- one at its prompt in a terminal whose last turn ended in the 10 minutes before the switch, when the account the
  machine left was at its 5-hour limit, since that turn may have wrapped up.

What came into the conversation since doesn't hide the error: the news of a background task or of a subagent that
stopped with the session, or the words of a hook, which Claude Code holds in a terminal while the account is at its
limit too. An error of the account the machine went to is for the hook of [automatic switching](auto.md), which moves
on from that one. A session where you cancelled the wait for the reset with Esc stays stopped.

The watch of automatic switching gives it to the first kind too once the account in use has room again without a
switch, see [auto.md](auto.md#once-the-account-has-room-again).

Each session gets it once, and it takes a turn there, on the account the machine moved to. It goes
nowhere Remote Control didn't come back, and not to a session busy with a turn when Remote Control came
back, or that started one meanwhile, from the app or at its prompt, since what that session does shows as
it happens. When it didn't take, it tries again a little later, 3 times in all. A session of Desktop doesn't
get it, nor one without a waiter that no key reaches, outside tmux without the service or in an IDE.

A switch writes it, and `claude-switch auto on` before the first one: a session that started in a `~/.claude` with no
folder of skills doesn't know a skill written there later.

Change the words of that file as you like: claude-switch writes it only when it isn't there, or when it holds the
words of an earlier version, which a switch replaces. Those words, from 23/11/2026 to 08/12/2026, had a session
that wrapped up at its usage limit send its wrap-up again instead of carrying on. To turn `/after-switch` off, bind
`ctrl+x ctrl+r` to `null` in the `Chat` context of `keybindings.json`: the waiter gets nothing either then.

### The menu of a usage limit

In a terminal without Remote Control, Claude Code opens a menu as soon as a limit stops a turn, when that limit resets
more than 24 hours later, a weekly one for instance, or when you turned going on at a reset off:

```text
What do you want to do?
❯ 1. Stop and wait for limit to reset
  2. Wait here, then continue automatically at Dec 26, 12:45pm
  3. Upgrade your plan
```

Until it closes, what wakes the session waits behind it, the words of the hook of [automatic switching](auto.md)
too. So once the session goes on, after a switch or as its account has room again, claude-switch leaves the menu with
Enter on `Stop and wait for limit to reset`, the row it opens on, which only closes it. It presses nothing on another
row, where you moved, nor in another dialog. In tmux it reads the pane of the session. Outside tmux the
[claude-switch-remote service](#the-claude-switch-remote-service) does it. Where neither reaches the session, a
notification names it: Enter in the session, and it carries on.

### The waiter

With [automatic switching](auto.md) on, `~/.claude/settings.json` holds two more hooks of claude-switch. Claude Code
runs `~/.local/share/claude-switch/wake.sh` in the background at the start of each session and at the end of each
turn, with `asyncRewake`. One waits for each Claude Code process, on a FIFO of its own in `~/.claude-accounts/.wake`,
without a key, a terminal or root, and the others end at once. After a switch claude-switch writes the words of
`/after-switch` there, without the frontmatter of its skill. The waiter gives them to Claude and exits 2, which wakes
the session at once when it waits at its prompt, and right after its turn when it's busy. Claude reads them as
the feedback of a hook, and the session shows `Stop hook feedback`. The end of that turn starts the next waiter. When
Claude Code holds that turn, as it can after a second usage limit, claude-switch presses the key of `/after-switch` a
few seconds later, see [auto.md](auto.md#the-session-carries-on).

So `/after-switch` reaches a session outside tmux without the service, in the terminal of an IDE, and in
[Yep Anywhere](https://github.com/kzahel/yepanywhere), whose Claude Code reads the hooks of `settings.json`. A
session started before the hooks were there starts its waiter at the end of its next turn, and gets
`Ctrl+X Ctrl+R` until then. Remote Control and `/model` still need their keys: they are commands of Claude Code
itself, which nothing inside a session can run.

Claude Code keeps no record in `~/.claude/sessions` of a session of Yep Anywhere, or of another program of the
Agent SDK, so nothing tells whether it waits at its prompt. Such a session gets `/after-switch` only once a usage
limit or another error of the API stopped its last turn, and after a switch to a long-lived token or a key, or off a
key, only with work to carry on, [as above](#the-last-reply-again). A session of Desktop starts no waiter: it keeps the
login of Desktop. A run of `claude -p`, or of the Agent SDK for one prompt, starts none either: Claude Code waits for
its background hooks before such a run ends, and a waiter would hold it there. A session of the Agent SDK starts one
when it takes its messages as a stream and
shows its replies as they're written, with `--include-partial-messages`, as Yep Anywhere does. A waiter exits 0 in
every other case, when its session ends, when its process is gone and when it gets anything but those words, so it
never wakes a session in a loop. Claude Code ends it at its timeout, a week, and the end of the next turn starts
another one. Yep Anywhere stops the process of a session after an hour without activity by default, and its waiter
with it: the session starts another one when it runs again, and its next message goes out on the new account anyway.

### The model of a gateway

A switch that leaves a [gateway key](gateway-keys.md) for a claude.ai account or a long-lived token gives the
`model` of `settings.json` yours, by hand or automatic, see [auto.md](auto.md#the-model-of-each-session), and the
claude.ai model of its family where yours is one only a gateway serves. A running session keeps the model it runs
on, whatever `settings.json` says, and its next request on a model only the gateway serves fails with `There's an
issue with the selected model`. So `claude-switch remote` moves the running sessions too, after that switch, after
the removal of the key in use, after a switch between two claude.ai accounts and after one between two keys.

It reads the model each session runs on in its transcript: the model of the last request of the conversation, or
the one a `/model` there set since. For a session that sent nothing yet, the model it was started with, or the one
`settings.json` had before the switch. A session keeps that model at its version (dev-ai's model sets, R9'): a
model only a gateway serves takes the name the account gives it, the alias of its tier where Claude Code runs that
version there, `opus` for `vertex_ai/claude-opus-5-5` where Anthropic's Opus is 5.5, else Anthropic's own name of
that version, `claude-opus-5-5`. A model the account doesn't serve, `openai/gpt-6.2-sol` or `router/auto` on a
claude.ai account, gets nothing: the session stops at its next request, `There's an issue with the selected
model`, and `/model` in it picks one of the account. An alias of Claude Code and a `claude-` model of Anthropic's
stay as they are, so a switch between two claude.ai accounts changes no session's model.

Once the session waits at its prompt, with nothing typed there, claude-switch types `/model` and the name, then
Enter, and says Yes in the dialog Claude Code opens first while the conversation is cached for the model it leaves.
The name goes without `[1m]`: Opus 5.5 and Sonnet 5.5 have the longer context of their own.

- In tmux, it types in the pane of the session. When the prompt holds text, not a hint of Claude Code's, it takes
  back what it typed, sends nothing, and tries again a little later.
- Outside tmux, the [claude-switch-remote service](#the-claude-switch-remote-service) does it, on what the
  session draws: `/model` must show at the start of an empty prompt, with `/model` chosen in the list of
  commands, and the alias right after it, before Enter goes.

`/model` also saves the alias as the model new sessions start on, so claude-switch puts back the `model` the
switch gave `settings.json`, unless something else changed it since. A session whose turn an error stopped after
the switch, the request with the gateway's model for one, then gets [`/after-switch`](#the-last-reply-again) and
carries on. After a switch to another claude.ai account every session gets it, after its model. A notification
names the sessions whose model claude-switch couldn't change, outside tmux without the service, or with text left
at the prompt for 15 minutes: `/model` in them picks one of the account.

### A new default

A choice you make, `claude-switch NAME`, `use`, `set` or `group use`, can change the model new sessions start on:
a switch to a gateway key with a [default model](protocol.md#set) of its own, or a new default model of the key in
use. That model is for new sessions alone (Lucas, 2026-12-17): the running sessions keep theirs, as above, whether
you switch by hand or automatic switching does. A session stays where the account takes the model it runs on as it
is: an alias anywhere, a model of Anthropic's on an account of Anthropic's, one of a gateway key's names on that
key. Elsewhere it takes the account's name for the same model (Lucas, 2026-12-17: "if with subscription is
claude-sonnet-5.5 it will change to vertex.../claude-sonnet-5.5"): `claude-sonnet-5-5` becomes `sonnet` on a key
whose Sonnet is `vertex_ai/claude-sonnet-5-5`, and `bedrock/claude-opus-5-5` becomes `opus` on a key whose Opus is
`vertex_ai/claude-opus-5-5`, since a gateway's route is its own. A session on a model the account doesn't serve
gets nothing, as above.

A program can ask what a choice would do to the running sessions before it makes it: see
[`--dry-run`](protocol.md#what-an-act-would-do-dry-run).

### The claude-switch-remote service

On Linux, putting a key in a terminal that isn't your own takes root: the `TIOCSTI` call needs
`CAP_SYS_ADMIN`. The `dev.tty.legacy_tiocsti` setting doesn't help, as it only ever lets a program type in
its own terminal. Reading what a program of another user draws takes `CAP_SYS_PTRACE`, as `strace` does.
The claude-switch-remote service does both for claude-switch, and nothing else. It's optional, and root
installs it from the checkout:

```bash
sudo ./install.sh --root          # install or update it
sudo ./install.sh --remove-root   # take it out
./install.sh --check-root         # whether --root is due, without root
```

`--check-root` changes nothing. It exits 0 when the service is installed as the checkout has it and its socket
runs, with `strace` where apt-get can add it, 1 when `--root` is due, naming what is missing, differs or stopped,
and 3 where no systemd runs, for a program that installs claude-switch and its service.

It's a socket of systemd, `/run/claude-switch-remote.sock`, which starts the service for each request.
Any user may ask, and only for a session of their own. It presses `Ctrl+X` then `Ctrl+Q`, or `Ctrl+X` then
`Ctrl+R`, or answers Claude Code's question about the account with `Ctrl+N`, `Ctrl+P` and Enter as above, or
leaves the [menu of a usage limit](#the-menu-of-a-usage-limit) with the same keys, or
types `/model` and an alias at an empty prompt, as [above](#the-model-of-a-gateway), with Enter, and Backspace
for what it typed where the prompt held text, never anything else, and only in a Claude Code session of the
user who asks, in the foreground of a terminal of that user that waits for keys, and only when no program of
another user runs on that terminal. The question, the menu and `/model` take `strace`, which `sudo ./install.sh --root`
installs with apt-get when it's missing: without it, the question and the menu wait on you, and a session keeps the
gateway's model. The service runs under systemd, which WSL starts once `systemd=true` is under `[boot]` in
`/etc/wsl.conf`, after `wsl --shutdown` in Windows. A service installed before `/after-switch` presses
`Ctrl+Q` only, one installed before 08/12/2026 doesn't answer the question, one installed before 12/12/2026 doesn't
run `/model`, and one installed before 23/12/2026 doesn't leave the menu: update it with the same
`sudo ./install.sh --root`.
[SECURITY.md](../SECURITY.md) lists every check. What it pressed, answered and refused goes to the journal:

```bash
journalctl -u 'claude-switch-remote@*'
```

## Adding and renewing accounts

`claude-switch login` signs in beside the store, in a folder of its own, and never in `~/.claude`, so the
live account changes only on a switch. It runs `claude auth login` there, saves the new account and asks
for a name. The machine stays on its account, and claude.ai in Chrome goes back to it, see
[chrome.md](chrome.md). `claude-switch login --switch` switches to the new account once it's saved, and
`claude auth login` never sees `--switch`.

`claude-switch login NAME` renews the sign-in of an account that is already saved. The sign-in page uses
the claude.ai session of the browser, so claude.ai in Chrome goes to that account first, and the page
gets its email through `claude auth login --email`. Chrome comes back to the live account however the
sign-in ends. When the browser signs in another account anyway, that one is saved, and the account you
asked for stays as it was.

Only a new sign-in moves the day a sign-in ends, about 28 days later. The background refresh renews the
access token, not the sign-in, see [refresh.md](refresh.md). To renew the live account, `/login` in a
Claude Code session works too. Never `/login` to another account: the live login would be replaced
before its last rotation is saved. And never `/logout`, which revokes the refresh token on the server,
so the copy in the store stops working with it.

## Names

A name can't be empty, start with `-`, hold control characters, be a command of claude-switch (`list`,
`login`, `key`, `rename`, `delete`, `order`, `refresh`, `auto`, `watch`, `hook`, `remote`, `help`) or be
only digits, since a number chooses an account in the list `claude-switch` opens. Two accounts can't share a
name.
