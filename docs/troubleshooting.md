# Troubleshooting

The messages of claude-switch start with `claude-switch:`, and those of the Chrome companion with
`claude.ai in Chrome:`. This page goes through the ones that need you to do something, and a few problems
that come without a message.

## A switch refuses

### `~/.claude/settings.json holds a gateway key several accounts keep, which a switch can't tell apart, nothing changed.`

Two saved accounts keep the gateway token `settings.json` holds, and its other entries, changed by hand,
match neither, so a switch can't say which account they belong to and would lose them. Delete the account
you don't use, and the next command saves those entries to the other one:

```bash
claude-switch delete NAME
```

A token no account keeps stops nothing: claude-switch keeps it first as an account named after its gateway,
and says so. Rename that account, or forget the token with `claude-switch key remove NAME`, which also
empties it in `settings.json`. See [gateway-keys.md](gateway-keys.md#a-token-no-account-keeps).

### `NAME was signed out, nothing changed.` or `The login of NAME ended on DATE, nothing changed.`

The server refused to refresh that account, or its sign-in ended. Sign in again:

```bash
claude-switch login NAME
```

Without automatic switching the machine stays on its account, unless `--switch` puts it on NAME. With
automatic switching on, the accounts are ranked as soon as its login is renewed, and the machine goes
to NAME when it comes first. It keeps its place in the order.

### A session stops with `Login expired`

The sign-in of the account in use ended. With [automatic switching](auto.md) on and another account with room, the
machine moves there and the session carries on by itself. Otherwise sign in again with `claude-switch login NAME`, or
switch to another account, then write in the session.

### `Several accounts match NAME.`

That name or email belongs to more than one saved account, the same email in two organizations for
instance. Give the accounts different names in the prompt (`r`) or with `claude-switch rename`, then
switch by name.

### `A running session holds PATH, nothing changed. Try again.`

A Claude Code session held one of its own locks for more than 20 seconds. Wait a moment and run the
switch again.

### `A running session wrote over the switch. Run it again.`

A session wrote its login back while the switch was writing. Run the same switch again.

### `~/.claude/settings.json is PATH, in a folder this user can't write, nothing changed.`

`settings.json` is a link to a file in a folder you can't write, the read-only store of a dotfiles
manager for instance. A switch from or to a gateway key has to write that file. Make it writable, or
keep your gateway keys out of claude-switch.

### `~/.claude/settings.json can't be read as JSON, nothing changed.`

Fix the JSON of `settings.json`, then switch again. Claude Code can't read the file either.

## Waiting

### `Waiting for the background refresh of an account...`

Another claude-switch command holds the store, usually the background refresh. The switch waits up to 5
minutes, then gives up with `The accounts stayed locked for 5 minutes, nothing changed.` When it gives
up, look at the last runs of the refresh:

```bash
journalctl --user -u claude-switch-refresh.service
```

## Chrome and Desktop

### `claude.ai in Chrome: the companion is not running, it opens NAME when it starts.`

Chrome is closed, or the extension is not loaded. With Chrome closed, that's expected: Chrome follows
when it starts. With Chrome open, load the extension in `chrome://extensions`, see
[chrome.md](chrome.md#setup).

### `claude.ai in Chrome did not follow` and `Switch claude.ai in Chrome by hand this time.`

The Chrome host answered with an error, printed on the first line. Claude Code switched anyway. Check
the state of Chrome:

```bash
~/.local/share/claude-switch/chrome-host.py --status
```

### `claude.ai in Chrome: no session saved for NAME yet, sign in there once.`

That account was never open in this Chrome, so there is no session to put back. Sign in on claude.ai
once, and the next switch saves the session.

### claude.ai asks to sign in after a switch

The saved session of that account expired after 28 days without using the account on claude.ai. Sign in
once, and the next switch saves the new session.

### Remote Control asks to sign in after a switch

The first Remote Control session of an account in a browser or in Desktop asks for a fresh sign-in.
After that the registration moves with the account. See [chrome.md](chrome.md#remote-control).

### Remote Control didn't come back after a switch

The notification `Remote Control is off in ...` names the sessions where `claude-switch remote` couldn't
run `/remote-control`: one outside tmux without the claude-switch-remote service, one of Desktop or of an
IDE, a pane scrolled back in copy mode for 15 minutes, or one where the key didn't take 3 times, a dialog
left open for instance. A session that waits on you, at a permission prompt or a question, is waited for
as long as it waits, and the notification comes once you answered it. Run `/remote-control` in a session
it names. When the sessions are back but don't show on your phone or another computer, sign that device in
to the account the machine moved to: the sessions are under that account now.

A session that shows `Remote Control isn't connected.`, with `Disconnect this session` and `Continue`, got
`/remote-control` before Claude Code had turned Remote Control off: it keeps it on for 10 seconds after a
switch dropped it. Choose `Continue` or press Esc, then run `/remote-control` again. In tmux claude-switch
does that by itself.

The key is `Ctrl+X Ctrl+Q`, bound in `~/.claude/keybindings.json`. When a binding of yours takes
`Ctrl+X` or `Ctrl+Q`, claude-switch can't bind it: it then types `/remote-control` in tmux at an empty
prompt only. Outside tmux, `journalctl -u 'claude-switch-remote@*'` says what the service pressed and
what it refused, and why: a session that wasn't the foreground of its terminal, or a program of another
user on that terminal, `sudo` for instance.

In a dev container that shares `~/.claude` with another user, `ls -ld ~/.claude/sessions` has to name you as the
owner. A session closes that folder to everyone else at its start, which only its owner may do, and Claude Code keeps
no record of a session that can't: claude-switch then knows none of them, and nothing says so but `claude --debug`,
with `[concurrentSessions] register failed: EPERM`. Give yourself the folder with `sudo chown "$USER"
~/.claude/sessions`, then start the sessions again.

A session you named with `--name` or `/rename` that shows another name in the Claude app after a switch
was renamed by Claude Code, which names Remote Control itself when the conversation came from another
account. claude-switch gives the name back by a rename on claude.ai, through an endpoint Anthropic doesn't
document, which then refused. Rename the session on claude.ai. `/remote-control NAME` doesn't name it any
more: since 2.1.347 Claude Code sends `NAME` to Claude, as a message.

On a Claude Code older than 2.1.330, the mobile app can show a session as working after Remote Control was
turned on mid-conversation, which is what `/remote-control` after a switch does. Exit such a session and
resume it with `claude --resume` to run the installed version.

### A session asks `This session belongs to another account` after a switch

Claude Code 2.1.337 and later stop the next message of a session that started on another account than the
one the machine is on, `/after-switch` or a background task's for instance, turn its Remote Control off,
and ask whether to exit, change the login, copy the session or continue, with `Exit Claude Code` chosen and
Esc exiting too. claude-switch approves every move between its claude.ai accounts with each switch, before
the account changes, so its switches don't bring the question. You meet it after a switch made by an older
claude-switch, or by `/login` in a session. The next switch answers it when it names two accounts kept
here, in tmux, and outside tmux once the claude-switch-remote service runs with `strace` beside it, see
[switch.md](switch.md#running-sessions). `journalctl -u 'claude-switch-remote@*'` says why the service left
one to you. Elsewhere choose `Continue, and don't ask again for ...`, then `Continue`, and run
`/remote-control` in the session. Claude Code offers `don't ask again` only
between two claude.ai sign-ins, so while a key is among the accounts, claude-switch turns the question off
for the sessions that start after, see [gateway-keys.md](gateway-keys.md#the-question-about-the-account).

### A session waits at a menu, or retries for hours, after its account met a limit

Automatic switching moved the machine, but a session stands still:

- **`What do you want to do?` in a terminal.** Claude Code opens that menu at a limit that resets more than 24 hours
  later, and the words that wake the session wait behind it. claude-switch leaves it in tmux, and outside tmux once the
  claude-switch-remote service runs with `strace` beside it. Elsewhere a notification names the session: press Enter in
  it, and it carries on. `journalctl -u 'claude-switch-remote@*'` says why the service left one to you.
- **`Continuing automatically at ...` in a terminal.** Claude Code's own wait for the reset. A session claude-switch woke
  shows it until then, though it works on the new account, and Claude Code asks it once more to go on after the reset,
  unless you wrote in it since. Esc at the empty prompt ends that wait.
- **`Automatic continue cancelled` in a terminal.** You pressed Esc during that wait: the session stays stopped until
  you write in it, also after a switch.
- **Claude Code retries until the reset, in Yep Anywhere for instance.** Such a program has Claude Code wait a limit out
  inside the request, on the account it went out on. `claude-switch auto on` keeps that wait to a minute, see
  [auto.md](auto.md#a-program-that-waits-a-limit-out). Claude Code takes it in from 2.1.301 on. An older one, or a value
  of your own in `CLAUDE_CODE_RETRY_WATCHDOG_MAX_USAGE_LIMIT_WAIT_MS`, waits on: stop the turn and send the message
  again.

### A session sends its last reply again after a switch

That's `/after-switch`, which claude-switch runs in every running session once Remote Control is back, so
the Claude app shows the last reply, and a session a usage limit stopped carries on with its work. Change what
it asks in `~/.claude/skills/after-switch/SKILL.md`, or turn it off: bind `ctrl+x ctrl+r` to `null` in the `Chat`
context of `~/.claude/keybindings.json`. See [switch.md](switch.md#the-last-reply-again). When the waiter of
claude-switch gave it, the session shows `Stop hook feedback` before the reply.

### `The model didn't follow in NAMES`

After a switch that left a gateway key, or a choice by hand that changed the model, the notification names the
sessions `claude-switch remote` couldn't move to their new model: one outside tmux without the claude-switch-remote
service, one of Desktop or of an IDE, one with text left at its prompt or a dialog open for 15 minutes, or one where
`/model` didn't take 3 times. A session on the model of a gateway the account doesn't serve fails at its next request
with `There's an issue with the selected model`. Run `/model` in a session it names to pick a model of the account.
Outside tmux, `journalctl -u 'claude-switch-remote@*'` says what the service typed and what it refused, and why. See
[switch.md](switch.md#the-model-of-a-gateway). claude-switch before 16/12/2026 called it `The gateway's model stays in
NAMES`.

### A session that met its usage limit doesn't carry on after the switch

At the limit, Claude Code lets the turn wrap up, and the session ends it with what's done and what's left.
`/after-switch` tells it the account changed, so it carries on with what's left. Before 08/12/2026 its words had
the session send that wrap-up again instead, and stop: the next switch replaces those words, unless you changed
them. A session claude-switch can't reach gets nothing: one outside tmux without the claude-switch-remote service
that has no [waiter](switch.md#the-waiter) yet, one of Yep Anywhere whose last turn ended without an error, or one
where Ctrl+X Ctrl+R is yours. Type `continue` there.

### The waiter

`claude-switch auto` says when `~/.claude/settings.json` lost the hooks of the waiter: `claude-switch auto on`
puts them back, and so does the next check of automatic switching while its `StopFailure` hook is there, within
5 minutes, with a session open or not.
`ls ~/.claude-accounts/.wake` lists a `PID-START.fifo` for each Claude Code process whose waiter waits. A session
starts one at the end of its next turn once the hooks are there. `/hooks` in a session shows them, and
`claude --debug` says when one ran and how it ended: exit 0 when it had nothing to say, 2 when it gave the session
`/after-switch`.

### The machine stays on an account while a better one has room

`claude-switch auto` then says `It waits to go there while Remote Control is on in ...`. Nothing could
bring Remote Control back in those sessions after the switch, so the better account waits until they end
or the account in use runs out. Install the claude-switch-remote service with `sudo ./install.sh --root`
for the sessions outside tmux, run them in tmux, close them, or switch by hand with `claude-switch NAME`
and run `/remote-control` in them afterwards.

### `Claude Desktop is open, so it stays on its account.`

Desktop must be closed for a switch, and you answered no, or the switch came from a script without a
terminal. Close Desktop, then run the same switch again to bring it along.

### `This runs inside Claude Desktop, so Desktop stays on its account.`

The switch ran inside Desktop: typed in its terminal, or the hook of one of its Code sessions that met a limit.
Closing Desktop would have ended the switch with it. Close Desktop, then run the `claude-switch NAME` the
message gives in another terminal, and Desktop comes along.

## Automatic switching

### `LEFT` shows `-`

Nothing could be read for that account: a gateway that doesn't answer `/key/info`, a key in headers only,
an access token that ran out and waits for the background refresh, or no answer from the usage endpoint.
Each reading says why in `~/.claude-accounts/.usage/<account>.json`, in `error`. A reading is tried again
5 minutes later.

### `its login wasn't renewed this time, what it has left can't be read until it is`

The access token of the account in use ran out, and Claude Code couldn't renew it: no network, or a sign-in
server that doesn't answer. `LEFT` then ends with the time of the last reading, `17% until Fri 22:00, read
30/12 00:25`, once that's more than an hour ago. The next `list` or the next check tries again, see
[refresh.md](refresh.md#the-account-in-use).

### `LEFT` shows `not readable`

The account is an Anthropic API key. No API gives out the credit such a key has left: the Billing page of
the Claude Console shows it. Automatic switching counts the key as having room until a request answers
that its credit is too low, and then waits a day, or until `claude-switch key renew`.

### The machine didn't move when an account ran out

Check how automatic switching stands, and what it did:

```bash
claude-switch auto
systemctl --user list-timers claude-switch-watch.timer
tail ~/.claude-accounts/.auto.log
```

`claude-switch auto` says when the hook went missing from `~/.claude/settings.json`, and `claude-switch
auto on` puts it back. The watch reads the accounts only while a Claude Code session is open. A switch you typed
turned automatic switching off: `claude-switch auto` says so, and `claude-switch auto on` turns it on again.

### A session stopped on a limit and didn't carry on

When no account had room, nothing switched and the session waits for its limit to reset: Claude Code says
when. A desktop notification names the account that has room again first. A session is woken 3 times in 10
minutes at most. Otherwise, type `continue` in it, and please open an issue with the output of
`claude --version`.

### `usage.py is not in ~/.local/share/claude-switch, run install.sh first.`

`claude-switch auto on` needs the helper `install.sh` puts there. Run `./install.sh` in the checkout.

## Warnings after a switch

### `VARIABLE is set in this shell, a claude started from here doesn't follow the switch.`

A variable exported in your shell goes before the account you switched to, so a `claude` started from
this shell uses it. Unset it, or start claude from another shell. See
[gateway-keys.md](gateway-keys.md#what-goes-before-the-account).

### `~/.claude/settings.json sets SETTING, which claude uses before NAME.`

`settings.json` sets a cloud provider, `apiKeyHelper`, `CLAUDE_CODE_OAUTH_TOKEN` or `ANTHROPIC_PROFILE`,
and Claude Code uses it before that account. Take it out of `settings.json` when you want the account to
be used.

### `A running session that started on the model MODEL keeps it: /model in it picks another.`

The key you left set `ANTHROPIC_MODEL`, and the sessions that started with it keep that model. Run
`/model` in them to pick a model of the account you switched to.

### `~/.claude/.credentials.json also holds FIELD, which a switch does not move.`

Your Claude Code keeps a login field that claude-switch doesn't know yet, so that field stays as it is
on a switch. Please open an issue with the output of `claude --version`.

## Other problems

### `claude-switch: command not found`

`~/.local/bin` is not in your `PATH` yet. Log in again, or add it to the `PATH` in `~/.profile`.

### Tab completion doesn't work

Install bash-completion and open a new shell. In a shell that is already open, load the completion by
hand:

```bash
source ~/.local/share/bash-completion/completions/claude-switch
```

### The other accounts are not refreshed

Check that the timer is enabled and when it runs next:

```bash
systemctl --user enable --now claude-switch-refresh.timer
systemctl --user list-timers claude-switch-refresh.timer
```

Without a systemd user session nothing runs in the background, so run `claude-switch refresh` from time to
time instead.

### Something else

Open an issue with the output of `claude-switch list`, `claude --version`, your distribution, and the
versions of Chrome and Claude Desktop when they are involved. `list` prints no token, but remove any email
you don't want public.
